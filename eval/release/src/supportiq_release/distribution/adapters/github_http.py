"""The HTTP of the release download that both paths share: the GitHub API and the direct link.

The client reads no proxy setting and no `.netrc` (`trust_env=False`) and follows no redirect by
itself. `follow_redirects` follows at most 3, only to `https://` URLs, and never sends
`Authorization` after the first request, whatever the host (ADR-0030, Download, statement 2). No
request is retried (ERR-12): the caller runs the command again. Every request asks for no content
encoding, and the body of the archive is counted as raw bytes, so its size is the size that
GitHub states or announces.
"""

import asyncio
from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import SecretStr

from supportiq_release.distribution.domain import ReleaseProblem, ReleaseRefusedError
from supportiq_release.errors import NetworkFailedError, ReleaseCommandError

REPOSITORY = "ml-system-design-nhom-5/SupportIQ"
ARCHIVE_MEDIA_TYPE = "application/octet-stream"
# The version of the releases page of the GitHub REST API, read on 2026-11-23.
_API_VERSION = "2026-03-10"
_USER_AGENT = "supportiq-release"
_CONNECT_TIMEOUT_MS = 10_000
# Each read of the body, not the whole download, which takes minutes on a slow line.
_READ_TIMEOUT_MS = 60_000
_MILLISECONDS_PER_SECOND = 1000
_MAX_REDIRECTS = 3
_REDIRECT_STATUSES = frozenset(
    {HTTPStatus.MOVED_PERMANENTLY, HTTPStatus.FOUND, HTTPStatus.TEMPORARY_REDIRECT}
)
_RATE_LIMIT_REMAINING = "x-ratelimit-remaining"


class NetworkProblem(StrEnum):
    """Why a request to GitHub did not give a usable answer."""

    CONNECTION_FAILED = "connection_failed"
    TIMED_OUT = "timed_out"
    RATE_LIMITED = "rate_limited"
    SERVER_ERROR = "server_error"
    UNEXPECTED_STATUS = "unexpected_status"
    RESPONSE_INVALID = "response_invalid"
    REDIRECT_REFUSED = "redirect_not_https_or_too_many"


class GitHubUnreachableError(NetworkFailedError):
    """A request to GitHub failed. The message names the problem and the status, never a header."""

    def __init__(self, problem: NetworkProblem, status: int | None = None) -> None:
        """Build the error with a message that names the problem and the HTTP status.

        Args:
            problem: Why the request failed.
            status: The HTTP status of the answer, when there was one.
        """
        super().__init__(self._describe(problem, status))
        self.problem = problem
        self.status = status

    def _describe(self, problem: NetworkProblem, status: int | None) -> str:
        # A subclass adds what to do, when there is a way out; never a URL.
        where = "" if status is None else f" status={status}"
        return f"The request to GitHub failed: {problem}.{where}"


class TokenRefusedError(ReleaseCommandError):
    """GitHub refused the token (`401`): a setting to fix, not a failure to retry (status 2)."""

    def __init__(self) -> None:
        """Build the error with a message that names the setting, never its value."""
        super().__init__(
            "GitHub refused the token: token_refused. Fix SUPPORTIQ_RELEASE_TOKEN, or unset it"
            " to download anonymously."
        )


@dataclass(frozen=True, slots=True)
class GitHubAccess:
    """How the command reaches GitHub.

    Attributes:
        token: The token of `SUPPORTIQ_RELEASE_TOKEN`, or None for an anonymous request.
        transport: The transport of the client; None for the network. Tests pass a fake.
    """

    token: SecretStr | None
    transport: httpx.AsyncBaseTransport | None = None


class RemoteArchive(Protocol):
    """The archive of a release on GitHub, of a known size, ready to download."""

    @property
    def size_bytes(self) -> int:
        """Return the size of the archive that GitHub states or announces, in bytes."""
        ...

    async def download(self, destination: Path) -> None:
        """Download the archive into a new file, which must then hold exactly `size_bytes`."""
        ...


def new_client(access: GitHubAccess) -> httpx.AsyncClient:
    """Return a client that reads nothing from the environment and follows no redirect.

    Args:
        access: The transport of the client.

    Returns:
        The client, with the timeouts of the download.
    """
    timeout = httpx.Timeout(
        _READ_TIMEOUT_MS / _MILLISECONDS_PER_SECOND,
        connect=_CONNECT_TIMEOUT_MS / _MILLISECONDS_PER_SECOND,
    )
    return httpx.AsyncClient(
        transport=access.transport, timeout=timeout, trust_env=False, follow_redirects=False
    )


def request_headers(media_type: str) -> dict[str, str]:
    """Return the headers of every request, without `Authorization`.

    Args:
        media_type: The value of `Accept`.

    Returns:
        The headers, which ask for no content encoding.
    """
    # No content encoding, so the bytes received are the bytes that GitHub states the size of.
    return {
        "Accept": media_type,
        "Accept-Encoding": "identity",
        "User-Agent": _USER_AGENT,
        "X-GitHub-Api-Version": _API_VERSION,
    }


async def send(client: httpx.AsyncClient, request: httpx.Request) -> httpx.Response:
    """Send one request and return its answer as a stream, which the caller closes.

    Args:
        client: The client of `new_client`.
        request: The request.

    Returns:
        The answer, whose body is not read yet.

    Raises:
        GitHubUnreachableError: The request timed out or failed in transport.
    """
    try:
        return await client.send(request, stream=True)
    except httpx.TimeoutException as error:
        raise GitHubUnreachableError(NetworkProblem.TIMED_OUT) from error
    except httpx.TransportError as error:
        raise GitHubUnreachableError(NetworkProblem.CONNECTION_FAILED) from error


async def follow_redirects(
    client: httpx.AsyncClient, request: httpx.Request, media_type: str
) -> httpx.Response:
    """Send a request, and follow at most 3 redirects with the same method and no token.

    Args:
        client: The client of `new_client`.
        request: The first request, the only one that may carry `Authorization`.
        media_type: The value of `Accept` of every redirected request.

    Returns:
        The first answer that is not a redirect, as a stream, which the caller closes.

    Raises:
        GitHubUnreachableError: A request failed, or a redirect has no `Location`, goes to a URL
            that is not `https://`, or is the fourth one.
    """
    for _hop in range(_MAX_REDIRECTS + 1):
        response = await send(client, request)
        try:
            location = _redirect_location(response)
        except GitHubUnreachableError:
            await response.aclose()
            raise
        if location is None:
            return response
        await response.aclose()
        # Never the token after a redirect, whatever the host (ADR-0030, Download, 2).
        request = client.build_request(
            request.method, location, headers=request_headers(media_type)
        )
    raise GitHubUnreachableError(NetworkProblem.REDIRECT_REFUSED)


def check_ok(response: httpx.Response) -> None:
    """Check that an answer is `200`, and map any other status to its error.

    Args:
        response: The answer, after every redirect.

    Raises:
        TokenRefusedError: A `401` of a request that sent the token.
        GitHubUnreachableError: Any other status that is not `200`.
    """
    status = response.status_code
    if status == HTTPStatus.OK:
        return
    # Only a request that sent the token can blame it: an anonymous request, or one after a
    # redirect, which never carries the token, gets an unexpected status instead.
    if status == HTTPStatus.UNAUTHORIZED and "Authorization" in response.request.headers:
        raise TokenRefusedError
    is_rate_limited = status == HTTPStatus.TOO_MANY_REQUESTS or (
        status == HTTPStatus.FORBIDDEN and response.headers.get(_RATE_LIMIT_REMAINING) == "0"
    )
    if is_rate_limited:
        raise GitHubUnreachableError(NetworkProblem.RATE_LIMITED, status)
    if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        raise GitHubUnreachableError(NetworkProblem.SERVER_ERROR, status)
    raise GitHubUnreachableError(NetworkProblem.UNEXPECTED_STATUS, status)


async def write_body(response: httpx.Response, destination: Path, size_bytes: int) -> None:
    """Write the raw body of an answer into a new file, stopped at the size plus one byte.

    Args:
        response: The `200` answer, as a stream.
        destination: The new file. An existing file is never overwritten.
        size_bytes: The size that the body must have.

    Raises:
        GitHubUnreachableError: The body broke off, or a read timed out.
        ReleaseRefusedError: The body has another length than the size.
        OSError: The file cannot be written.
    """
    written = 0
    with destination.open("xb") as file:
        try:
            # The raw bytes, never decoded, so a content encoding cannot change the size.
            async for chunk in response.aiter_raw():
                written += len(chunk)
                if written > size_bytes:
                    break
                await asyncio.to_thread(file.write, chunk)
        except httpx.TimeoutException as error:
            raise GitHubUnreachableError(NetworkProblem.TIMED_OUT) from error
        except httpx.TransportError as error:
            raise GitHubUnreachableError(NetworkProblem.CONNECTION_FAILED) from error
    if written != size_bytes:
        raise ReleaseRefusedError(ReleaseProblem.DOWNLOAD_SIZE_DIFFERS)


def _redirect_location(response: httpx.Response) -> str | None:
    if response.status_code not in _REDIRECT_STATUSES:
        return None
    location = response.headers.get("location")
    if location is None:
        raise GitHubUnreachableError(NetworkProblem.RESPONSE_INVALID, response.status_code)
    target = response.url.join(location)
    if target.scheme != "https":
        raise GitHubUnreachableError(NetworkProblem.REDIRECT_REFUSED, response.status_code)
    return str(target)
