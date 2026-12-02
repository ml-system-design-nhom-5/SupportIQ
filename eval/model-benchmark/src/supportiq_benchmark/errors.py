"""Typed exceptions for the offline multi-model intent benchmark."""

from pathlib import Path
from typing import Self

__all__ = (
    "BenchmarkConfigError",
    "BenchmarkError",
    "BenchmarkIntegrityError",
    "BundleLoadError",
    "ChecksumMismatchError",
    "DownloadFailedError",
    "TaxonomyMismatchError",
)


class BenchmarkError(Exception):
    """Root error class for benchmark failures (PY-20)."""


class BenchmarkConfigError(BenchmarkError):
    """Raised when CLI options or paths fail validation."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)

    @classmethod
    def bitext_not_found(cls, csv_path: Path) -> Self:
        return cls(f"Invalid benchmark configuration: Bitext CSV not found at {csv_path}")

    @classmethod
    def bitext_missing_columns(cls) -> Self:
        return cls(
            "Invalid benchmark configuration: Bitext CSV requires 'instruction' "
            "and 'intent' columns"
        )

    @classmethod
    def gate_run_not_found(cls, gate_run_path: Path) -> Self:
        return cls(f"Invalid benchmark configuration: Gate run file not found at {gate_run_path}")


class BenchmarkIntegrityError(BenchmarkError):
    """Raised when benchmark dataset files or manifest fail integrity checks."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)

    @classmethod
    def missing_contract_schema(cls, schema_path: Path) -> Self:
        return cls(f"Benchmark integrity check failed for {schema_path}: missing IntentLabel.yaml")

    @classmethod
    def missing_manifest(cls, manifest_path: Path) -> Self:
        return cls(
            f"Benchmark integrity failed for {manifest_path}: missing intent/v2 manifest.json"
        )

    @classmethod
    def invalid_manifest(cls, manifest_path: Path) -> Self:
        return cls(
            f"Benchmark integrity failed for {manifest_path}: invalid 'files' checksum table"
        )

    @classmethod
    def missing_manifest_hash(cls, manifest_path: Path, filename: str) -> Self:
        return cls(f"Benchmark integrity failed for {manifest_path}: missing hash for {filename}")

    @classmethod
    def missing_file(cls, path: Path) -> Self:
        return cls(f"Benchmark integrity check failed for {path}: missing benchmark file")

    @classmethod
    def invalid_bitext_row(cls, csv_path: Path, row_index: int) -> Self:
        return cls(
            f"Benchmark integrity check failed for {csv_path}: invalid row at index {row_index}"
        )

    @classmethod
    def unknown_intent(cls, path: Path, intent_text: str) -> Self:
        return cls(f"Benchmark integrity check failed for {path}: unknown intent {intent_text!r}")

    @classmethod
    def invalid_json_object(cls, path: Path) -> Self:
        return cls(f"Benchmark integrity check failed for {path}: expected JSON object")


class ChecksumMismatchError(BenchmarkError):
    """Raised when a downloaded or cached artifact SHA-256 differs from expected."""

    def __init__(self, path: Path, expected: str, observed: str) -> None:
        super().__init__(f"SHA-256 mismatch for {path}: expected {expected}, observed {observed}")


class DownloadFailedError(BenchmarkError):
    """Raised when fetching or unpacking a remote release asset fails."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)

    @classmethod
    def invalid_redirect(cls, source: str) -> Self:
        return cls(f"Download failed for {source}: invalid HTTPS redirect")

    @classmethod
    def http_status(cls, source: str, status_code: int) -> Self:
        return cls(f"Download failed for {source}: HTTP {status_code}")

    @classmethod
    def too_many_redirects(cls, source: str) -> Self:
        return cls(f"Download failed for {source}: too many redirects")

    @classmethod
    def transport_error(cls, source: str, detail: str) -> Self:
        return cls(f"Download failed for {source}: {detail}")

    @classmethod
    def unsafe_archive_entry(cls, archive_path: Path, member_name: str) -> Self:
        return cls(f"Download failed for {archive_path}: unsafe tar entry {member_name}")

    @classmethod
    def path_escape(cls, archive_path: Path, member_name: str) -> Self:
        return cls(f"Download failed for {archive_path}: path escape in {member_name}")


class BundleLoadError(BenchmarkError):
    """Raised when loading model weights or restricted baseline pickle fails."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)

    @classmethod
    def disallowed_pickle_global(cls, model_id: str, full_name: str) -> Self:
        return cls(f"Failed to load model {model_id}: disallowed pickle global {full_name}")

    @classmethod
    def missing_bundle(cls, model_id: str, model_dir: Path) -> Self:
        return cls(f"Failed to load model {model_id}: missing bundle.joblib in {model_dir}")

    @classmethod
    def model_card_mismatch(cls, model_id: str, declared_model_id: str) -> Self:
        return cls(
            f"Failed to load model {model_id}: model_card.json declares {declared_model_id!r}"
        )

    @classmethod
    def unpickle_failed(cls, model_id: str, detail: str) -> Self:
        return cls(f"Failed to load model {model_id}: unpickle failed: {detail}")

    @classmethod
    def missing_components(cls, model_id: str) -> Self:
        return cls(
            f"Failed to load model {model_id}: missing vectorizer and estimator in bundle.joblib"
        )

    @classmethod
    def missing_model_folder(cls, model_id: str, source: Path) -> Self:
        return cls(f"Failed to load model {model_id}: model folder not found at {source}")

    @classmethod
    def transformers_load_failed(cls, model_id: str, detail: str) -> Self:
        return cls(f"Failed to load model {model_id}: could not load weights: {detail}")

    @classmethod
    def torch_missing(cls) -> Self:
        return cls(
            "Failed to load model torch: PyTorch is not installed "
            "(run with `--group torch` on Linux)"
        )


class TaxonomyMismatchError(BenchmarkError):
    """Raised when a model label mapping fails to match the 46 canonical intents."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)

    @classmethod
    def contract_label_count(cls, expected: int, observed: int) -> Self:
        return cls(
            f"Label taxonomy mismatch for contract: expected {expected} labels, got {observed}"
        )

    @classmethod
    def label_count_mismatch(cls, model_id: str, expected: int, observed: int) -> Self:
        return cls(
            f"Label taxonomy mismatch for {model_id}: expected {expected} labels, found {observed}"
        )

    @classmethod
    def missing_labels(cls, model_id: str, missing_count: int, first_missing: str) -> Self:
        return cls(
            f"Label taxonomy mismatch for {model_id}: "
            f"missing {missing_count} canonical labels (first: {first_missing})"
        )
