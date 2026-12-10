"""The direct link: `HEAD` reads the size of the last answer, `GET` downloads, never the API."""

import asyncio
from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from supportiq_release.distribution.adapters import (
    GitHubAccess,
    GitHubUnreachableError,
    LinkedArchive,
    LinkedArchiveMissingError,
    LinkRefusedError,
    NetworkProblem,
    direct_link,
    look_up_linked_archive,
)
from supportiq_release.distribution.domain import ReleaseProblem, ReleaseRefusedError
from tests.unit.candidate.fakes import RELEASE_ID
from tests.unit.distribution.fakes import ARCHIVE_NAME, REDIRECT_ORIGIN, FakeGitHub

ARCHIVE = b"archive bytes"


def _access(github: FakeGitHub, token: str | None = None) -> GitHubAccess:
    return GitHubAccess(
        token=None if token is None else SecretStr(token), transport=github.transport()
    )


def _look_up(github: FakeGitHub, token: str | None = None) -> LinkedArchive:
    return asyncio.run(look_up_linked_archive(_access(github, token), RELEASE_ID))


def _download(github: FakeGitHub, destination: Path, size_bytes: int = len(ARCHIVE)) -> None:
    archive = LinkedArchive(_access(github), RELEASE_ID, size_bytes)
    asyncio.run(archive.download(destination))


def test_head_reads_the_size_of_the_last_answer_not_of_the_redirect() -> None:
    github = FakeGitHub(archive=ARCHIVE)

    archive = _look_up(github)

    assert archive.size_bytes == len(ARCHIVE)
    link, redirected = github.requests
    assert str(link.url) == direct_link(RELEASE_ID)
    assert str(link.url) == (
        f"https://github.com/ml-system-design-nhom-5/SupportIQ/releases/download/{RELEASE_ID}"
        f"/{ARCHIVE_NAME}"
    )
    assert redirected.url.host == "release-assets.example.test"
    assert github.methods() == ["HEAD", "HEAD"]
    assert link.headers["accept-encoding"] == "identity"


def test_a_token_in_the_access_is_never_sent_on_the_direct_link(tmp_path: Path) -> None:
    github = FakeGitHub(archive=ARCHIVE)
    access = _access(github, "synthetic-token")

    archive = asyncio.run(look_up_linked_archive(access, RELEASE_ID))
    asyncio.run(archive.download(tmp_path / "archive"))

    assert all("authorization" not in request.headers for request in github.requests)
    assert all(request.url.host != "api.github.com" for request in github.requests)


def test_get_downloads_the_announced_bytes(tmp_path: Path) -> None:
    github = FakeGitHub(archive=ARCHIVE)

    _download(github, tmp_path / "archive")

    assert (tmp_path / "archive").read_bytes() == ARCHIVE
    assert github.methods() == ["GET", "GET"]


def test_a_404_is_a_failed_check_that_names_its_four_causes() -> None:
    github = FakeGitHub(archive=ARCHIVE, link_status=HTTPStatus.NOT_FOUND)

    with pytest.raises(LinkedArchiveMissingError) as missing:
        _look_up(github)

    message = str(missing.value)
    assert (missing.value.problem, missing.value.release_id) == (
        ReleaseProblem.NO_ARCHIVE_AT_THE_DIRECT_LINK,
        RELEASE_ID,
    )
    assert "no_archive_at_the_direct_link" in message
    assert all(cause in message for cause in (RELEASE_ID, "draft", ARCHIVE_NAME, "private"))


def _refused_by_the_link(github: FakeGitHub, status: int) -> None:
    github.link_status = status


def _refused_by_the_redirect_host(github: FakeGitHub, status: int) -> None:
    github.final_status = status


@pytest.mark.parametrize("status", [HTTPStatus.FORBIDDEN, HTTPStatus.TOO_MANY_REQUESTS])
@pytest.mark.parametrize("refuse", [_refused_by_the_link, _refused_by_the_redirect_host])
def test_a_403_or_429_is_a_rate_limit_whose_way_out_is_the_token(
    status: int, refuse: Callable[[FakeGitHub, int], None]
) -> None:
    github = FakeGitHub(archive=ARCHIVE)
    refuse(github, status)

    with pytest.raises(LinkRefusedError) as failed:
        _look_up(github)

    assert (failed.value.problem, failed.value.status) == (NetworkProblem.RATE_LIMITED, status)
    assert "SUPPORTIQ_RELEASE_TOKEN" in str(failed.value)
    assert REDIRECT_ORIGIN not in str(failed.value)


@pytest.mark.parametrize(
    ("status", "problem"),
    [
        (HTTPStatus.UNAUTHORIZED, NetworkProblem.UNEXPECTED_STATUS),
        (HTTPStatus.INTERNAL_SERVER_ERROR, NetworkProblem.SERVER_ERROR),
        (HTTPStatus.BAD_GATEWAY, NetworkProblem.SERVER_ERROR),
    ],
)
def test_a_401_or_a_5xx_is_a_network_failure_that_never_blames_a_token(
    status: int, problem: NetworkProblem
) -> None:
    github = FakeGitHub(archive=ARCHIVE, final_status=status)

    with pytest.raises(GitHubUnreachableError) as failed:
        _look_up(github, "synthetic-token")

    assert (failed.value.problem, failed.value.status) == (problem, status)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"content-length": "abc"},
        {"content-length": "-1"},
        {"content-length": " 13"},
        {"content-length": "1_3"},
        {"content-length": "2147483648"},
        {"content-length": "12345678901"},
        {"content-length": "13", "content-encoding": "gzip"},
    ],
    ids=[
        "missing",
        "text",
        "negative",
        "space",
        "underscore",
        "over-2-gib",
        "eleven-digits",
        "encoded",
    ],
)
def test_head_without_a_usable_size_is_an_invalid_answer(headers: dict[str, str]) -> None:
    github = FakeGitHub(archive=ARCHIVE, final_headers={"HEAD": headers})

    with pytest.raises(GitHubUnreachableError) as failed:
        _look_up(github)

    assert failed.value.problem is NetworkProblem.RESPONSE_INVALID


def test_head_with_digits_of_another_script_is_an_invalid_answer() -> None:
    # Arabic-Indic 1 and 3, sent as UTF-8 bytes, which httpx decodes; `int` would read 13.
    def answer(_request: httpx.Request) -> httpx.Response:
        size = "١٣".encode()
        return httpx.Response(HTTPStatus.OK, headers=[(b"content-length", size)])

    access = GitHubAccess(token=None, transport=httpx.MockTransport(answer))

    with pytest.raises(GitHubUnreachableError) as failed:
        asyncio.run(look_up_linked_archive(access, RELEASE_ID))

    assert failed.value.problem is NetworkProblem.RESPONSE_INVALID


@pytest.mark.parametrize(
    "headers",
    [{}, {"content-length": str(len(ARCHIVE)), "content-encoding": "gzip"}],
    ids=["missing", "encoded"],
)
def test_get_without_a_usable_size_writes_nothing(tmp_path: Path, headers: dict[str, str]) -> None:
    github = FakeGitHub(archive=ARCHIVE, final_headers={"GET": headers})

    with pytest.raises(GitHubUnreachableError) as failed:
        _download(github, tmp_path / "archive")

    assert failed.value.problem is NetworkProblem.RESPONSE_INVALID
    assert not (tmp_path / "archive").exists()


def test_get_that_announces_another_size_than_head_writes_nothing(tmp_path: Path) -> None:
    github = FakeGitHub(archive=ARCHIVE)

    with pytest.raises(ReleaseRefusedError) as refused:
        _download(github, tmp_path / "archive", size_bytes=len(ARCHIVE) + 1)

    assert refused.value.problem is ReleaseProblem.ANNOUNCED_SIZE_DIFFERS
    assert not (tmp_path / "archive").exists()


@pytest.mark.parametrize("body", [ARCHIVE + b"more", ARCHIVE[:-1]], ids=["longer", "shorter"])
def test_a_body_of_another_length_than_announced_is_a_failed_check(
    tmp_path: Path, body: bytes
) -> None:
    github = FakeGitHub(archive=body, asset_size=len(ARCHIVE))

    with pytest.raises(ReleaseRefusedError) as refused:
        _download(github, tmp_path / "archive")

    assert refused.value.problem is ReleaseProblem.DOWNLOAD_SIZE_DIFFERS


@pytest.mark.parametrize(
    "redirects",
    [
        ["http://release-assets.example.test/archive"],
        [f"{REDIRECT_ORIGIN}/hop-{index}" for index in range(4)],
    ],
    ids=["plain-http", "fourth-redirect"],
)
def test_a_redirect_that_is_not_allowed_is_a_network_failure(redirects: list[str]) -> None:
    github = FakeGitHub(archive=ARCHIVE, redirects=redirects)

    with pytest.raises(GitHubUnreachableError) as failed:
        _look_up(github)

    assert failed.value.problem is NetworkProblem.REDIRECT_REFUSED
    assert "release-assets" not in str(failed.value)


def test_three_redirects_are_followed() -> None:
    github = FakeGitHub(
        archive=ARCHIVE, redirects=[f"{REDIRECT_ORIGIN}/hop-{index}" for index in range(3)]
    )

    assert _look_up(github).size_bytes == len(ARCHIVE)
    assert github.methods() == ["HEAD"] * 4


def test_a_redirect_without_a_location_is_an_invalid_answer() -> None:
    def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(HTTPStatus.FOUND)

    access = GitHubAccess(token=None, transport=httpx.MockTransport(answer))

    with pytest.raises(GitHubUnreachableError) as failed:
        asyncio.run(look_up_linked_archive(access, RELEASE_ID))

    assert failed.value.problem is NetworkProblem.RESPONSE_INVALID


@pytest.mark.parametrize(
    ("failure", "problem"),
    [
        (httpx.ConnectError, NetworkProblem.CONNECTION_FAILED),
        (httpx.ReadTimeout, NetworkProblem.TIMED_OUT),
    ],
)
def test_a_request_that_fails_in_transport_is_a_network_failure(
    failure: type[httpx.TransportError], problem: NetworkProblem
) -> None:
    github = FakeGitHub(archive=ARCHIVE, failure=failure("failed"))

    with pytest.raises(GitHubUnreachableError) as failed:
        _look_up(github)

    assert failed.value.problem is problem
