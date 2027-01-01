"""Read the content of the streamed responses in the tests."""

from asgiref.sync import async_to_sync


async def _collect(chunks):
    return [chunk async for chunk in chunks]


def read_streamed_chunks(response):
    """
    Return the chunks of a response streamed by an asynchronous iterator, as the ASGI
    server reads them.
    """
    assert response.is_async, "the response must stream an asynchronous iterator under ASGI"
    return async_to_sync(_collect)(response.streaming_content)


def read_streamed_content(response):
    """Return the whole content of a response streamed by an asynchronous iterator."""
    return b"".join(read_streamed_chunks(response))
