"""Stream the content of a response to the ASGI server one chunk at a time."""

from asgiref.sync import sync_to_async

_END = object()


async def iter_in_threads(iterator):
    """
    Yield the chunks of a synchronous iterator, reading each one in a thread.

    Served through ASGI, as uvicorn serves Drive, Django 5.2 (the behaviour dates from
    Django 4.2) reads a synchronous iterator given to a StreamingHttpResponse whole, into
    a list, before it sends the first byte: a large download would be held in memory.
    Given this asynchronous iterator, it sends each chunk as soon as it is read, and the
    event loop never waits on the storage.

    The iterator must not touch the database: its chunks are read in threads of the
    default executor, outside of the request's thread.
    """
    iterator = iter(iterator)
    read = sync_to_async(next, thread_sensitive=False)
    while (chunk := await read(iterator, _END)) is not _END:
        yield chunk
