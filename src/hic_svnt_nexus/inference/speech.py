"""One exchange at a time with a speech service. Shared by the speech adapters."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Mapping

import httpx

from hic_svnt_nexus.core.config import MAX_SPEECH_TIMEOUT
from hic_svnt_nexus.inference.client import discard_http_logs
from hic_svnt_nexus.inference.exchange import close_after_failure, limit_step, now, raw_body
from hic_svnt_nexus.voice.speech import SpeechError, SpeechErrorCode

# For releasing the resources of an exchange, in addition to its deadline.
_CLEANUP_TIMEOUT = 5.0
_UNAVAILABLE = frozenset({408, 429, 502, 503, 504})


class SpeechService:
    """Admission, deadline, errors and cleanup for the only endpoint that is used.

    ``client`` is shared and stays open; its owner closes it. It must ignore proxies of
    the environment, which could carry recordings elsewhere. There is one place,
    because the services compute one request at a time. Use it from one event loop only.
    """

    def __init__(self, client: httpx.AsyncClient, url: str, timeout: float) -> None:
        # Repeats a rule of the configuration, because copying settings skips it.
        if not 0 < timeout <= MAX_SPEECH_TIMEOUT:
            raise ValueError(f"timeout must be positive, and {MAX_SPEECH_TIMEOUT:g} at most")
        discard_http_logs()  # Also if the client was created elsewhere.
        self._client = client
        self._url = url
        self._timeout = timeout
        # The service is silent while it computes or serves somebody else, so only the
        # deadline limits reading.
        self._network_timeouts = httpx.Timeout(
            connect=client.timeout.connect,
            read=timeout,
            write=client.timeout.write,
            pool=client.timeout.pool,
        )
        self._taken = False

    async def exchange(
        self,
        prepare: Callable[[], Mapping[str, object]],
        expected_headers: Mapping[str, str] | None = None,
    ) -> AsyncGenerator[bytes]:
        """Send a POST request, and yield the undecoded body of a successful answer.

        ``prepare`` returns the content, as arguments of HTTPX. It is called only after
        the place was taken. The place is free again when this generator has ended or
        was closed, and not before; see ``TextToSpeech.synthesize`` for its consumer.
        """
        # No await between the check and the change, so no other task can interfere.
        if self._taken:
            raise SpeechError("busy")
        self._taken = True
        try:
            deadline = now() + self._timeout
            request = self._client.build_request(
                "POST",
                self._url,
                # Decompression could turn a small piece into a huge one.
                headers={"Accept-Encoding": "identity"},
                timeout=self._network_timeouts,
                **prepare(),  # pyright: ignore[reportArgumentType]
            )
            failure: SpeechErrorCode | None = None
            response: httpx.Response | None = None
            receiving = False
            try:
                try:
                    # May fail after the response has arrived, which must be closed then.
                    async with limit_step(deadline, _CLEANUP_TIMEOUT):
                        response = await self._client.send(
                            request, stream=True, follow_redirects=False
                        )
                    # The body of a failure is not read: it may repeat the request.
                    _check_head(response, expected_headers or {})
                    receiving = True
                    chunks = aiter(raw_body(response))
                    while True:
                        # Left before the yield; the next step gets a new one.
                        async with limit_step(deadline, _CLEANUP_TIMEOUT):
                            chunk = await anext(chunks, None)
                        if chunk is None:
                            break
                        yield chunk
                    receiving = False
                except BaseException:
                    if response is not None:
                        await close_after_failure(response, _CLEANUP_TIMEOUT)
                    raise
                async with asyncio.timeout(_CLEANUP_TIMEOUT):
                    await response.aclose()
                # Closing may take longer than the deadline, but success may not.
                if now() >= deadline:
                    raise TimeoutError
            except (TimeoutError, httpx.TimeoutException):
                failure = "timeout"
            except (OSError, httpx.NetworkError, httpx.ProxyError, httpx.RemoteProtocolError):
                # HTTPX does not translate errors while closing, hence OSError.
                failure = "invalid_response" if receiving else "unavailable"
            # Raised outside the handlers, because the original errors hold the request.
            if failure is not None:
                raise SpeechError(failure)
        finally:
            self._taken = False


def _check_head(response: httpx.Response, expected: Mapping[str, str]) -> None:
    status = response.status_code
    if status in _UNAVAILABLE:
        raise SpeechError("unavailable")
    if status >= 400:
        raise SpeechError("service_error")
    if status != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
        # Such as a redirect, or compression that was refused in the request.
        raise SpeechError("invalid_response")
    if any(response.headers.get(name) != value for name, value in expected.items()):
        raise SpeechError("invalid_response")
