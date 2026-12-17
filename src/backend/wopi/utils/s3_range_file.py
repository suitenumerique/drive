"""Read an object stored in S3 as a seekable file, fetching only the bytes read."""

import io

from botocore.exceptions import ClientError

DEFAULT_BUFFER_SIZE = 256 * 1024
# A larger read is refused rather than held in memory: zipfile reads the whole
# central directory of an archive at once, and indexes it. 2 MB hold about
# 30 000 entries, when an ODT file has a few dozen.
MAX_READ_SIZE = 2 * 1024 * 1024


def check_read_size(size, max_read_size):
    """Refuse a read of more than max_read_size bytes."""
    if size > max_read_size:
        raise OSError(f"read of {size} bytes refused, more than {max_read_size}")


class S3RangeFile(io.RawIOBase):  # pylint: disable=too-many-instance-attributes
    """
    A read-only, seekable file over an S3 object, fetched with ranged GET requests.

    Opening fetches the end of the object (tail_size bytes), which gives its size,
    its ETag and, for a zip archive, the central directory that zipfile reads first:
    an archive smaller than tail_size costs one request, a larger one usually two
    (the end, then the members read). Every later request carries the ETag: if the
    object changes while it is read, S3 refuses it (ClientError, PreconditionFailed)
    instead of mixing versions. A read of more than max_read_size bytes raises OSError.
    """

    def __init__(
        self,
        client,
        bucket,
        key,
        tail_size=DEFAULT_BUFFER_SIZE,
        max_read_size=MAX_READ_SIZE,
    ):
        super().__init__()
        self.max_read_size = max_read_size
        self.client = client
        self.object = {"Bucket": bucket, "Key": key}
        self.position = 0
        self.requests = 0
        self.fetched_bytes = 0
        try:
            response = self._get(Range=f"bytes=-{tail_size}")
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "InvalidRange":
                raise
            # An empty object has no range to fetch.
            head = client.head_object(**self.object)
            self.size, self.etag, self.tail = head["ContentLength"], head["ETag"], b""
        else:
            self.etag = response["ETag"]
            with response["Body"] as body:
                self.tail = body.read()
            # Content-Range: bytes <first>-<last>/<size>
            self.size = int(response["ContentRange"].rsplit("/", 1)[1])
            self._check(self.tail, min(tail_size, self.size))
        self.fetched_bytes = len(self.tail)

    @property
    def tail_start(self):
        """Position of the first byte of the end of the object fetched when opening."""
        return self.size - len(self.tail)

    def _get(self, **kwargs):
        """Send a GET request for the object."""
        response = self.client.get_object(**self.object, **kwargs)
        self.requests += 1
        return response

    @staticmethod
    def _check(data, expected):
        """Refuse a response shorter or longer than the range asked for."""
        if len(data) != expected:
            raise OSError(f"expected {expected} bytes from storage, received {len(data)}")

    def _fetch(self, start, end):
        """Return the bytes from start to end (included) of the object."""
        length = end - start + 1
        check_read_size(length, self.max_read_size)
        if start >= self.tail_start:
            return self.tail[start - self.tail_start : end - self.tail_start + 1]
        response = self._get(Range=f"bytes={start}-{end}", IfMatch=self.etag)
        with response["Body"] as body:
            data = body.read()
        self._check(data, length)
        self.fetched_bytes += len(data)
        return data

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        self._checkClosed()
        return self.position

    def seek(self, offset, whence=io.SEEK_SET):
        self._checkClosed()
        if whence not in (io.SEEK_SET, io.SEEK_CUR, io.SEEK_END):
            raise ValueError(f"invalid whence ({whence})")
        start = {io.SEEK_SET: 0, io.SEEK_CUR: self.position, io.SEEK_END: self.size}[whence]
        if start + offset < 0:
            raise ValueError("negative seek position")
        self.position = start + offset
        return self.position

    def readinto(self, buffer):
        self._checkClosed()
        view = memoryview(buffer).cast("B")
        if self.position >= self.size or len(view) == 0:
            return 0
        data = self._fetch(self.position, min(self.position + len(view), self.size) - 1)
        view[: len(data)] = data
        self.position += len(data)
        return len(data)

    def readall(self):
        """Read up to the end in one request, not in blocks of 8 KB."""
        self._checkClosed()
        if self.position >= self.size:
            return b""
        data = self._fetch(self.position, self.size - 1)
        self.position = self.size
        return data


class S3RangeReader(io.BufferedReader):
    """
    A buffered S3RangeFile, in its range_file attribute. A read of more than its
    limit is refused before a buffer of the size asked for is allocated: read() is
    the method zipfile uses; readline() and read1() are not bounded.
    """

    def __init__(self, range_file, buffer_size=DEFAULT_BUFFER_SIZE):
        super().__init__(range_file, buffer_size=buffer_size)
        self.range_file = range_file

    def read(self, size=-1):
        # Clamp to what is left to read, buffered bytes included, before calling the
        # parent: a read too large fails without moving the position, and no buffer
        # of the size asked for is allocated.
        remaining = max(self.range_file.size - self.tell(), 0)
        size = remaining if size is None or size < 0 else min(size, remaining)
        check_read_size(size, self.range_file.max_read_size)
        return super().read(size)


def open_s3_range_file(
    client, bucket, key, buffer_size=DEFAULT_BUFFER_SIZE, max_read_size=MAX_READ_SIZE
):
    """
    Open an S3 object as a buffered, seekable binary file (S3RangeReader). The end of
    the object, up to buffer_size bytes, is fetched when opening; a later request
    fetches at least buffer_size bytes, if the object has them, and a read of more
    than max_read_size bytes raises OSError.
    """
    range_file = S3RangeFile(
        client, bucket, key, tail_size=buffer_size, max_read_size=max_read_size
    )
    return S3RangeReader(range_file, buffer_size=buffer_size)
