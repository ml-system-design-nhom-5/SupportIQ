"""Adapter implementations for datasets, archives, sklearn baselines, and DistilBERT."""

__all__ = (
    "BgeEmbeddingIndexAdapter",
    "CalibratedIntentAdapter",
    "DistilBertAdapter",
    "HttpAnalysisEndpointAdapter",
    "NumpyInMemoryCorpus",
    "SemanticPriorOptions",
    "VectorEncoderPort",
    "find_baseline_model_dir",
    "freeze_retrieval_v1_manifest",
    "load_bge_embedding_index",
    "load_bitext_holdout_suite",
    "load_canonical_labels",
    "load_gate_reference",
    "load_intent_v2_suite",
    "load_kb_v21_documents",
    "load_legacy_baseline_model",
    "load_retrieval_reference",
    "load_retrieval_v1_suite",
    "load_transformer_model",
    "resolve_baselines_root",
    "resolve_bge_encoder_directory",
    "resolve_fit3_directory",
    "resolve_v1_directory",
    "silence_transformers_logs",
)

from supportiq_benchmark.adapters.archive_store import (
    resolve_baselines_root,
    resolve_bge_encoder_directory,
    resolve_fit3_directory,
    resolve_v1_directory,
)
from supportiq_benchmark.adapters.bge_encoder import (
    BgeEmbeddingIndexAdapter,
    HttpAnalysisEndpointAdapter,
    NumpyInMemoryCorpus,
    load_bge_embedding_index,
)
from supportiq_benchmark.adapters.dataset_loader import (
    load_bitext_holdout_suite,
    load_canonical_labels,
    load_gate_reference,
    load_intent_v2_suite,
)
from supportiq_benchmark.adapters.legacy_baseline import (
    find_baseline_model_dir,
    load_legacy_baseline_model,
)
from supportiq_benchmark.adapters.retrieval_loader import (
    freeze_retrieval_v1_manifest,
    load_kb_v21_documents,
    load_retrieval_reference,
    load_retrieval_v1_suite,
)
from supportiq_benchmark.adapters.semantic_prior import (
    CalibratedIntentAdapter,
    SemanticPriorOptions,
    VectorEncoderPort,
)
from supportiq_benchmark.adapters.transformer_adapter import (
    DistilBertAdapter,
    load_transformer_model,
    silence_transformers_logs,
)
