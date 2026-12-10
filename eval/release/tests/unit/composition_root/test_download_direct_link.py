"""`download-release` without a token: the direct link only, with every exit status.

Each test runs in its own folder with the published fake release, its pinned file, a cache inside
it, and a fake GitHub that serves the archive at the direct link, so no test opens a socket
(TEST-16). The path with a token is tested in `test_distribution_commands.py`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest

from supportiq_release.composition_root import cli, distribution_commands
from supportiq_release.composition_root.exit_statuses import (
    EXIT_CHECK_FAILED,
    EXIT_DECLINED,
    EXIT_NETWORK_FAILED,
    EXIT_SUCCESS,
)
from supportiq_release.distribution.adapters import write_pinned_release
from supportiq_release.distribution.domain import PinnedRelease
from tests.unit.candidate.fakes import RELEASE_ID
from tests.unit.distribution.fakes import (
    RECORDS,
    REDIRECT_ORIGIN,
    FakeGitHub,
    archive_of,
    publish_fake_release,
)


@dataclass(frozen=True)
class Download:
    """The fake GitHub, the cache, and the archive of one test."""

    github: FakeGitHub
    cache: Path
    archive: bytes

    def cache_entries(self) -> list[str]:
        """Return every entry of the cache, hidden ones too.

        Returns:
            The names, sorted; none when the cache folder does not exist.
        """
        return sorted(entry.name for entry in self.cache.iterdir()) if self.cache.exists() else []


@pytest.fixture
def download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Download:
    monkeypatch.chdir(tmp_path)
    archive = archive_of(publish_fake_release(tmp_path), tmp_path)
    write_pinned_release(RECORDS, PinnedRelease(RELEASE_ID, len(archive)))
    github = FakeGitHub(archive=archive)
    monkeypatch.setattr(distribution_commands, "github_transport", github.transport)
    cache = tmp_path / "cache"
    monkeypatch.setenv("SUPPORTIQ_RELEASE_CACHE", str(cache))
    monkeypatch.delenv("SUPPORTIQ_RELEASE_TOKEN", raising=False)
    return Download(github, cache, archive)


def _run(*options: str) -> int:
    return cli.main(["download-release", "--release-records", str(RECORDS), *options])


def _declines(_question: str) -> bool:
    return False


def test_without_a_token_the_release_downloads_through_the_direct_link_only(
    download: Download, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()

    status = _run("--yes")

    folder = download.cache / RELEASE_ID
    assert status == EXIT_SUCCESS
    assert capsys.readouterr().out == f"{folder}\n"
    assert download.cache_entries() == [RELEASE_ID]
    assert download.github.methods() == ["HEAD", "HEAD", "GET", "GET"]
    hosts = [request.url.host for request in download.github.requests]
    assert hosts == ["github.com", "release-assets.example.test"] * 2
    assert all("authorization" not in request.headers for request in download.github.requests)


def test_head_comes_before_the_plan_and_its_size_is_the_one_in_the_plan(
    download: Download, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    announced = len(download.archive) + 7
    download.github.final_headers = {"HEAD": {"content-length": str(announced)}}
    monkeypatch.setattr(distribution_commands, "can_answer", lambda: True)
    monkeypatch.setattr(distribution_commands, "confirms", _declines)
    capsys.readouterr()

    status = _run("--release", RELEASE_ID)

    assert status == EXIT_DECLINED
    assert f"Release {RELEASE_ID}: archive of {announced} bytes" in capsys.readouterr().err
    assert download.github.methods() == ["HEAD", "HEAD"]
    assert not download.cache.exists()


# ----- Every failure: its status, the cache unchanged, and no URL of a redirect -----


def _missing(github: FakeGitHub) -> None:
    github.link_status = HTTPStatus.NOT_FOUND


def _refused_by_the_link(github: FakeGitHub) -> None:
    github.link_status = HTTPStatus.FORBIDDEN


def _limited_by_the_redirect_host(github: FakeGitHub) -> None:
    github.final_status = HTTPStatus.TOO_MANY_REQUESTS


def _unauthorized(github: FakeGitHub) -> None:
    github.link_status = HTTPStatus.UNAUTHORIZED


def _server_error(github: FakeGitHub) -> None:
    github.final_status = HTTPStatus.SERVICE_UNAVAILABLE


def _timeout(github: FakeGitHub) -> None:
    github.failure = httpx.ReadTimeout("slow")


def _connection_error(github: FakeGitHub) -> None:
    github.failure = httpx.ConnectError("refused")


def _redirect_to_http(github: FakeGitHub) -> None:
    github.redirects = ["http://release-assets.example.test/archive"]


def _fourth_redirect(github: FakeGitHub) -> None:
    github.redirects = [f"{REDIRECT_ORIGIN}/hop-{index}" for index in range(4)]


def _head_without_a_size(github: FakeGitHub) -> None:
    github.final_headers = {"HEAD": {}}


def _head_with_an_encoding(github: FakeGitHub) -> None:
    size = str(len(github.archive))
    github.final_headers = {"HEAD": {"content-length": size, "content-encoding": "gzip"}}


def _get_without_a_size(github: FakeGitHub) -> None:
    github.final_headers = {"GET": {}}


def _get_of_another_size(github: FakeGitHub) -> None:
    github.final_headers = {"GET": {"content-length": str(len(github.archive) - 1)}}


def _size_differs_from_the_pinned_file(github: FakeGitHub) -> None:
    github.asset_size = len(github.archive) + 1


def _longer_body(github: FakeGitHub) -> None:
    github.asset_size = len(github.archive)
    github.archive += b"x"


def _shorter_body(github: FakeGitHub) -> None:
    github.asset_size = len(github.archive)
    github.archive = github.archive[:-1]


@dataclass(frozen=True)
class FailurePath:
    """One way for the direct link to fail, the status it ends with, and a word of its message."""

    make: Callable[[FakeGitHub], None]
    status: int
    names: str


FAILURE_PATHS = [
    FailurePath(_missing, EXIT_CHECK_FAILED, "private"),
    FailurePath(_refused_by_the_link, EXIT_NETWORK_FAILED, "SUPPORTIQ_RELEASE_TOKEN"),
    FailurePath(_limited_by_the_redirect_host, EXIT_NETWORK_FAILED, "SUPPORTIQ_RELEASE_TOKEN"),
    FailurePath(_unauthorized, EXIT_NETWORK_FAILED, "unexpected_status"),
    FailurePath(_server_error, EXIT_NETWORK_FAILED, "server_error"),
    FailurePath(_timeout, EXIT_NETWORK_FAILED, "timed_out"),
    FailurePath(_connection_error, EXIT_NETWORK_FAILED, "connection_failed"),
    FailurePath(_redirect_to_http, EXIT_NETWORK_FAILED, "redirect_not_https_or_too_many"),
    FailurePath(_fourth_redirect, EXIT_NETWORK_FAILED, "redirect_not_https_or_too_many"),
    FailurePath(_head_without_a_size, EXIT_NETWORK_FAILED, "response_invalid"),
    FailurePath(_head_with_an_encoding, EXIT_NETWORK_FAILED, "response_invalid"),
    FailurePath(_get_without_a_size, EXIT_NETWORK_FAILED, "response_invalid"),
    FailurePath(_get_of_another_size, EXIT_CHECK_FAILED, "announced_size_differs_from_head"),
    FailurePath(_size_differs_from_the_pinned_file, EXIT_CHECK_FAILED, "pinned_file"),
    FailurePath(_longer_body, EXIT_CHECK_FAILED, "downloaded_size_differs"),
    FailurePath(_shorter_body, EXIT_CHECK_FAILED, "downloaded_size_differs"),
]


@pytest.mark.parametrize(
    "failure", FAILURE_PATHS, ids=[path.make.__name__.lstrip("_") for path in FAILURE_PATHS]
)
def test_a_failure_of_the_direct_link_keeps_the_cache_and_shows_no_redirect(
    download: Download,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    failure: FailurePath,
) -> None:
    failure.make(download.github)
    capsys.readouterr()

    status = _run("--yes")

    captured = capsys.readouterr()
    output = captured.out + captured.err + caplog.text
    assert status == failure.status
    assert failure.names in captured.err
    assert "token_refused" not in output
    assert "release-assets" not in output
    assert captured.out == ""
    assert download.cache_entries() == []
    assert all(request.url.host != "api.github.com" for request in download.github.requests)
