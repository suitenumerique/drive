"""
Performance regression test for the IdInSubtrees InitPlan in GET /api/v1.0/items/.

Scenario (from PR review comment
https://github.com/suitenumerique/drive/pull/1024#discussion_r4772136948):

  A user owns a folder with hundreds of thousands of nested items.  They also
  hold direct reader access on a "Budget" folder that sits behind a restriction
  entry inside that large folder.  The reachable_restrictions correlated subquery
  calls IdInSubtrees to check whether the RESTRICTION item is inside any visible
  root subtree.

  IdInSubtrees builds an ARRAY of every item ID across every visible subtree as a
  Postgres InitPlan, then checks each restriction row with `id = ANY($array)`.
  With 605k items in the subtrees this materialized 605k UUIDs per request,
  pushing response time from 56ms to 4.6s.

Run individually:
    make test-back -- core/tests/items/test_api_items_list_restricted_perf.py
"""

import uuid

from django.db import connection
from django.test.utils import CaptureQueriesContext

import pytest
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db

# Small vs large subtrees used by the overhead test.
# Items are placed two levels deep (root → mid_folder → leaves) so that
# numchild on the visible root stays at 1 — it only counts direct children via
# the parent-path index — and does not scan the whole subtree.  This keeps
# numchild cost constant across both measurements.
SMALL_N = 100
LARGE_N = 100_000

# Maximum DB query time overhead allowed when the subtree grows from SMALL_N to
# LARGE_N items.  Overhead = large_s - small_s: constant factors from CI host
# speed cancel out because they scale both sides equally, leaving only the
# InitPlan cost as the signal.
#
# After the fix: InitPlan gone → large_s ≈ small_s → overhead ≈ 0 ms.
# Before the fix: InitPlan builds ~LARGE_N UUIDs → ~53 ms on a standard machine.
#
# 25 ms sits comfortably between ~0 ms (fixed) and ~53 ms (unfixed).  On a
# slower CI the unfixed overhead grows further above the threshold while the
# fixed overhead stays near 0.
MAX_OVERHEAD_S = 0.025  # 25 ms


def _bulk_fill_subtree(parent, creator, n):
    """
    Bulk-create n FILE items two levels below parent.

    One intermediate FOLDER is created normally (so it gets a valid path), then
    n leaf FILEs are inserted directly with bulk_create.  Items at depth 2 mean
    numchild on the visible root stays at 1 direct child regardless of n.

    ANALYZE is run after the insert so Postgres has accurate table statistics.
    bulk_create bypasses autovacuum, leaving stale stats that cause the planner
    to underestimate table size and choose a seqscan over the target_id index.
    In production, autovacuum keeps stats fresh; ANALYZE here reproduces that.
    """
    mid_id = uuid.uuid4()
    mid = models.Item.objects.create_child(
        parent=parent,
        id=str(mid_id),
        title=str(mid_id),
        type=models.ItemTypeChoices.FOLDER,
        creator=creator,
        link_reach=models.LinkReachChoices.RESTRICTED,
    )
    leaves = []
    for _ in range(n):
        leaf_id = uuid.uuid4()
        leaves.append(
            models.Item(
                id=leaf_id,
                path=f"{mid.path}.{leaf_id}",
                title=str(leaf_id),
                type=models.ItemTypeChoices.FILE,
                creator=creator,
                link_reach=models.LinkReachChoices.RESTRICTED,
                ancestors_deleted_at=None,
            )
        )
    models.Item.objects.bulk_create(leaves, batch_size=2000)
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE drive_item")


def _explain_analyze(sql):
    """Return EXPLAIN ANALYZE text for an already-rendered SQL string."""
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL enable_seqscan = off")
        cursor.execute(f"EXPLAIN ANALYZE {sql}")
        return "\n".join(row[0] for row in cursor.fetchall())


def _median_db_time(client, url="/api/v1.0/items/", runs=5):
    """
    Median execution time (seconds) of the main list SELECT over `runs` GET requests.

    The main list SELECT is identified as the query with the longest SQL text —
    the same criterion the initplan test uses.  Using max-by-time instead would
    pick other queries in the pipeline (traced_items EXISTS scan, session lookup,
    etc.) that can be O(N items in DB) for unrelated reasons and make the test
    flaky on CI.
    """
    times = []
    for _ in range(runs):
        with CaptureQueriesContext(connection) as captured:
            response = client.get(url)
        assert response.status_code == 200
        times.append(float(max(captured, key=lambda q: len(q["sql"]))["time"]))
    times.sort()
    return times[runs // 2]


def test_api_items_list_restricted_no_initplan_in_subquery():
    """
    GET /api/v1.0/items/ must not materialise all subtree item IDs as an InitPlan.

    Before the fix, IdInSubtrees inside the reachable_restrictions correlated
    subquery builds ARRAY(SELECT subpath(…) FROM unnest(…) JOIN item ON range …)
    once as an InitPlan, then checks every restriction row with `id = ANY($N)`.
    With a large account the ARRAY dominates response time.

    After the fix the check is replaced with direct btree path range conditions
    (path >= X AND path < X-) on the restriction row's own path column.  No ARRAY
    is built; the InitPlan disappears from EXPLAIN ANALYZE.
    """
    user = factories.UserFactory()
    big_root = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    _bulk_fill_subtree(big_root, user, LARGE_N)

    owner = factories.UserFactory()
    budget = factories.ItemFactory(parent=big_root, type=models.ItemTypeChoices.FOLDER)
    factories.UserItemAccessFactory(item=budget, user=owner, role="owner")
    budget = budget.restrict(owner)
    factories.UserItemAccessFactory(item=budget, user=user, role="reader")

    client = APIClient()
    client.force_login(user)
    client.get("/api/v1.0/items/")  # warmup

    with CaptureQueriesContext(connection) as captured:
        response = client.get("/api/v1.0/items/")
    assert response.status_code == 200

    list_query = max(captured, key=lambda q: len(q["sql"]))
    plan = _explain_analyze(list_query["sql"])

    assert "InitPlan" not in plan, (
        "Query plan contains an InitPlan — IdInSubtrees is still used inside the "
        "reachable_restrictions correlated subquery, materialising all subtree item "
        f"IDs as an ARRAY ({LARGE_N} items in subtree). "
        f"See viewsets.py list() reachable_restrictions.\n\n{plan}"
    )


def test_api_items_list_restricted_time_does_not_scale_with_subtree():
    """
    DB query time overhead must not grow when the subtree grows from SMALL_N to LARGE_N.

    The reachable_restrictions check is O(visible roots) after the fix.  Before
    the fix, IdInSubtrees materialises all item IDs as a Postgres InitPlan, making
    the check O(items in subtrees).

    Overhead is measured as (large_s - small_s): constant factors from CI host
    speed cancel out because they scale both sides equally, leaving only the
    InitPlan cost as the signal.  A slower CI makes the unfixed overhead larger
    (further above the threshold) while the fixed overhead stays near 0.

    Expected values on a standard machine:
      SMALL_N={small_n}:  ~2 ms (effectively no InitPlan cost)
      LARGE_N={large_n}:  before fix ~55 ms (InitPlan builds {large_n} UUIDs)
                          after fix  ~2 ms  (O(roots) range checks)
      Overhead limit: {limit_ms} ms
    """.format(
        small_n=SMALL_N,
        large_n=LARGE_N,
        limit_ms=int(MAX_OVERHEAD_S * 1000),
    )
    user = factories.UserFactory()
    big_root = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )

    owner = factories.UserFactory()
    budget = factories.ItemFactory(parent=big_root, type=models.ItemTypeChoices.FOLDER)
    factories.UserItemAccessFactory(item=budget, user=owner, role="owner")
    budget = budget.restrict(owner)
    factories.UserItemAccessFactory(item=budget, user=user, role="reader")

    client = APIClient()
    client.force_login(user)

    # --- small subtree ---
    _bulk_fill_subtree(big_root, user, SMALL_N)
    client.get("/api/v1.0/items/")  # warmup
    small_s = _median_db_time(client)

    # --- grow to large subtree (adds another mid_folder with LARGE_N leaves) ---
    _bulk_fill_subtree(big_root, user, LARGE_N)
    client.get("/api/v1.0/items/")  # warmup after structural change
    large_s = _median_db_time(client)

    overhead_s = large_s - small_s

    assert overhead_s < MAX_OVERHEAD_S, (
        f"DB query time overhead: {overhead_s * 1000:.1f} ms "
        f"({SMALL_N} items: {small_s * 1000:.1f} ms → "
        f"{SMALL_N + LARGE_N} items: {large_s * 1000:.1f} ms). "
        f"Expected < {MAX_OVERHEAD_S * 1000:.0f} ms: "
        "the restriction check must be O(roots), not O(items). "
        "IdInSubtrees in reachable_restrictions materialises all subtree IDs as a "
        "Postgres InitPlan — see viewsets.py list()."
    )
