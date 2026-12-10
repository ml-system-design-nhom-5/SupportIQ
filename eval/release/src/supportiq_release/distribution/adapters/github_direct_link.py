"""Download the archive of a release through its direct link, without the GitHub API.

Without a token, the download sends no request to `api.github.com`, whose anonymous limit is 60
requests per hour for each IP address. It sends `HEAD` to the direct link,
`https://github.com/<repository>/releases/download/<release_id>/<release_id>.tar.gz`, before
anything is written, and later `GET` to the same link (release download design, amended on
2026-12-10). Neither request carries `Authorization`. GitHub documents no stable host for the
redirect, so its host is not restricted: the manifest in git, the archive size, and the checks
of the archive keep the release whole. The size is the `content-length` of the last answer, the
`200` after every redirect; a redirect announces its own length, such as 0.
"""

import re
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path

import httpx

from supportiq_release.distribution.adapters.github_http import (
    ARCHIVE_MEDIA_TYPE,
    REPOSITORY,
    GitHubAccess,
    GitHubUnreachableError,
    NetworkProblem,
    check_ok,
    follow_redirects,
    new_client,
    request_headers,
    write_body,
)
from supportiq_release.distribution.domain import (
    MAX_ARCHIVE_SIZE_BYTES,
    ReleaseProblem,
    ReleaseRefusedError,
    archive_name,
)
from supportiq_release.errors import ReleaseCheckFailedError

_GITHUB_ORIGIN = "https://github.com"
# ASCII digits only: `int` would also take spaces, `_`, and digits of other scripts.
_SIZE_TEXT = re.compile(r"[0-9]{1,10}")
_REFUSED_STATUSES = frozenset({HTTPStatus.FORBIDDEN, HTTPStatus.TOO_MANY_REQUESTS})


class LinkedArchiveMissingError(ReleaseCheckFailedError):
    """The direct link answers `404`. The message names every cause, which GitHub hides alike."""

    def __init__(self, release_id: str) -> None:
        """Build the error with a message that names the four causes of a `404`.

        Args:
            release_id: The release ID, which is also the tag.
        """
        problem = ReleaseProblem.NO_ARCHIVE_AT_THE_DIRECT_LINK
        super().__init__(
            f"The GitHub Release is refused: {problem}. No published GitHub Release has the tag"
            f" {release_id}, the release is a draft, it has no asset named"
            f" {archive_name(release_id)}, or the repository is private."
        )
        self.problem = problem
        self.release_id = release_id


class LinkRefusedError(GitHubUnreachableError):
    """GitHub refused the direct link with `403` or `429`: the token is the way out (status 5)."""

    def __init__(self, status: int) -> None:
        """Build the error as a rate limit, with a message that names the token setting.

        Args:
            status: The HTTP status, `403` or `429`, of the link or of the host of its redirect.
        """
        super().__init__(NetworkProblem.RATE_LIMITED, status)

    def _describe(self, problem: NetworkProblem, status: int | None) -> str:
        return (
            f"{super()._describe(problem, status)}. GitHub refused the direct link of the release:"
            " set SUPPORTIQ_RELEASE_TOKEN to download through the GitHub API instead."
        )


@dataclass(frozen=True, slots=True)
class LinkedArchive:
    """The archive of a release at its direct link, with the size that its `HEAD` announced.

    Attributes:
        access: The transport. A token in it is never sent on this path.
        release_id: The release ID, already checked against its pattern.
        size_bytes: The `content-length` of the last answer of `HEAD`.
    """

    access: GitHubAccess
    release_id: str
    size_bytes: int

    async def download(self, destination: Path) -> None:
        """Download the archive with `GET`, once it announces the size of `HEAD`.

        Args:
            destination: The new file. An existing file is never overwritten.

        Raises:
            LinkedArchiveMissingError: The link answers `404`.
            GitHubUnreachableError: A request failed or was refused, or the answer announces no
                usable size.
            ReleaseRefusedError: The answer announces another size than `HEAD`, or the body has
                another length.
            OSError: The file cannot be written.
        """
        async with new_client(self.access) as client:
            response = await _follow_link(client, "GET", self.release_id)
            try:
                if _announced_size(response, self.release_id) != self.size_bytes:
                    raise ReleaseRefusedError(ReleaseProblem.ANNOUNCED_SIZE_DIFFERS)
                await write_body(response, destination, self.size_bytes)
            finally:
                await response.aclose()


def direct_link(release_id: str) -> str:
    """Return the direct link of the archive of a release.

    Args:
        release_id: The release ID, already checked against its pattern.

    Returns:
        The URL on `github.com`.
    """
    releases = f"{_GITHUB_ORIGIN}/{REPOSITORY}/releases"
    return f"{releases}/download/{release_id}/{archive_name(release_id)}"


async def look_up_linked_archive(access: GitHubAccess, release_id: str) -> LinkedArchive:
    """Read the size of the archive of a release with `HEAD` of its direct link.

    Args:
        access: The transport. A token in it is never sent on this path.
        release_id: The release ID, already checked against its pattern.

    Returns:
        The archive, with the size that the last answer announced.

    Raises:
        LinkedArchiveMissingError: The link answers `404`.
        GitHubUnreachableError: A request failed or was refused, or the answer announces no
            usable size.
    """
    async with new_client(access) as client:
        response = await _follow_link(client, "HEAD", release_id)
        try:
            size_bytes = _announced_size(response, release_id)
        finally:
            await response.aclose()
    return LinkedArchive(access, release_id, size_bytes)


async def _follow_link(client: httpx.AsyncClient, method: str, release_id: str) -> httpx.Response:
    # Built here, never from `access`, so no request of this path carries `Authorization`.
    request = client.build_request(
        method, direct_link(release_id), headers=request_headers(ARCHIVE_MEDIA_TYPE)
    )
    return await follow_redirects(client, request, ARCHIVE_MEDIA_TYPE)


def _announced_size(response: httpx.Response, release_id: str) -> int:
    status = response.status_code
    if status == HTTPStatus.NOT_FOUND:
        raise LinkedArchiveMissingError(release_id)
    if status in _REFUSED_STATUSES:
        raise LinkRefusedError(status)
    check_ok(response)
    # A content encoding would make the bytes received differ from the announced length.
    text = response.headers.get("content-length", "")
    if "content-encoding" in response.headers or _SIZE_TEXT.fullmatch(text) is None:
        raise GitHubUnreachableError(NetworkProblem.RESPONSE_INVALID, status)
    size_bytes = int(text)
    if size_bytes > MAX_ARCHIVE_SIZE_BYTES:
        raise GitHubUnreachableError(NetworkProblem.RESPONSE_INVALID, status)
    return size_bytes
