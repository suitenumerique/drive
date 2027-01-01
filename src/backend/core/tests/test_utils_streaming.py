"""Tests for the streaming of synchronous iterators to the ASGI server."""

import threading
import warnings

from django.http import StreamingHttpResponse

import pytest
from asgiref.sync import async_to_sync

from core.utils.streaming import iter_in_threads


async def _collect(chunks):
    return [chunk async for chunk in chunks]


def test_utils_streaming_iter_in_threads_yields_every_chunk_in_order():
    """Every chunk of the iterator comes out, in order."""
    chunks = [b"a", b"bc", b"", b"def"]

    assert async_to_sync(_collect)(iter_in_threads(chunks)) == chunks


def test_utils_streaming_iter_in_threads_empty():
    """An empty iterator yields nothing."""
    assert not async_to_sync(_collect)(iter_in_threads(iter([])))


def test_utils_streaming_iter_in_threads_reads_one_chunk_at_a_time():
    """A chunk is read only when the previous one has been taken, never all in advance."""
    read = []

    def chunks():
        for chunk in (b"1", b"2", b"3"):
            read.append(chunk)
            yield chunk

    async def take_first(stream):
        first = await anext(stream)
        return first, list(read)

    first, read_when_first_came = async_to_sync(take_first)(iter_in_threads(chunks()))

    assert first == b"1"
    assert read_when_first_came == [b"1"]


def test_utils_streaming_iter_in_threads_reads_outside_the_event_loop():
    """The chunks are read in threads: the event loop never waits on the storage."""
    threads = []

    def chunks():
        for chunk in (b"1", b"2"):
            threads.append(threading.get_ident())
            yield chunk

    async def collect_with_loop_thread(stream):
        return threading.get_ident(), await _collect(stream)

    loop_thread, collected = async_to_sync(collect_with_loop_thread)(iter_in_threads(chunks()))

    assert collected == [b"1", b"2"]
    assert loop_thread not in threads


def test_utils_streaming_iter_in_threads_errors_reach_the_server():
    """An error raised by the iterator is raised to whoever reads the stream."""

    def chunks():
        yield b"1"
        raise OSError("storage gone")

    read_stream = async_to_sync(_collect)
    stream = iter_in_threads(chunks())

    with pytest.raises(OSError, match="storage gone"):
        read_stream(stream)


def test_utils_streaming_iter_in_threads_served_chunk_by_chunk_under_asgi():
    """
    Served through ASGI, Django 5.2 streams the asynchronous iterator, without reading a
    synchronous one whole first, which it warns about.
    """
    response = StreamingHttpResponse(iter_in_threads(iter([b"a", b"b"])))

    assert response.is_async
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert async_to_sync(_collect)(aiter(response)) == [b"a", b"b"]
