"""Tests for the item admin class."""

import hashlib
import secrets
import uuid
from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.contrib import admin
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

import pytest
from lasuite.malware_detection.enums import ReportStatus
from lasuite.malware_detection.models import MalwareDetection, MalwareDetectionStatus

from core import factories, models
from core.admin import ItemAdmin, TransferItemsForm
from core.malware_detection import malware_detection_callback
from core.services import blobs

pytestmark = pytest.mark.django_db


def _create_analyzing_item():
    """Create a file item stuck in the analyzing state with its detection record."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        filename="foo.txt",
        update_upload_state=models.ItemUploadStateChoices.ANALYZING,
    )
    MalwareDetection.objects.create(
        path=item.file_key,
        status=MalwareDetectionStatus.PROCESSING,
        parameters={"item_id": str(item.id)},
    )
    return item


def test_admin_items_mark_items_ready():
    """The action marks selected file items as ready and drops their detections."""
    item = _create_analyzing_item()
    folder = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")

    queryset = models.Item.objects.filter(pk__in=[item.pk, folder.pk])
    with mock.patch.object(ItemAdmin, "message_user") as message_user:
        admin_instance.mark_items_ready(request, queryset)

    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.READY
    assert not MalwareDetection.objects.exists()
    message_user.assert_called_once_with(request, "1 items marked as ready, 1 detections deleted.")


def test_admin_items_mark_items_file_too_large():
    """The action marks selected file items as too large to analyze."""
    item = _create_analyzing_item()
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")

    queryset = models.Item.objects.filter(pk=item.pk)
    with mock.patch.object(ItemAdmin, "message_user") as message_user:
        admin_instance.mark_items_file_too_large(request, queryset)

    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE
    assert not MalwareDetection.objects.exists()
    message_user.assert_called_once_with(
        request, "1 items marked as file_too_large_to_analyze, 1 detections deleted."
    )


def _create_blob_with_files():
    """Create a blob that expects an analysis, two files attached to it and its detection."""
    blob = factories.BlobFactory(
        upload_state=models.ItemUploadStateChoices.ANALYZING, analysis_id=uuid.uuid4()
    )
    files = [
        factories.ItemFactory(
            type=models.ItemTypeChoices.FILE,
            blob=blob,
            update_upload_state=models.ItemUploadStateChoices.ANALYZING,
        )
        for _ in range(2)
    ]
    MalwareDetection.objects.create(
        path=blob.file_key,
        status=MalwareDetectionStatus.PROCESSING,
        parameters={"analysis_id": str(blob.analysis_id)},
    )
    return blob, files


def test_admin_items_mixed_selection_requires_blob_permission():
    """An item editor cannot force a shared verdict, even in a mixed selection."""
    blob, (selected, other) = _create_blob_with_files()
    legacy = _create_analyzing_item()
    request = RequestFactory().post("/")
    request.user = factories.UserFactory(is_staff=True)
    request.user.user_permissions.add(Permission.objects.get(codename="change_item"))
    item_admin = ItemAdmin(models.Item, admin.site)
    assert item_admin.has_change_permission(request)

    with pytest.raises(PermissionDenied):
        item_admin.mark_items_ready(
            request, models.Item.objects.filter(pk__in=[selected.pk, legacy.pk])
        )

    assert MalwareDetection.objects.count() == 2
    for instance in (blob, selected, other, legacy):
        instance.refresh_from_db()
        assert instance.upload_state == models.ItemUploadStateChoices.ANALYZING


@pytest.mark.parametrize(
    "action,state",
    [
        ("mark_items_ready", models.ItemUploadStateChoices.READY),
        ("mark_items_file_too_large", models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE),
    ],
)
def test_admin_items_mark_items_on_a_blob(action, state):
    """The action on a file should give the verdict to all the files of its blob.
    A late result of the analysis should not replace it."""
    blob, (selected, other) = _create_blob_with_files()
    analysis_id = str(blob.analysis_id)
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")
    request.user = factories.UserFactory(is_staff=True)
    request.user.user_permissions.add(
        *Permission.objects.filter(codename__in=["change_item", "change_blob"])
    )

    with mock.patch.object(ItemAdmin, "message_user") as message_user:
        getattr(admin_instance, action)(request, models.Item.objects.filter(pk=selected.pk))

    message_user.assert_called_once_with(
        request, f"2 items marked as {state}, 1 detections deleted."
    )
    assert not MalwareDetection.objects.exists()
    malware_detection_callback(
        blob.file_key, ReportStatus.UNSAFE, {"error": "virus"}, analysis_id=analysis_id
    )
    for instance in (blob, selected, other):
        instance.refresh_from_db()
        assert instance.upload_state == state
    assert blob.analysis_id is None


def test_admin_items_manual_verdict_stays_on_selected_content():
    """A save during the action must not approve the new content."""
    original, (item, other) = _create_blob_with_files()
    successor, _ = _create_blob_with_files()
    filter_detections = MalwareDetection.objects.filter
    request = RequestFactory().post("/")
    request.user = factories.UserFactory(is_superuser=True)

    def save_before_cancellation(**kwargs):
        models.Item.objects.filter(pk=item.pk).update(blob=successor)
        return filter_detections(**kwargs)

    with (
        mock.patch.object(ItemAdmin, "message_user"),
        mock.patch.object(MalwareDetection.objects, "filter", save_before_cancellation),
    ):
        ItemAdmin(models.Item, admin.site).mark_items_ready(
            request, models.Item.objects.filter(pk=item.pk)
        )

    for instance in (original, other):
        instance.refresh_from_db()
        assert instance.upload_state == models.ItemUploadStateChoices.READY
    for instance in (successor, item):
        instance.refresh_from_db()
        assert instance.upload_state == models.ItemUploadStateChoices.ANALYZING
    assert MalwareDetection.objects.get().path == successor.file_key


def test_admin_items_trigger_file_analysis_on_a_blob(django_capture_on_commit_callbacks):
    """The action on files of a blob should start one analysis of this blob."""
    blob = factories.BlobFactory(upload_state=models.ItemUploadStateChoices.SUSPICIOUS)
    files = [
        factories.ItemFactory(
            type=models.ItemTypeChoices.FILE,
            blob=blob,
            update_upload_state=models.ItemUploadStateChoices.SUSPICIOUS,
        )
        for _ in range(2)
    ]
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")

    with (
        mock.patch.object(ItemAdmin, "message_user"),
        mock.patch.object(blobs.malware_detection, "analyse_file") as mock_analyse_file,
        django_capture_on_commit_callbacks(execute=True),
    ):
        admin_instance.trigger_file_analysis(
            request, models.Item.objects.filter(pk__in=[item.pk for item in files])
        )

    blob.refresh_from_db()
    # The blob keeps its verdict until the result of the new analysis.
    assert blob.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
    mock_analyse_file.assert_called_once_with(blob.file_key, analysis_id=str(blob.analysis_id))


def test_admin_items_upload_state_of_a_file_on_a_blob_is_read_only():
    """The state of a file on a blob should not be editable: it follows the blob."""
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().get("/")
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE)
    blob_item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE, blob=factories.BlobFactory()
    )

    assert "upload_state" not in admin_instance.get_readonly_fields(request, item)
    assert "upload_state" in admin_instance.get_readonly_fields(request, blob_item)


def test_admin_items_temporary_upload_cannot_be_marked_ready():
    """Only upload confirmation can move a temporary object to permanent storage."""
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, upload_hash="a" * 64)
    item_admin = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")
    request.user = factories.UserFactory(is_superuser=True)
    selection = models.Item.objects.filter(pk=item.pk)

    assert "upload_state" in item_admin.get_readonly_fields(request, item)
    with (
        mock.patch.object(ItemAdmin, "message_user"),
        mock.patch.object(blobs.malware_detection, "analyse_file") as analyse,
    ):
        item_admin.trigger_file_analysis(request, selection)
        item_admin.mark_items_ready(request, selection)

    analyse.assert_not_called()
    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.PENDING


def _create_tree(quota_excluded=False):
    """Create a folder with a subfolder and a file created by two users."""
    alice, bob = factories.UserFactory.create_batch(2)
    folder = factories.ItemFactory(
        creator=alice, type=models.ItemTypeChoices.FOLDER, quota_excluded=quota_excluded
    )
    subfolder = factories.ItemFactory(
        creator=bob,
        parent=folder,
        type=models.ItemTypeChoices.FOLDER,
        quota_excluded=quota_excluded,
    )
    file = factories.ItemFactory(
        creator=alice,
        parent=subfolder,
        type=models.ItemTypeChoices.FILE,
        quota_excluded=quota_excluded,
    )
    return folder, [folder, subfolder, file], [alice, bob]


def test_admin_items_exclude_from_quota():
    """The action excludes a folder and all its descendants from the storage quota."""
    folder, tree, users = _create_tree()
    outside = factories.ItemFactory(creator=users[0])
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")

    queryset = models.Item.objects.filter(pk=folder.pk)
    with mock.patch.object(ItemAdmin, "message_user") as message_user:
        admin_instance.exclude_from_quota(request, queryset)

    for item in tree:
        item.refresh_from_db()
        assert item.quota_excluded is True
    outside.refresh_from_db()
    assert outside.quota_excluded is False
    message_user.assert_called_once_with(request, "3 items updated.")


def test_admin_items_include_in_quota():
    """The action counts a folder and all its descendants in the storage quota again."""
    folder, tree, _users = _create_tree(quota_excluded=True)
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")

    queryset = models.Item.objects.filter(pk=folder.pk)
    with mock.patch.object(ItemAdmin, "message_user") as message_user:
        admin_instance.include_in_quota(request, queryset)

    for item in tree:
        item.refresh_from_db()
        assert item.quota_excluded is False
    message_user.assert_called_once_with(request, "3 items updated.")


def test_admin_items_exclude_from_quota_file():
    """The action on a file excludes only this file from the storage quota."""
    folder, tree, _users = _create_tree()
    file = tree[-1]
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")

    queryset = models.Item.objects.filter(pk=file.pk)
    with mock.patch.object(ItemAdmin, "message_user") as message_user:
        admin_instance.exclude_from_quota(request, queryset)

    file.refresh_from_db()
    folder.refresh_from_db()
    assert file.quota_excluded is True
    assert folder.quota_excluded is False
    message_user.assert_called_once_with(request, "1 items updated.")


def test_admin_items_save_model_propagates_quota_excluded():
    """Changing the quota exclusion of a folder should apply it to its descendants."""
    folder, tree, _users = _create_tree()
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")

    folder.quota_excluded = True
    admin_instance.save_model(request, folder, mock.Mock(changed_data=["quota_excluded"]), True)

    for item in tree:
        item.refresh_from_db()
        assert item.quota_excluded is True


def test_admin_items_save_model_keeps_descendants_quota_excluded():
    """Saving a folder without changing its quota exclusion should not touch its descendants."""
    folder, tree, _users = _create_tree()
    admin_instance = ItemAdmin(models.Item, admin.site)
    request = RequestFactory().post("/")

    folder.title = "new title"
    models.Item.objects.filter(pk=folder.pk).update(quota_excluded=True)
    folder.quota_excluded = True
    admin_instance.save_model(request, folder, mock.Mock(changed_data=["title"]), True)

    for item in tree[1:]:
        item.refresh_from_db()
        assert item.quota_excluded is False


def _transfer(folder, source, target, keep_source_accesses=False):
    """Run the transfer action on a folder from a user to another."""
    data = {"apply": "1", "source": source.pk, "target": target.pk}
    if keep_source_accesses:
        data["keep_source_accesses"] = "on"
    request = RequestFactory().post("/", data)
    queryset = models.Item.objects.filter(pk=folder.pk)
    with mock.patch.object(ItemAdmin, "message_user") as message_user:
        ItemAdmin(models.Item, admin.site).transfer_items(request, queryset)
    return request, message_user


def _roles(item):
    """Return the roles on an item by user."""
    return dict(item.accesses.values_list("user", "role"))


@pytest.mark.parametrize("keep_source_accesses", [False, True])
def test_admin_items_transfer_items(keep_source_accesses):
    """The action transfers the items and accesses of a user in the selected subtrees."""
    folder, (_folder, subfolder, file), (alice, bob) = _create_tree()
    carol = factories.UserFactory()
    outside = factories.ItemFactory(creator=alice, users=[(alice, "owner")])
    factories.UserItemAccessFactory(item=folder, user=alice, role="owner")
    factories.UserItemAccessFactory(item=subfolder, user=alice, role="editor")
    factories.UserItemAccessFactory(item=subfolder, user=carol, role="reader")
    factories.UserItemAccessFactory(item=file, user=carol, role="administrator")
    factories.UserItemAccessFactory(item=file, user=alice, role="reader")

    request, message_user = _transfer(folder, alice, carol, keep_source_accesses)

    creators = dict(models.Item.objects.values_list("id", "creator"))
    assert creators == {
        folder.pk: carol.pk,
        subfolder.pk: bob.pk,
        file.pk: carol.pk,
        outside.pk: alice.pk,
    }
    kept = {alice.pk: "owner"} if keep_source_accesses else {}
    assert _roles(folder) == {**kept, carol.pk: "owner"}
    kept = {alice.pk: "editor"} if keep_source_accesses else {}
    assert _roles(subfolder) == {**kept, carol.pk: "editor"}
    kept = {alice.pk: "reader"} if keep_source_accesses else {}
    assert _roles(file) == {**kept, carol.pk: "administrator"}
    assert _roles(outside) == {alice.pk: "owner"}
    message_user.assert_called_once_with(
        request, f"2 items and 3 accesses transferred from {alice} to {carol}."
    )


@override_settings(
    STORAGES={
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
def test_admin_items_transfer_items_form():
    """The action should ask for the users first, and refuse the same user twice."""
    folder, _tree, (alice, _bob) = _create_tree()
    request = RequestFactory().post("/")
    request.user = factories.UserFactory(is_staff=True, is_superuser=True)

    response = ItemAdmin(models.Item, admin.site).transfer_items(
        request, models.Item.objects.filter(pk=folder.pk)
    )

    assert response.template_name == "core/admin/transfer_items.html"
    assert f'value="{folder.pk}"' in response.render().content.decode()
    form = TransferItemsForm({"source": alice.pk, "target": alice.pk})
    assert form.errors == {"__all__": ["The source and target users must differ."]}


def test_admin_items_transfer_items_inherited_access():
    """The target gets the role the source inherits on a selected subfolder."""
    folder, (_folder, subfolder, _file), (alice, _bob) = _create_tree()
    carol = factories.UserFactory()
    factories.UserItemAccessFactory(item=folder, user=alice, role="owner")

    request, message_user = _transfer(subfolder, alice, carol)

    assert _roles(folder) == {alice.pk: "owner"}
    assert _roles(subfolder) == {carol.pk: "owner"}
    message_user.assert_called_once_with(
        request, f"1 items and 1 accesses transferred from {alice} to {carol}."
    )


def test_admin_items_tree():
    """The tree should list the ancestors from the root, then the item itself opened."""
    folder, (_folder, subfolder, file), _users = _create_tree()

    html = ItemAdmin(models.Item, admin.site).tree(file)

    positions = [
        html.index(f"/admin/core/item/{item.pk}/tree/") for item in (folder, subfolder, file)
    ]
    assert positions == sorted(positions)
    assert f'href="/admin/core/item/{folder.pk}/change/"' in html
    assert f'href="/admin/core/item/{file.pk}/change/"' not in html
    assert html.count(" open>") == 1


def test_admin_items_tree_node(client):
    """Opening a node should list the direct accesses and the children of the item."""
    folder, (_folder, subfolder, _file), (alice, _bob) = _create_tree()
    factories.UserItemAccessFactory(item=folder, user=alice, role="owner")
    factories.TeamItemAccessFactory(item=folder, team="lasuite", role="editor")
    file = factories.ItemFactory(parent=folder, type=models.ItemTypeChoices.FILE, title="a.txt")
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))

    response = client.get(f"/admin/core/item/{folder.pk}/tree/")

    assert response.status_code == 200
    html = response.content.decode()
    for text in (alice.email, "lasuite", "Owner", "Editor"):
        assert text in html
    assert html.index(f"/admin/core/item/{subfolder.pk}/tree/") < html.index(
        f"/admin/core/item/{file.pk}/tree/"
    )


def test_admin_items_tree_node_permission(client):
    """Staff users without the view permission on items should be denied the tree."""
    folder, _tree, _users = _create_tree()
    client.force_login(factories.UserFactory(is_staff=True))

    response = client.get(f"/admin/core/item/{folder.pk}/tree/")

    assert response.status_code == 403


@override_settings(
    STORAGES={
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
def test_admin_items_change_view(client):
    """The change view should show the item attributes and never the link password hash."""
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, mimetype="text/x-drive-test")
    item.set_link_password("secret")
    item.save()
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))

    response = client.get(f"/admin/core/item/{item.pk}/change/")

    assert response.status_code == 200
    html = response.content.decode()
    assert "text/x-drive-test" in html
    assert item.link_password not in html


def test_admin_items_sharing():
    """The item should show its restriction and the link combined with its ancestors."""
    user = factories.UserFactory()
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        link_reach="public",
        link_role="editor",
        users=[(user, "owner")],
    )
    subfolder = factories.ItemFactory(
        parent=folder, type=models.ItemTypeChoices.FOLDER, link_reach=None
    )
    admin_instance = ItemAdmin(models.Item, admin.site)

    assert admin_instance.computed_link(subfolder) == "public / editor"
    assert admin_instance.is_restricted(subfolder) is False

    subfolder = subfolder.restrict(user)

    assert admin_instance.is_restricted(subfolder) is True
    assert admin_instance.computed_link(subfolder) == "restricted"


@override_settings(
    STORAGES={
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
def test_admin_items_history_author(client):
    """The history should name the user of the app who changed the item."""
    user = factories.UserFactory(full_name="John Doe")
    item = factories.ItemFactory()
    LogEntry.objects.log_actions(user.pk, [item], CHANGE, "Moved to the trash.")
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))

    response = client.get(f"/admin/core/item/{item.pk}/history/")

    assert response.status_code == 200
    assert f"{user.email} (John Doe)" in response.content.decode()


@override_settings(
    STORAGES={
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
def test_admin_items_change_view_invitations(client):
    """The change view should list the pending invitations of the item."""
    invitation = factories.InvitationFactory(email="john.doe@example.com")
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))

    response = client.get(f"/admin/core/item/{invitation.item.pk}/change/")

    assert response.status_code == 200
    line = f"john.doe@example.com ({invitation.role}), invited by {invitation.issuer}, pending"
    assert f"<li>{line}</li>" in response.content.decode()


def _change_form_data(response):
    """Return the data the change form of the response posts as it is shown."""
    form = response.context["adminform"].form
    data = {name: value for name, value in form.initial.items() if name in form.fields}
    for inline in response.context["inline_admin_formsets"]:
        formset = inline.formset
        data.update(
            {
                formset.management_form.add_prefix(k): v
                for k, v in formset.management_form.initial.items()
            }
        )
        for inline_form in formset.forms:
            data[inline_form.add_prefix("id")] = inline_form.instance.pk
            data.update(
                {
                    inline_form.add_prefix(name): value
                    for name, value in inline_form.initial.items()
                    if name in inline_form.fields
                }
            )
    return {name: value for name, value in data.items() if value is not None and value is not False}


@override_settings(
    STORAGES={
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
def test_admin_items_change_with_invitation_of_registered_user(client):
    """Saving an item should work when one of its invitations targets a registered user."""
    invitation = factories.InvitationFactory(email="john.doe@example.com")
    # Expired, the invitation stays when its user signs up
    models.Invitation.objects.filter(pk=invitation.pk).update(
        created_at=timezone.now() - timedelta(seconds=settings.INVITATION_VALIDITY_DURATION + 1)
    )
    factories.UserFactory(email="john.doe@example.com")
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))
    url = f"/admin/core/item/{invitation.item.pk}/change/"

    response = client.post(url, {**_change_form_data(client.get(url)), "title": "Renamed"})

    assert response.status_code == 302
    invitation.item.refresh_from_db()
    assert invitation.item.title == "Renamed"


@override_settings(
    STORAGES={
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
def test_admin_items_accesses_of_a_user(client):
    """The access list filtered on a user should only list its accesses, read only."""
    alice, bob = factories.UserFactory.create_batch(2)
    folder = factories.ItemFactory(title="folder", users=[(alice, "owner"), (bob, "reader")])
    factories.ItemFactory(title="other", users=[(bob, "owner")])
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))

    response = client.get(f"/admin/core/itemaccess/?user={alice.pk}")

    assert response.status_code == 200
    assert [access.item for access in response.context["cl"].result_list] == [folder]
    assert f'href="/admin/core/item/{folder.pk}/change/"' in response.content.decode()
    assert client.get("/admin/core/itemaccess/add/").status_code == 403


@override_settings(
    STORAGES={
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
def test_admin_items_changelist_facets_on_demand(client):
    """The changelist should count the filter choices only on demand."""
    factories.ItemFactory()
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))

    with CaptureQueriesContext(connection) as queries:
        response = client.get("/admin/core/item/")

    assert response.status_code == 200
    assert not [query for query in queries if "FILTER (WHERE" in query["sql"]]

    with CaptureQueriesContext(connection) as queries:
        response = client.get("/admin/core/item/?_facets=True")

    assert response.status_code == 200
    assert [query for query in queries if "FILTER (WHERE" in query["sql"]]


@override_settings(
    STORAGES={
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
def test_admin_items_change_keeps_a_content_saved_during_the_request(client):
    """A change in the admin should not put back the content that the file had when the
    request read it."""
    # The workers share the storage: no other test must use these contents.
    first_content = secrets.token_bytes(32)
    new_content = secrets.token_bytes(48)
    with blobs.stored_blob(first_content) as blob:
        item = factories.ItemFactory(
            type=models.ItemTypeChoices.FILE,
            blob=blob,
            size=len(first_content),
            update_upload_state=models.ItemUploadStateChoices.READY,
        )
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))
    url = f"/admin/core/item/{item.pk}/change/"
    form_data = {**_change_form_data(client.get(url)), "title": "Renamed"}
    save_model = ItemAdmin.save_model

    def save_content_then_model(model_admin, request, obj, form, change):
        """Save a new content, as an editor does, after the POST read the item."""
        blobs.write_item_content(models.Item.objects.get(pk=item.pk), new_content)
        return save_model(model_admin, request, obj, form, change)

    with mock.patch.object(
        ItemAdmin, "save_model", autospec=True, side_effect=save_content_then_model
    ):
        response = client.post(url, form_data)

    assert response.status_code == 302
    item.refresh_from_db()
    assert item.title == "Renamed"
    assert item.blob.hash == hashlib.sha256(new_content).hexdigest()
    assert item.size == len(new_content)
    assert item.versions.first().blob == item.blob


def test_admin_items_scan_state_after_migration():
    """A stale form should warn the admin and preserve the verdict of the blob."""
    item = _create_analyzing_item()
    models.Item.objects.filter(pk=item.pk).update(blob=factories.BlobFactory())
    item.upload_state = models.ItemUploadStateChoices.READY
    instance = ItemAdmin(models.Item, admin.site)
    with mock.patch.object(instance, "message_user") as message:
        instance.save_model(
            RequestFactory().post("/"), item, mock.Mock(changed_data=["upload_state"]), True
        )
    assert "scan state did not change" in str(message.call_args.args[1])
    item.refresh_from_db()
    assert item.upload_state == models.ItemUploadStateChoices.ANALYZING
