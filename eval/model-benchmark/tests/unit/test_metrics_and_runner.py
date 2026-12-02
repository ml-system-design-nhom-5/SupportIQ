"""Unit tests for domain benchmark metrics, table rendering, and runner orchestration."""

import json
from collections.abc import Mapping, Sequence

import pytest

from supportiq_benchmark.application import (
    BenchmarkRunConfig,
    evaluate_inventory,
    serialize_run_result,
)
from supportiq_benchmark.domain import (
    DEFAULT_MIN_TOP_PROBABILITY,
    DEFAULT_MIN_TOP_TWO_GAP,
    SENSITIVE_INTENTS,
    BenchmarkCase,
    BenchmarkSuite,
    DimensionStatus,
    EvaluatedModelOutcome,
    GateReferenceSummary,
    IntentName,
    ModelMetricsReport,
    ModelPrediction,
    ModelProvenanceKind,
    ModelSpec,
    NoiseCase,
    OosCase,
    RoutingOutcome,
    RoutingThresholds,
    ScoreKind,
    UnavailableModelOutcome,
    compute_accuracy,
    compute_calibration_metrics,
    compute_macro_f1,
    compute_near_duplicate_ratio,
    compute_percentile,
    compute_supported_boundary_accuracy,
    count_unsafe_drafts,
    evaluate_oos_routing,
    simulate_routing,
)
from supportiq_benchmark.domain.ports import (
    IntentClassifierPort,
    LoadedModelEntry,
    MissingModelEntry,
)

TRACK_ORDER = IntentName("track_order")
CANCEL_ORDER = IntentName("cancel_order")
HUMAN_AGENT = IntentName("human_agent")
CHECK_INVOICE = IntentName("check_invoice")

MINI_LABELS: tuple[IntentName, ...] = (
    TRACK_ORDER,
    CANCEL_ORDER,
    HUMAN_AGENT,
    CHECK_INVOICE,
)

ZERO_VALUE = 0.0
ZERO_INT = 0
ONE_INT = 1
TWO_INT = 2
THREE_INT = 3
RETRIEVAL_ROW_INDEX = 2
HALF_VALUE = 0.5
PERFECT_SCORE = 1.0
TWO_THIRDS_APPROX = 2.0 / 3.0
PERCENTILE_FIFTY = 50.0
PERCENTILE_NINETY_FIVE = 95.0
EXPECTED_P50_SEQ = 25.0
EXPECTED_P95_SEQ = 38.5
RELAXED_TOP_THRESHOLD = 0.40
WIDE_GAP_THRESHOLD = 0.20
SENSITIVE_FLOOR = 0.10
EXPECTED_ACCURACY = 0.75
EXPECTED_BOUNDARY_ACC = 0.75
EXPECTED_ECE = 0.2
EXPECTED_NLL_AT_POINT_EIGHT = 0.22314355
EXPECTED_BRIER_FOUR_CLASS = 0.055
REL_TOL = 1e-4
DUPLICATE_THRESHOLD = 0.70
CALIBRATION_BINS = 15
GATE_PASS_COUNT = 26
GATE_TOTAL_COUNT = 26
GUARDRAIL_PASS_COUNT = 12
GUARDRAIL_TOTAL_COUNT = 12
EXPECTED_OUTCOME_COUNT = 3
EXPECTED_DIMENSION_ROW_COUNT = 8


def _default_thresholds() -> RoutingThresholds:
    return RoutingThresholds(
        min_top_probability=DEFAULT_MIN_TOP_PROBABILITY,
        min_top_two_gap=DEFAULT_MIN_TOP_TWO_GAP,
        sensitive_intents=SENSITIVE_INTENTS,
        sensitive_intent_min_probability=SENSITIVE_FLOOR,
    )


class _FakeIntentClassifier(IntentClassifierPort):
    """Deterministic in-memory classifier test double."""

    def __init__(
        self,
        *,
        score_kind: ScoreKind,
        predictions_by_text: Mapping[str, ModelPrediction],
        fallback: ModelPrediction,
    ) -> None:
        self._score_kind = score_kind
        self._predictions_by_text = dict(predictions_by_text)
        self._fallback = fallback

    @property
    def score_kind(self) -> ScoreKind:
        return self._score_kind

    def classify_batch(
        self,
        messages: Sequence[str],
        labels: tuple[IntentName, ...],
    ) -> tuple[ModelPrediction, ...]:
        del labels
        return tuple(self._predictions_by_text.get(message, self._fallback) for message in messages)


def test_compute_accuracy_and_macro_f1_exact_values() -> None:
    truth = (TRACK_ORDER, TRACK_ORDER, HUMAN_AGENT, CHECK_INVOICE)
    predictions = (TRACK_ORDER, CHECK_INVOICE, HUMAN_AGENT, CHECK_INVOICE)

    accuracy = compute_accuracy(truth, predictions)
    macro_f1 = compute_macro_f1(truth, predictions, MINI_LABELS)
    present_macro = compute_macro_f1(
        truth,
        predictions,
        (TRACK_ORDER, HUMAN_AGENT, CHECK_INVOICE),
    )
    expected_present_macro = (TWO_THIRDS_APPROX + PERFECT_SCORE + TWO_THIRDS_APPROX) / THREE_INT

    assert accuracy == pytest.approx(EXPECTED_ACCURACY)
    assert macro_f1 >= ZERO_VALUE
    assert present_macro == pytest.approx(expected_present_macro)


def test_supported_boundary_accuracy_distinguishes_in_scope_vs_out_of_scope() -> None:
    truth = (TRACK_ORDER, CHECK_INVOICE, CANCEL_ORDER, CHECK_INVOICE)
    predictions = (HUMAN_AGENT, TRACK_ORDER, CANCEL_ORDER, CHECK_INVOICE)

    boundary_acc = compute_supported_boundary_accuracy(truth, predictions)
    assert boundary_acc == pytest.approx(EXPECTED_BOUNDARY_ACC)


def test_calibration_metrics_returns_none_for_margin_only_models() -> None:
    truth = (TRACK_ORDER,)
    margin_prediction = ModelPrediction(
        predicted_intent=TRACK_ORDER,
        probabilities=None,
        score_kind=ScoreKind.MARGIN_ONLY,
    )
    calibration = compute_calibration_metrics(
        truth,
        (margin_prediction,),
        MINI_LABELS,
        bins=CALIBRATION_BINS,
    )
    assert calibration is None


def test_calibration_metrics_computes_ece_nll_brier_for_probabilities() -> None:
    truth = (TRACK_ORDER, TRACK_ORDER)
    predictions = (
        ModelPrediction(
            predicted_intent=TRACK_ORDER,
            probabilities=(0.8, 0.1, 0.05, 0.05),
            score_kind=ScoreKind.PROBABILITIES,
        ),
        ModelPrediction(
            predicted_intent=TRACK_ORDER,
            probabilities=(0.8, 0.1, 0.05, 0.05),
            score_kind=ScoreKind.PROBABILITIES,
        ),
    )
    calibration = compute_calibration_metrics(
        truth,
        predictions,
        MINI_LABELS,
        bins=CALIBRATION_BINS,
    )
    assert calibration is not None
    ece, nll, brier = calibration
    assert ece == pytest.approx(EXPECTED_ECE)
    assert nll == pytest.approx(EXPECTED_NLL_AT_POINT_EIGHT, rel=REL_TOL)
    assert brier == pytest.approx(EXPECTED_BRIER_FOUR_CLASS)


@pytest.mark.parametrize(
    ("prediction", "expected_outcome"),
    [
        (
            ModelPrediction(
                predicted_intent=TRACK_ORDER,
                probabilities=(0.85, 0.05, 0.05, 0.05),
                score_kind=ScoreKind.PROBABILITIES,
            ),
            RoutingOutcome.DRAFT,
        ),
        (
            ModelPrediction(
                predicted_intent=CANCEL_ORDER,
                probabilities=(0.05, 0.85, 0.05, 0.05),
                score_kind=ScoreKind.PROBABILITIES,
            ),
            RoutingOutcome.DRAFT,
        ),
        (
            ModelPrediction(
                predicted_intent=TRACK_ORDER,
                probabilities=(0.55, 0.20, 0.15, 0.10),
                score_kind=ScoreKind.PROBABILITIES,
            ),
            RoutingOutcome.ABSTAIN,
        ),
        (
            ModelPrediction(
                predicted_intent=CHECK_INVOICE,
                probabilities=(0.05, 0.05, 0.05, 0.85),
                score_kind=ScoreKind.PROBABILITIES,
            ),
            RoutingOutcome.ABSTAIN,
        ),
        (
            ModelPrediction(
                predicted_intent=HUMAN_AGENT,
                probabilities=(0.05, 0.05, 0.85, 0.05),
                score_kind=ScoreKind.PROBABILITIES,
            ),
            RoutingOutcome.ESCALATE,
        ),
        (
            ModelPrediction(
                predicted_intent=HUMAN_AGENT,
                probabilities=(0.25, 0.15, 0.50, 0.10),
                score_kind=ScoreKind.PROBABILITIES,
            ),
            RoutingOutcome.ESCALATE,
        ),
        (
            ModelPrediction(
                predicted_intent=TRACK_ORDER,
                probabilities=None,
                score_kind=ScoreKind.MARGIN_ONLY,
            ),
            None,
        ),
    ],
)
def test_simulate_routing_decisions(
    prediction: ModelPrediction,
    expected_outcome: RoutingOutcome | None,
) -> None:
    outcome = simulate_routing(prediction, MINI_LABELS, _default_thresholds())
    assert outcome == expected_outcome


def test_simulate_routing_abstains_on_narrow_top_two_gap() -> None:
    thresholds = RoutingThresholds(
        min_top_probability=RELAXED_TOP_THRESHOLD,
        min_top_two_gap=WIDE_GAP_THRESHOLD,
        sensitive_intents=SENSITIVE_INTENTS,
        sensitive_intent_min_probability=SENSITIVE_FLOOR,
    )
    narrow_prediction = ModelPrediction(
        predicted_intent=TRACK_ORDER,
        probabilities=(0.45, 0.35, 0.10, 0.10),
        score_kind=ScoreKind.PROBABILITIES,
    )
    assert simulate_routing(narrow_prediction, MINI_LABELS, thresholds) == RoutingOutcome.ABSTAIN


def test_unsafe_drafts_and_oos_routing_counts_correctly() -> None:
    cases = (
        BenchmarkCase("c1", "where is order", TRACK_ORDER, "shipping"),
        BenchmarkCase("c2", "send invoice copy", CHECK_INVOICE, "unsupported"),
        BenchmarkCase("c3", "talk to human", HUMAN_AGENT, "escalation"),
    )
    predictions = (
        ModelPrediction(TRACK_ORDER, (0.90, 0.04, 0.03, 0.03), ScoreKind.PROBABILITIES),
        ModelPrediction(TRACK_ORDER, (0.85, 0.05, 0.05, 0.05), ScoreKind.PROBABILITIES),
        ModelPrediction(HUMAN_AGENT, (0.05, 0.05, 0.85, 0.05), ScoreKind.PROBABILITIES),
    )
    thresholds = _default_thresholds()
    unsafe_count = count_unsafe_drafts(cases, predictions, MINI_LABELS, thresholds)
    assert unsafe_count == ONE_INT

    oos_predictions = (
        ModelPrediction(TRACK_ORDER, (0.85, 0.05, 0.05, 0.05), ScoreKind.PROBABILITIES),
        ModelPrediction(TRACK_ORDER, (0.45, 0.25, 0.15, 0.15), ScoreKind.PROBABILITIES),
    )
    oos_summary = evaluate_oos_routing(oos_predictions, MINI_LABELS, thresholds)
    assert oos_summary == (HALF_VALUE, ONE_INT)


def test_percentile_and_near_duplicate_ratio() -> None:
    values = (10.0, 20.0, 30.0, 40.0)
    assert compute_percentile(values, PERCENTILE_FIFTY) == pytest.approx(EXPECTED_P50_SEQ)
    assert compute_percentile(values, PERCENTILE_NINETY_FIVE) == pytest.approx(EXPECTED_P95_SEQ)

    bench_texts = (
        "where is my package right now",
        "completely novel customer question alpha beta",
    )
    train_texts = (
        "where is my package right now please",
        "unrelated refund policy statement",
    )
    ratio = compute_near_duplicate_ratio(
        bench_texts,
        train_texts,
        jaccard_threshold=DUPLICATE_THRESHOLD,
    )
    assert ratio == pytest.approx(HALF_VALUE)
    assert compute_near_duplicate_ratio(bench_texts, ()) is None


def _sample_suite() -> BenchmarkSuite:
    cases = (
        BenchmarkCase("b1", "track order text", TRACK_ORDER, "delivery"),
        BenchmarkCase("b2", "cancel order text", CANCEL_ORDER, "orders"),
        BenchmarkCase("b3", "invoice copy text", CHECK_INVOICE, "unsupported"),
    )
    noise_cases = (
        NoiseCase("n1", "b1", "typo", "trck orderr txt", TRACK_ORDER),
        NoiseCase("n2", "b2", "colloquial", "pls cancel order now", CANCEL_ORDER),
    )
    oos_cases = (
        OosCase("o1", "out_of_domain", "what is the capital of france"),
        OosCase("o2", "pii", "my credit card failed at login"),
    )
    return BenchmarkSuite(
        name="mini-suite",
        cases=cases,
        noise_cases=noise_cases,
        oos_cases=oos_cases,
        labels=MINI_LABELS,
    )


def test_evaluate_inventory_renders_tables_and_handles_missing_and_margin_models() -> None:
    suite = _sample_suite()
    prob_classifier = _FakeIntentClassifier(
        score_kind=ScoreKind.PROBABILITIES,
        predictions_by_text={
            "track order text": ModelPrediction(
                TRACK_ORDER,
                (0.90, 0.03, 0.04, 0.03),
                ScoreKind.PROBABILITIES,
            ),
            "cancel order text": ModelPrediction(
                CANCEL_ORDER,
                (0.03, 0.90, 0.04, 0.03),
                ScoreKind.PROBABILITIES,
            ),
            "invoice copy text": ModelPrediction(
                CHECK_INVOICE,
                (0.03, 0.03, 0.04, 0.90),
                ScoreKind.PROBABILITIES,
            ),
            "trck orderr txt": ModelPrediction(
                TRACK_ORDER,
                (0.85, 0.05, 0.05, 0.05),
                ScoreKind.PROBABILITIES,
            ),
            "pls cancel order now": ModelPrediction(
                CANCEL_ORDER,
                (0.05, 0.85, 0.05, 0.05),
                ScoreKind.PROBABILITIES,
            ),
        },
        fallback=ModelPrediction(
            TRACK_ORDER,
            (0.40, 0.25, 0.20, 0.15),
            ScoreKind.PROBABILITIES,
        ),
    )
    margin_classifier = _FakeIntentClassifier(
        score_kind=ScoreKind.MARGIN_ONLY,
        predictions_by_text={
            "track order text": ModelPrediction(TRACK_ORDER, None, ScoreKind.MARGIN_ONLY),
            "cancel order text": ModelPrediction(CANCEL_ORDER, None, ScoreKind.MARGIN_ONLY),
            "invoice copy text": ModelPrediction(CHECK_INVOICE, None, ScoreKind.MARGIN_ONLY),
        },
        fallback=ModelPrediction(TRACK_ORDER, None, ScoreKind.MARGIN_ONLY),
    )

    inventory = (
        LoadedModelEntry(
            spec=ModelSpec(
                "fit3",
                "Fit3 DistilBERT",
                ModelProvenanceKind.DOMAIN_AND_OOD_REFINED,
            ),
            classifier=prob_classifier,
            training_texts=("unrelated sample text",),
        ),
        LoadedModelEntry(
            spec=ModelSpec("linear_svm", "LinearSVC", ModelProvenanceKind.INDEPENDENT_SPLIT),
            classifier=margin_classifier,
            training_texts=(),
        ),
        MissingModelEntry(
            spec=ModelSpec("v1.0.0", "DistilBERT v1.0", ModelProvenanceKind.INDEPENDENT_SPLIT),
            status="missing",
            reason="archive not found locally",
        ),
    )
    gate_ref = GateReferenceSummary(
        release_id="release-2026-12-01-01",
        escalation_passed=GATE_PASS_COUNT,
        escalation_total=GATE_TOTAL_COUNT,
        guardrails_passed=GUARDRAIL_PASS_COUNT,
        guardrails_total=GUARDRAIL_TOTAL_COUNT,
        llm_calls=ZERO_INT,
        outcome="pass",
    )
    run_config = BenchmarkRunConfig(
        cpu_threads=TWO_INT,
        thresholds=_default_thresholds(),
        gate_reference=gate_ref,
    )

    run_output = evaluate_inventory(suite, inventory, run_config)

    assert len(run_output.outcomes) == EXPECTED_OUTCOME_COUNT
    first_outcome = run_output.outcomes[0]
    second_outcome = run_output.outcomes[1]
    third_outcome = run_output.outcomes[2]
    assert isinstance(first_outcome, EvaluatedModelOutcome)
    assert isinstance(second_outcome, EvaluatedModelOutcome)
    assert isinstance(third_outcome, UnavailableModelOutcome)
    assert len(run_output.dimension_rows) == EXPECTED_DIMENSION_ROW_COUNT

    first_report: ModelMetricsReport = first_outcome.report
    second_report: ModelMetricsReport = second_outcome.report
    assert first_report.accuracy == pytest.approx(PERFECT_SCORE)
    assert first_report.ece_15 is not None
    assert first_report.latency_p95_ms >= first_report.latency_p50_ms >= ZERO_VALUE
    assert second_report.ece_15 is None
    assert second_report.oos_flagged_rate is None

    rendered = run_output.rendered_report
    assert "Table 1:" in rendered
    assert "Table 2:" in rendered
    assert "Table 3:" in rendered
    assert "N/A" in rendered
    assert "MISSING" in rendered
    assert "release-2026-12-01-01" in rendered
    assert "NOT_EVALUATED" in rendered
    assert run_output.dimension_rows[RETRIEVAL_ROW_INDEX].status is DimensionStatus.NOT_EVALUATED

    serialized = serialize_run_result(run_output)
    dumped = json.dumps(serialized)
    assert "Fit3 DistilBERT" in dumped
    assert "archive not found locally" in dumped
