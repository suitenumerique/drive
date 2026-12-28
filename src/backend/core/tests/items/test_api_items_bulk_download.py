"""
Tests for the bulk download endpoint.
"""

import io
import zipfile
from urllib.parse import urlencode

import pytest
from freezegun import freeze_time
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db

URL = "/api/v1.0/items/downloads/"


@pytest.mark.parametrize("reach", argvalues=["public", "restricted", "authenticated"])
def test_api_items_bulk_download_anonymous(reach):
    """Anonymous (non-connected user) can't perform a bulk download"""

    item = factories.ItemFactory(link_reach=reach)
    client = APIClient()

    response = client.post(
        "/api/v1.0/items/downloads/",
        data={"ids": [item.id]},
        format="json",
    )

    assert response.status_code == 401


def test_api_items_bulk_download_authenticated():
    """An authenticated user can perform a bulk download"""

    item = factories.ItemFactory(
        link_reach="authenticated",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/downloads/",
        data={"ids": [item.id]},
        format="json",
    )

    assert response.status_code == 200


def test_api_items_bulk_download_restricted_item():
    """An authenticated user can't perform a bulk download on an item created by another user"""

    other_user_item = factories.ItemFactory(link_reach="restricted")
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/downloads/",
        data={"ids": [other_user_item.id]},
        format="json",
    )

    assert response.status_code == 404


def test_api_items_bulk_download_mixed_items():
    """Only the items the user can read are kept"""

    other_user_item = factories.ItemFactory(
        link_reach="restricted",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"private",
        upload_bytes__filename="private.txt",
    )
    allowed_item = factories.ItemFactory(
        link_reach="authenticated",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"hello",
        upload_bytes__filename="hello.txt",
    )
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        "/api/v1.0/items/downloads/",
        data={"ids": [other_user_item.id, allowed_item.id]},
        format="json",
    )

    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"
    payload = b"".join(response.streaming_content)

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert archive.namelist() == ["hello.txt"]
        assert archive.read("hello.txt") == b"hello"


def test_api_items_bulk_download_folder():
    """Selected folders are zipped with their subtree, next to the selected files."""

    photos_folder_title = "photos"
    link_reach = "authenticated"

    item_list_names = [
        "hello.txt",
        "photos/",
        "photos/a.txt",
        "photos/sub/",
        "photos/sub/b.txt",
    ]

    photos = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        link_reach=link_reach,
        title=photos_folder_title,
    )
    factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"a.txt file lorem ipsum",
        upload_bytes__filename="a.txt",
        parent=photos,
        title="photo_1",
    )

    sub_folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        parent=photos,
        title="sub",
    )
    factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"b.txt file lorem ipsum",
        upload_bytes__filename="b.txt",
        parent=sub_folder,
    )
    hello_item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"hello world",
        upload_bytes__filename="hello.txt",
        link_reach=link_reach,
    )

    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        URL,
        data={
            "ids": [
                photos.id,
                hello_item.id,
            ]
        },
        format="json",
    )

    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"

    zip_payload = b"".join(response.streaming_content)

    with zipfile.ZipFile(io.BytesIO(zip_payload)) as archive:
        # The order of the zip entries is not guaranteed
        sorted_namelist = sorted(archive.namelist())
        assert item_list_names == sorted_namelist


def test_api_items_bulk_download_form():
    """The ids can be sent as an HTML form, as the frontend does."""

    item_1 = factories.ItemFactory(
        link_reach="authenticated",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"hello",
        upload_bytes__filename="hello.txt",
    )
    item_2 = factories.ItemFactory(
        link_reach="authenticated",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"world",
        upload_bytes__filename="world.txt",
    )
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    request_data = urlencode(doseq=True, query={"ids": [item_1.id, item_2.id]})
    response = client.post(URL, data=request_data, content_type="application/x-www-form-urlencoded")

    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"

    payload = b"".join(response.streaming_content)

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert archive.namelist() == ["hello.txt", "world.txt"]
        assert archive.read("hello.txt") == b"hello"
        assert archive.read("world.txt") == b"world"


def test_api_items_bulk_download_file_name():
    """The archive is named after the current date."""

    item_1 = factories.ItemFactory(
        link_reach="authenticated",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"hello",
        upload_bytes__filename="hello.txt",
    )
    item_2 = factories.ItemFactory(
        link_reach="authenticated",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        upload_bytes=b"world",
        upload_bytes__filename="world.txt",
    )
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    frozen_date = "2026-12-28"

    with freeze_time(frozen_date):
        response = client.post(
            URL,
            data={
                "ids": [
                    item_1.id,
                    item_2.id,
                ]
            },
            format="json",
        )

    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"

    response_content_disposition = response["Content-Disposition"]
    response_file_name = response_content_disposition.split("filename*=")[1]
    awaited_file_name = f"UTF-8''drive-{frozen_date}.zip"

    assert response_file_name == awaited_file_name
