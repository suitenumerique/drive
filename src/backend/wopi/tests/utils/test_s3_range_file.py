"""Tests of the ranged reads of S3 objects."""

import io
import os
import uuid
import zipfile

from django.core.files.storage import default_storage

import pytest
from botocore.exceptions import ClientError

from wopi.tests.odt_files import bloated_styles, make_odt
from wopi.utils.odt_styles import OdtStylesError, analyse_odt_styles
from wopi.utils.s3_range_file import open_s3_range_file


def put(key, content):
    """Write an object in place, whatever the storage settings."""
    default_storage.connection.meta.client.put_object(
        Bucket=default_storage.bucket_name, Key=key, Body=content
    )


@pytest.fixture(name="store")
def fixture_store():
    """Store bytes under a new key; delete them after the test."""
    keys = []

    def store(content):
        key = f"tests/{uuid.uuid4()}"
        put(key, content)
        keys.append(key)
        return key

    yield store
    for key in keys:
        default_storage.delete(key)


def open_key(key, **kwargs):
    """Open a stored object with ranged reads: return the buffered file and the raw one."""
    file = open_s3_range_file(
        default_storage.connection.meta.client, default_storage.bucket_name, key, **kwargs
    )
    return file, file.range_file


def large_odt(comment=b""):
    """An ODT file of more than 5 MB, most of it an image."""
    buffer = io.BytesIO(make_odt(bloated_styles(10)))
    with zipfile.ZipFile(buffer, "a") as archive:
        archive.writestr("Pictures/image.png", os.urandom(5 * 1024 * 1024), zipfile.ZIP_STORED)
        archive.comment = comment
    return buffer.getvalue()


def test_s3_range_file_reads_and_seeks(store):
    """Reads and seeks behave like those of a local file."""
    content = bytes(range(256)) * 10
    file, raw = open_key(store(content), buffer_size=100)

    with file:
        assert raw.size == len(content)
        assert file.read(10) == content[:10]
        assert file.read(250) == content[10:260]
        assert file.seek(5, io.SEEK_CUR) == 265
        assert file.read(5) == content[265:270]
        assert file.seek(-20, io.SEEK_END) == len(content) - 20
        assert file.read() == content[-20:]
        assert file.read() == b""
        assert file.seek(len(content) + 10) == len(content) + 10
        assert file.read() == b""
        file.seek(1000)
        assert file.read() == content[1000:]
        with pytest.raises(ValueError):
            file.seek(-1)
        with pytest.raises(ValueError):
            raw.seek(0, 5)
    with pytest.raises(ValueError):
        raw.read(1)


def test_s3_range_file_small_object_costs_one_request(store):
    """An object smaller than the buffer is fetched by the first request."""
    content = make_odt(bloated_styles(10))
    file, raw = open_key(store(content))

    with file:
        assert analyse_odt_styles(file).copies == 10

    assert raw.requests == 1
    assert raw.fetched_bytes == len(content)


@pytest.mark.parametrize("comment", [b"", b"x" * 1000])
def test_s3_range_file_large_zip_reads_only_what_is_needed(store, comment):
    """A large ODT file costs two requests: its end, then styles.xml."""
    content = large_odt(comment)
    file, raw = open_key(store(content))

    with file:
        assert analyse_odt_styles(file).copies == 10

    assert raw.requests == 2
    assert raw.fetched_bytes <= 2 * 256 * 1024


def test_s3_range_file_read_to_the_end_in_one_request(store):
    """Reading up to the end fetches the rest at once, not in blocks of 8 KB."""
    content = os.urandom(1024 * 1024)
    file, raw = open_key(store(content), buffer_size=1024)

    with file:
        assert file.read() == content

    assert raw.requests == 2


def test_s3_range_file_empty_object(store):
    """An empty object reads as empty."""
    file, raw = open_key(store(b""))

    with file:
        assert raw.size == 0
        assert file.read() == b""


def test_s3_range_file_object_changed_while_read(store):
    """An object changed after it was opened is refused, not read in two versions."""
    key = store(os.urandom(1024 * 1024))
    file, _ = open_key(key)
    put(key, os.urandom(1024 * 1024))

    with file, pytest.raises(ClientError) as error:
        file.read(10)

    assert error.value.response["Error"]["Code"] == "PreconditionFailed"


def test_s3_range_file_large_read_refused(store):
    """A read larger than the limit is refused before any allocation or request."""
    content = os.urandom(10_000)
    file, raw = open_key(store(content), buffer_size=100, max_read_size=1000)

    with file:
        assert file.read(1000) == content[:1000]
        with pytest.raises(OSError, match="read of 1001 bytes refused"):
            file.read(1001)
        assert file.tell() == 1000
        with pytest.raises(OSError, match="read of 9000 bytes refused"):
            file.read()
        assert file.tell() == 1000
        raw.seek(0)
        with pytest.raises(OSError, match="read of 1001 bytes refused"):
            raw.read(1001)
        # Near the end, only what remains is fetched.
        file.seek(9500)
        assert file.read(5000) == content[9500:]
        # Buffered bytes count, and a refused read neither moves the position nor
        # sends a request.
        file.seek(8950)
        assert file.read(1) == content[8950:8951]
        requests = raw.requests
        with pytest.raises(OSError, match="read of 1049 bytes refused"):
            file.read(None)
        assert file.tell() == 8951
        assert raw.requests == requests
        assert file.read(10) == content[8951:8961]
        assert raw.requests == requests
        file.seek(9900)
        assert file.read(1 << 40) == content[9900:]
        file.seek(10_500)
        assert file.read() == b""
        assert file.read(10) == b""


def test_s3_range_file_large_central_directory(store):
    """An ODT file with too large a central directory is an error, not a memory hog."""
    buffer = io.BytesIO(make_odt(bloated_styles(10)))
    with zipfile.ZipFile(buffer, "a") as archive:
        for index in range(50):
            archive.writestr(f"Pictures/{index}.png", b"")
    file, raw = open_key(store(buffer.getvalue()), buffer_size=256, max_read_size=1000)

    with file, pytest.raises(OdtStylesError, match="bytes refused"):
        analyse_odt_styles(file)

    assert raw.requests == 1
