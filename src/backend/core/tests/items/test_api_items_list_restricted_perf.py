"""Tests for the query plan of the items list with restricted folders."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

import pytest
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db


def _plans(client, url="/api/v1.0/items/"):
    """Plain EXPLAIN for every query captured during the request."""
    with CaptureQueriesContext(connection) as captured:
        response = client.get(url)
    assert response.status_code == 200
    plans = []
    for q in captured:
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_seqscan = off")
            cursor.execute(f"EXPLAIN {q['sql']}")
            plans.append("\n".join(row[0] for row in cursor.fetchall()))
    return plans


def test_api_items_list_restricted_no_initplan_in_subquery():
    """The items list query should not contain an InitPlan."""
    user = factories.UserFactory()
    root = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    owner = factories.UserFactory()
    budget = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER)
    factories.UserItemAccessFactory(item=budget, user=owner, role="owner")
    budget = budget.restrict(owner)
    factories.UserItemAccessFactory(item=budget, user=user, role="reader")

    client = APIClient()
    client.force_login(user)

    for plan in _plans(client):
        assert "InitPlan" not in plan, (
            "Query plan contains an InitPlan — IdInSubtrees is still used inside the "
            "reachable_restrictions correlated subquery, materialising all subtree item "
            "IDs as an ARRAY. See viewsets.py list() reachable_restrictions.\n\n"
            f"{plan}"
        )
