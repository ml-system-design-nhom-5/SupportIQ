"""Verified download, checksum verification, and safe unpacking for release archives."""

import hashlib
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx

from supportiq_benchmark.domain import FetchPolicy
from supportiq_benchmark.errors import (
    ChecksumMismatchError,
    DownloadFailedError,
)

__all__ = (
    "resolve_baselines_root",
    "resolve_bge_encoder_directory",
    "resolve_fit3_directory",
    "resolve_v1_directory",
)

_HTTP_OK = 200
_HTTP_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 5
_DOWNLOAD_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
_CHUNK_BYTES = 1024 * 1024

_BASELINES_TAG = "baselines-03-11-2026-00"
_BASELINES_ASSET = "baselines-03-11-2026-00.tar.gz"
_BASELINES_SHA256 = "04e9dfd784d3bfd2614d6a144b4d05bb8b394e30077631ae7b1c801764904887"

_FIT3_TAG = "fit3-v19"
_FIT3_ASSET = "fit3-v19.zip"
_FIT3_SHA256 = "51cfa21feecfcf040096b140d3bc2d158433e80c907e93153732fada3ea8dad7"

_V1_TAG = "v2.0.0-model"
_V1_ASSET = "distilbert-supportiq.zip"
_V1_SHA256 = "1f32feaa04c49c71add7481115b9a238710a42d0c3888960bf35231e2a93cad7"

_BGE_TAG = "v2.0.0-model"
_BGE_ASSET = "bge-small-en-v1.5-hf-cache.zip"
_BGE_SHA256 = "90b90854c719403d5c972a8889bf650f88336dd379ad15fe925b3f9ac0d6022e"
_BGE_CACHE_SUBDIR = "v2.0.0-model--bge-small-en-v1.5"
_BGE_SNAPSHOT_REV = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"

_GITHUB_RELEASE_PREFIX = "https://github.com/ml-system-design-nhom-5/SupportIQ/releases/download"


@dataclass(frozen=True, slots=True)
class _ArchiveSpec:
    tag: str
    asset_name: str
    expected_sha256: str
    cache_subdir: str | None = None


def default_cache_dir() -> Path:
    """Return `$HOME/.cache/supportiq/benchmarks`."""
    return Path.home() / ".cache" / "supportiq" / "benchmarks"


def resolve_baselines_root(
    explicit_dir: Path | None,
    *,
    fetch_policy: FetchPolicy,
    release_token: str | None = None,
) -> Path | None:
    """Locate or fetch `baselines-03-11-2026-00` extracted directory."""
    if explicit_dir is not None:
        return explicit_dir if explicit_dir.is_dir() else None
    spec = _ArchiveSpec(_BASELINES_TAG, _BASELINES_ASSET, _BASELINES_SHA256)
    return _ensure_archive_ready(spec, fetch_policy=fetch_policy, release_token=release_token)


def resolve_fit3_directory(
    explicit_dir: Path | None,
    *,
    fetch_policy: FetchPolicy,
    release_token: str | None = None,
) -> Path | None:
    """Locate or fetch `fit3-v19` directory containing `config.json` and `model.safetensors`."""
    if explicit_dir is not None:
        return explicit_dir if explicit_dir.is_dir() else None
    spec = _ArchiveSpec(_FIT3_TAG, _FIT3_ASSET, _FIT3_SHA256)
    extracted = _ensure_archive_ready(spec, fetch_policy=fetch_policy, release_token=release_token)
    if extracted is None:
        return None
    nested = extracted / "fit3-v19"
    return nested if nested.is_dir() else extracted


def resolve_v1_directory(
    explicit_dir: Path | None,
    *,
    fetch_policy: FetchPolicy,
    release_token: str | None = None,
) -> Path | None:
    """Locate or fetch `v1.0.0` (`distilbert-supportiq`) directory."""
    if explicit_dir is not None:
        return explicit_dir if explicit_dir.is_dir() else None
    spec = _ArchiveSpec(_V1_TAG, _V1_ASSET, _V1_SHA256)
    extracted = _ensure_archive_ready(spec, fetch_policy=fetch_policy, release_token=release_token)
    if extracted is None:
        return None
    nested = extracted / "distilbert-supportiq"
    return nested if nested.is_dir() else extracted


def resolve_bge_encoder_directory(
    explicit_dir: Path | None,
    *,
    fetch_policy: FetchPolicy,
    release_token: str | None = None,
) -> Path | None:
    """Locate or fetch `BAAI/bge-small-en-v1.5` encoder directory from HF cache zip."""
    if explicit_dir is not None:
        return _locate_encoder_snapshot(explicit_dir) if explicit_dir.is_dir() else None
    spec = _ArchiveSpec(
        _BGE_TAG,
        _BGE_ASSET,
        _BGE_SHA256,
        cache_subdir=_BGE_CACHE_SUBDIR,
    )
    extracted = _ensure_archive_ready(spec, fetch_policy=fetch_policy, release_token=release_token)
    if extracted is None:
        return None
    return _locate_encoder_snapshot(extracted)


def _locate_encoder_snapshot(root: Path) -> Path | None:
    if (root / "config.json").is_file() and (root / "model.safetensors").is_file():
        return root
    direct_snap = root / "snapshots" / _BGE_SNAPSHOT_REV
    if (direct_snap / "config.json").is_file():
        return direct_snap
    for config_path in sorted(root.rglob("config.json")):
        if ".no_exist" in config_path.parts or "refs" in config_path.parts:
            continue
        if (config_path.parent / "model.safetensors").is_file():
            return config_path.parent
    return None


def _ensure_archive_ready(
    spec: _ArchiveSpec,
    *,
    fetch_policy: FetchPolicy,
    release_token: str | None,
) -> Path | None:
    cache_root = default_cache_dir()
    extract_dir = cache_root / (spec.cache_subdir or spec.tag)
    marker = extract_dir / ".verified.sha256"
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == spec.expected_sha256:
        return extract_dir
    if fetch_policy is FetchPolicy.CACHE_ONLY:
        return None

    cache_root.mkdir(parents=True, exist_ok=True)
    archive_path = cache_root / spec.asset_name
    url = f"{_GITHUB_RELEASE_PREFIX}/{spec.tag}/{spec.asset_name}"
    _download_verified(url, archive_path, spec.expected_sha256, release_token=release_token)
    _extract_safely(archive_path, extract_dir)
    marker.write_text(spec.expected_sha256, encoding="utf-8")
    return extract_dir


def _download_verified(
    url: str,
    destination: Path,
    expected_sha256: str,
    *,
    release_token: str | None,
) -> None:
    if destination.is_file() and _sha256_file(destination) == expected_sha256:
        return

    partial_path = destination.with_suffix(f"{destination.suffix}.partial")
    try:
        _stream_https(url, partial_path, release_token=release_token)
        observed = _sha256_file(partial_path)
    except (httpx.HTTPError, OSError) as error:
        partial_path.unlink(missing_ok=True)
        raise DownloadFailedError.transport_error(url, str(error)) from error
    if observed != expected_sha256:
        partial_path.unlink(missing_ok=True)
        raise ChecksumMismatchError(destination, expected_sha256, observed)
    partial_path.replace(destination)


def _stream_https(initial_url: str, destination: Path, *, release_token: str | None) -> None:
    current_url = initial_url
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=_DOWNLOAD_TIMEOUT) as client:
        for step in range(_MAX_REDIRECTS + 1):
            headers: dict[str, str] = {"User-Agent": "supportiq-benchmark"}
            if step == 0 and release_token:
                headers["Authorization"] = f"Bearer {release_token}"
            with client.stream("GET", current_url, headers=headers) as response:
                if response.status_code in _HTTP_REDIRECT_CODES:
                    location = response.headers.get("Location")
                    if not location or not location.startswith("https://"):
                        raise DownloadFailedError.invalid_redirect(initial_url)
                    current_url = location
                    continue
                if response.status_code != _HTTP_OK:
                    raise DownloadFailedError.http_status(initial_url, response.status_code)
                with destination.open("wb") as handle:
                    for chunk in response.iter_bytes(chunk_size=_CHUNK_BYTES):
                        handle.write(chunk)
                return
    raise DownloadFailedError.too_many_redirects(initial_url)


def _extract_safely(archive_path: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    if archive_path.suffix == ".zip":
        _extract_zip_safely(archive_path, destination)
        return
    _extract_tar_gz_safely(archive_path, destination)


def _extract_zip_safely(archive_path: Path, destination: Path) -> None:
    resolved_root = destination.resolve()
    with zipfile.ZipFile(archive_path, "r") as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            target = _safe_member_path(resolved_root, member.filename, archive_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member, "r") as source, target.open("wb") as sink:
                while chunk := source.read(_CHUNK_BYTES):
                    sink.write(chunk)


def _extract_tar_gz_safely(archive_path: Path, destination: Path) -> None:
    resolved_root = destination.resolve()
    with tarfile.open(archive_path, "r:gz") as archive:
        for member in archive.getmembers():
            if member.isdir():
                continue
            if not member.isreg():
                raise DownloadFailedError.unsafe_archive_entry(archive_path, member.name)
            target = _safe_member_path(resolved_root, member.name, archive_path)
            extracted_stream = archive.extractfile(member)
            if extracted_stream is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with extracted_stream, target.open("wb") as sink:
                while chunk := extracted_stream.read(_CHUNK_BYTES):
                    sink.write(chunk)


def _safe_member_path(root: Path, member_name: str, archive_path: Path) -> Path:
    candidate = (root / member_name).resolve()
    if root not in candidate.parents and candidate != root:
        raise DownloadFailedError.path_escape(archive_path, member_name)
    return candidate


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK_BYTES):
            hasher.update(chunk)
    return hasher.hexdigest().lower()
