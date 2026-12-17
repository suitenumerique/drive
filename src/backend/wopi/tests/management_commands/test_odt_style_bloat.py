"""Tests for the odt_style_bloat management command."""

from io import BytesIO, StringIO
from unittest import mock

from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command
from django.utils import timezone

import pytest

from core import factories
from core.models import Item, ItemTypeChoices, ItemUploadStateChoices
from wopi.services.lock import LockService
from wopi.tests.odt_files import bloated_styles, make_odt

pytestmark = pytest.mark.django_db

ODT = "application/vnd.oasis.opendocument.text"


def create_odt_item(content, filename="doc.odt", mimetype=ODT, **kwargs):
    """Create a ready ODT item and store its content."""
    kwargs.setdefault("update_upload_state", ItemUploadStateChoices.READY)
    item = factories.ItemFactory(
        type=ItemTypeChoices.FILE,
        filename=filename,
        mimetype=mimetype,
        size=len(content),
        **kwargs,
    )
    default_storage.save(item.file_key, BytesIO(content))
    return item


def run_command(*args):
    """Run the command and return its standard output and error."""
    stdout, stderr = StringIO(), StringIO()
    call_command("odt_style_bloat", *args, stdout=stdout, stderr=stderr)
    return stdout.getvalue(), stderr.getvalue()


def test_odt_style_bloat_no_items():
    """Without ODT files, only the summary is written."""
    stdout, stderr = run_command()

    assert stdout == "0 ODT files scanned, 0 flagged (threshold 10), 0 errors\n"
    assert stderr == ""


def test_odt_style_bloat_flags_bloated_files():
    """Files reaching the threshold are listed, the others only counted; none is changed."""
    content = make_odt(bloated_styles(10))
    bloated = create_odt_item(content, filename="bloated.odt")
    clean = create_odt_item(make_odt(bloated_styles(9)), filename="clean.odt")

    stdout, stderr = run_command()

    assert (
        f"BLOATED  {bloated.id} 'bloated.odt': 10 named styles, styles.xml 0.0 MB, "
        "10 copies of 'T1 (text)'\n"
    ) in stdout
    assert f"BLOATED  {clean.id}" not in stdout
    assert "2 ODT files scanned, 1 flagged (threshold 10)" in stdout
    assert stderr == ""
    with default_storage.open(bloated.file_key) as stored:
        assert stored.read() == content


def test_odt_style_bloat_threshold():
    """--threshold changes the number of copies from which a file is flagged."""
    bloated = create_odt_item(make_odt(bloated_styles(3)), filename="bloated.odt")
    clean = create_odt_item(make_odt(bloated_styles(2)), filename="clean.odt")

    stdout, _ = run_command("--threshold", "3")

    assert f"BLOATED  {bloated.id} 'bloated.odt':" in stdout
    assert f"BLOATED  {clean.id}" not in stdout
    assert "2 ODT files scanned, 1 flagged (threshold 3)" in stdout


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_odt_style_bloat_invalid_threshold(value):
    """A threshold that is not an integer of at least 1 is refused."""
    with pytest.raises(CommandError, match="--threshold"):
        run_command("--threshold", value)


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param(
            {"filename": "doc.ott", "mimetype": "application/vnd.oasis.opendocument.text-template"},
            id="template",
        ),
        # Files in the trash can still be restored.
        pytest.param({"deleted_at": timezone.now()}, id="soft-deleted"),
        pytest.param(
            {"update_upload_state": ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE},
            id="too-large-to-analyze",
        ),
    ],
)
def test_odt_style_bloat_scanned_items(kwargs):
    """These files are scanned like the others."""
    item = create_odt_item(make_odt(bloated_styles(10)), **kwargs)

    stdout, _ = run_command()

    assert f"BLOATED  {item.id} '{item.filename}':" in stdout


def test_odt_style_bloat_ignored_items():
    """Folders, other files, unfinished or suspicious uploads, hard deleted files: not read."""
    content = make_odt(bloated_styles(10))
    factories.ItemFactory(type=ItemTypeChoices.FOLDER, mimetype=ODT)
    create_odt_item(
        content, filename="doc.ods", mimetype="application/vnd.oasis.opendocument.spreadsheet"
    )
    for state in (
        ItemUploadStateChoices.PENDING,
        ItemUploadStateChoices.ANALYZING,
        ItemUploadStateChoices.SUSPICIOUS,
    ):
        create_odt_item(content, update_upload_state=state)
    create_odt_item(content, hard_deleted_at=timezone.now(), deleted_at=timezone.now())

    stdout, _ = run_command()

    assert stdout == "0 ODT files scanned, 0 flagged (threshold 10), 0 errors\n"


def test_odt_style_bloat_escapes_user_data():
    """Style names are quoted, their line breaks (allowed by XML) escaped, and cut."""
    create_odt_item(make_odt(bloated_styles(10, name="T&#10;" + "T" * 200)))

    stdout, _ = run_command()

    assert "copies of 'T\\n" + "T" * 118 + "'\n" in stdout


def test_odt_style_bloat_errors():
    """Unreadable and missing files are reported, the scan goes on."""
    broken = create_odt_item(b"not a zip file", filename="broken.odt")
    missing = create_odt_item(make_odt(), filename="missing.odt")
    default_storage.delete(missing.file_key)
    bloated = create_odt_item(make_odt(bloated_styles(10)), filename="bloated.odt")

    stdout, stderr = run_command()

    assert f"ERROR    {broken.id} 'broken.odt':" in stderr
    assert f"ERROR    {missing.id} 'missing.odt':" in stderr
    assert f"BLOATED  {bloated.id} 'bloated.odt':" in stdout
    assert "1 ODT files scanned, 1 flagged (threshold 10), 2 errors" in stdout


def test_odt_style_bloat_locked_item():
    """A file being edited is marked as such."""
    item = create_odt_item(make_odt(bloated_styles(10)))
    LockService(item).lock("lock-value")

    stdout, _ = run_command()

    assert f"BLOATED  {item.id} 'doc.odt' (being edited):" in stdout


def create_odt_items(count):
    """Create bloated ODT items, sorted by id."""
    return sorted(
        (create_odt_item(make_odt(bloated_styles(10))) for _ in range(count)),
        key=lambda item: item.id,
    )


def bloated_line(item):
    """The line reporting a file made by create_odt_items."""
    return (
        f"BLOATED  {item.id} 'doc.odt': 10 named styles, styles.xml 0.0 MB, "
        "10 copies of 'T1 (text)'"
    )


@pytest.mark.parametrize(
    ("count", "queries"),
    [
        # A full batch, then an incomplete one: no query after it.
        pytest.param(3, 2, id="incomplete-last-batch"),
        # Two full batches: one more query finds nothing.
        pytest.param(4, 3, id="full-last-batch"),
    ],
)
def test_odt_style_bloat_batches(count, queries, django_assert_num_queries):
    """Files are read in batches by id; the id to resume from is written after each."""
    items = create_odt_items(count)

    with (
        mock.patch("wopi.management.commands.odt_style_bloat.BATCH_SIZE", 2),
        django_assert_num_queries(queries),
    ):
        stdout, _ = run_command()

    expected = []
    for start in range(0, count, 2):
        batch = items[start : start + 2]
        expected += [bloated_line(item) for item in batch]
        expected.append(f"RESUME   --after {batch[-1].id}")
    expected.append(f"{count} ODT files scanned, {count} flagged (threshold 10), 0 errors")
    assert stdout.splitlines() == expected


def test_odt_style_bloat_after():
    """--after starts after the given file, in the order of the ids."""
    items = create_odt_items(3)

    stdout, _ = run_command("--after", str(items[0].id))

    assert bloated_line(items[0]) not in stdout
    assert bloated_line(items[1]) in stdout
    assert bloated_line(items[2]) in stdout
    assert "2 ODT files scanned, 2 flagged" in stdout


@pytest.mark.parametrize("deleted", ["last", "resumed-from"])
def test_odt_style_bloat_after_edge_cases(deleted):
    """--after works after the last file, and with the id of a file deleted since."""
    items = create_odt_items(2)
    if deleted == "resumed-from":
        after = items[0].id
        # Gone from the database, as after a purge.
        Item.objects.filter(id=after).delete()
        expected = [bloated_line(items[1]), f"RESUME   --after {items[1].id}"]
        summary = "1 ODT files scanned"
    else:
        after = items[-1].id
        expected = []
        summary = "0 ODT files scanned"

    stdout, _ = run_command("--after", str(after))

    assert stdout.splitlines()[:-1] == expected
    assert stdout.splitlines()[-1].startswith(summary)


def test_odt_style_bloat_invalid_after():
    """--after takes a file id."""
    with pytest.raises(CommandError, match="--after"):
        run_command("--after", "abc")
