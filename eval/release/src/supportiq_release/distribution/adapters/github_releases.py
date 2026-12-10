"""Read the GitHub Release of a release ID, and download its archive, over the GitHub REST API.

The download takes this path only with a token; without one it takes the direct link of
`github_direct_link.py` (release download design, amended on 2026-12-10). The release is
`GET /repos/{owner}/{repo}/releases/tags/{tag}`, whose tag is the release ID, and its archive is
`GET /repos/{owner}/{repo}/releases/assets/{asset_id}` with `Accept: application/octet-stream`,
which answers `200` or redirects with `302` (GitHub: Release assets). The token, when there is
one, goes only in the first request to `api.github.com`, never after a redirect (ADR-0030,
Download, statement 2). The client, the redirects, and the body follow `github_http.py`.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import cast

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
    send,
    write_body,
)
from supportiq_release.distribution.domain import (
    AssetState,
    ReleaseAsset,
    ReleaseProblem,
    ReleaseRefusedError,
)

GITHUB_API_ORIGIN = "https://api.github.com"
_JSON_MEDIA_TYPE = "application/vnd.github+json"


@dataclass(frozen=True, slots=True)
class AssetArchive:
    """The archive asset of a GitHub Release, downloaded through the GitHub API.

    Attributes:
        access: The token and the transport.
        asset: The uploaded archive asset of the release.
    """

    access: GitHubAccess
    asset: ReleaseAsset

    @property
    def size_bytes(self) -> int:
        """Return the size that GitHub states for the asset."""
        return self.asset.size_bytes

    async def download(self, destination: Path) -> None:
        """Download the asset into a new file, as `download_asset` does."""
        await download_asset(self.access, self.asset, destination)


async def look_up_assets(access: GitHubAccess, release_id: str) -> tuple[ReleaseAsset, ...]:
    """Read the assets of the published GitHub Release whose tag is the release ID.

    Args:
        access: The token and the transport.
        release_id: The release ID, already checked against its pattern.

    Returns:
        Every asset of the release.

    Raises:
        ReleaseRefusedError: No published release has that tag (`404`).
        GitHubUnreachableError: The request failed, was rate-limited, or the answer is not a
            release.
    """
    url = f"{GITHUB_API_ORIGIN}/repos/{REPOSITORY}/releases/tags/{release_id}"
    async with new_client(access) as client:
        response = await send(client, _first_request(client, access, url, _JSON_MEDIA_TYPE))
        try:
            if response.status_code == HTTPStatus.NOT_FOUND:
                raise ReleaseRefusedError(ReleaseProblem.NOT_PUBLISHED)
            check_ok(response)
            body = await response.aread()
        finally:
            await response.aclose()
    return _assets(body)


async def download_asset(access: GitHubAccess, asset: ReleaseAsset, destination: Path) -> None:
    """Download the content of an asset into a new file, following at most 3 redirects.

    Args:
        access: The token and the transport.
        asset: The asset, whose size bounds the download.
        destination: The new file. An existing file is never overwritten.

    Raises:
        GitHubUnreachableError: A request failed, was rate-limited, or redirected to a URL that
            is not `https://`, or more than 3 times.
        ReleaseRefusedError: The body has another length than the asset states.
        OSError: The file cannot be written.
    """
    url = f"{GITHUB_API_ORIGIN}/repos/{REPOSITORY}/releases/assets/{asset.asset_id}"
    async with new_client(access) as client:
        request = _first_request(client, access, url, ARCHIVE_MEDIA_TYPE)
        response = await follow_redirects(client, request, ARCHIVE_MEDIA_TYPE)
        try:
            check_ok(response)
            await write_body(response, destination, asset.size_bytes)
        finally:
            await response.aclose()


def _first_request(
    client: httpx.AsyncClient, access: GitHubAccess, url: str, media_type: str
) -> httpx.Request:
    headers = request_headers(media_type)
    if access.token is not None:
        headers["Authorization"] = f"Bearer {access.token.get_secret_value()}"
    return client.build_request("GET", url, headers=headers)


def _assets(body: bytes) -> tuple[ReleaseAsset, ...]:
    # The answer of GitHub is untrusted until it has the shape of a release (CODE-32). Each cast
    # below follows the isinstance check that proves it (PY-12).
    try:
        release: object = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise GitHubUnreachableError(NetworkProblem.RESPONSE_INVALID) from error
    if not isinstance(release, dict):
        raise GitHubUnreachableError(NetworkProblem.RESPONSE_INVALID)
    assets = cast("Mapping[str, object]", release).get("assets")
    if not isinstance(assets, list):
        raise GitHubUnreachableError(NetworkProblem.RESPONSE_INVALID)
    return tuple(_asset(entry) for entry in cast("list[object]", assets))


def _asset(entry: object) -> ReleaseAsset:
    if not isinstance(entry, dict):
        raise GitHubUnreachableError(NetworkProblem.RESPONSE_INVALID)
    fields = cast("Mapping[str, object]", entry)
    asset_id, name, state, size = (fields.get(key) for key in ("id", "name", "state", "size"))
    is_valid = (
        _is_count(asset_id)
        and isinstance(name, str)
        and state in tuple(AssetState)
        and _is_count(size)
    )
    if not is_valid:
        raise GitHubUnreachableError(NetworkProblem.RESPONSE_INVALID)
    return ReleaseAsset(
        asset_id=cast("int", asset_id),
        name=cast("str", name),
        state=AssetState(cast("str", state)),
        size_bytes=cast("int", size),
    )


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0
