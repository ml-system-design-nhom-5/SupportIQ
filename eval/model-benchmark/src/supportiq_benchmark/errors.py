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
    "RetrievalEvalError",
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

    @classmethod
    def retrieval_summary_not_found(cls, summary_path: Path) -> Self:
        return cls(
            f"Invalid benchmark configuration: Retrieval summary file not found at {summary_path}"
        )

    @classmethod
    def missing_bge_encoder(cls, source: Path | str) -> Self:
        return cls(
            "Invalid benchmark configuration: BAAI/bge-small-en-v1.5 encoder unavailable "
            f"at {source}"
        )

    @classmethod
    def invalid_http_target(cls, url: str) -> Self:
        return cls(f"Invalid benchmark configuration: ai-service URL must use http/https: {url!r}")

    @classmethod
    def missing_service_token(cls) -> Self:
        return cls("Invalid benchmark configuration: service token required with --ai-service-url")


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

    @classmethod
    def missing_kb_file(cls, kb_path: Path) -> Self:
        return cls(f"Benchmark integrity check failed for {kb_path}: missing approved_kb file")

    @classmethod
    def invalid_kb_document(cls, kb_path: Path, doc_index: int) -> Self:
        return cls(
            f"Benchmark integrity check failed for {kb_path}: invalid KB record at index "
            f"{doc_index}"
        )

    @classmethod
    def unfrozen_retrieval_manifest(cls, manifest_path: Path) -> Self:
        return cls(
            f"Benchmark integrity check failed for {manifest_path}: manifest is unfrozen "
            "(run `uv run supportiq-retrieval-eval --freeze-manifest`)"
        )

    @classmethod
    def unknown_kb_doc_id(cls, path: Path, doc_id: str) -> Self:
        return cls(
            f"Benchmark integrity check failed for {path}: unknown KB document ID {doc_id!r}"
        )

    @classmethod
    def overlap_with_intent_v2(cls, path: Path, case_id: str) -> Self:
        return cls(
            f"Benchmark integrity check failed for {path}: case {case_id} overlaps intent/v2 "
            "normalized text (DATA-25)"
        )

    @classmethod
    def duplicate_retrieval_case(cls, path: Path, case_id: str) -> Self:
        return cls(
            f"Benchmark integrity check failed for {path}: duplicate case id or text ({case_id})"
        )

    @classmethod
    def invalid_retrieval_counts(cls, path: Path, expected: int, observed: int) -> Self:
        return cls(
            f"Benchmark integrity check failed for {path}: expected {expected} cases, got "
            f"{observed}"
        )

    @classmethod
    def invalid_timestamp(cls, path: Path, raw_timestamp: str) -> Self:
        return cls(
            f"Benchmark integrity check failed for {path}: invalid ISO-8601 UTC timestamp "
            f"{raw_timestamp!r}"
        )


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


class RetrievalEvalError(BenchmarkError):
    """Raised when offline encoder inference or HTTP retrieval evaluation fails."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)

    @classmethod
    def encoder_failed(cls, detail: str) -> Self:
        return cls(f"Retrieval encoder inference failed: {detail}")

    @classmethod
    def encoder_dimension_mismatch(cls, expected_dim: int, observed_dim: int) -> Self:
        return cls(
            f"Retrieval encoder vector dimension mismatch: expected {expected_dim}, "
            f"got {observed_dim}"
        )

    @classmethod
    def encoder_zero_norm(cls) -> Self:
        return cls("Retrieval encoder produced a non-finite or zero-norm embedding vector")

    @classmethod
    def http_analysis_failed(cls, url: str, detail: str) -> Self:
        return cls(f"HTTP analysis request failed for {url}: {detail}")
