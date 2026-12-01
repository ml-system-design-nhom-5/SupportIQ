"""The routing configurations of `ai-service/routing/` are valid assets (ADR-0025, ADR-0036).

The release command copies `ai-service/routing/<routing_version>/routing.json` into the routing
asset of a release. Each untuned version holds the values of `main`, which were not tuned, and
all 53 sensitive terms of `main` (ADR-0025), for the model version it names (ADR-0036).
"""

from collections import Counter
from pathlib import Path

import pytest

from app.release.manifest import verify_release
from app.suggestions.adapters.routing_file import read_routing_configuration
from app.suggestions.domain import (
    AuthorityCategory,
    IntentName,
    RoutingConfiguration,
)
from tests.unit.release.release_folder import JsonDocument, with_changes, write_release

ROUTING_SOURCES = Path(__file__).parents[3] / "routing"
ROUTING_MODELS = {
    "main-untuned-v1": "v1.0.0",
    "main-untuned-v2": "fit3-v19",
}
ROUTING_VERSIONS = sorted(ROUTING_MODELS)
FRAUD = AuthorityCategory.SUSPECTED_FRAUD
LEGAL = AuthorityCategory.LEGAL_CLAIM
DISPUTE = AuthorityCategory.TRANSACTION_DISPUTE
EXCEPTION = AuthorityCategory.POLICY_EXCEPTION
# The 53 terms of `SENSITIVE_AUTHORITY_PATTERN` in `apps/core_backend/safety.py` of `main` at
# `19ece5d`, as whole-word terms, sorted (ADR-0025, Sensitive terms).
MAIN_TERMS = (
    ("approve an exception", EXCEPTION),
    ("approve exception", EXCEPTION),
    ("ask for an exception", EXCEPTION),
    ("ask for exception", EXCEPTION),
    ("attorney", LEGAL),
    ("charge not authorized", FRAUD),
    ("chargeback", DISPUTE),
    ("court", LEGAL),
    ("debit not authorized", FRAUD),
    ("defraud", FRAUD),
    ("defrauded", FRAUD),
    ("demand an exception", EXCEPTION),
    ("demand exception", EXCEPTION),
    ("dispute", DISPUTE),
    ("disputed", DISPUTE),
    ("disputes", DISPUTE),
    ("exception clause", EXCEPTION),
    ("exception request", EXCEPTION),
    ("exception to", EXCEPTION),
    ("fraud", FRAUD),
    ("fraudulent", FRAUD),
    ("grant an exception", EXCEPTION),
    ("grant exception", EXCEPTION),
    ("lawsuit", LEGAL),
    ("lawyer", LEGAL),
    ("legal action", LEGAL),
    ("legal claim", LEGAL),
    ("legal dispute", LEGAL),
    ("make an exception", EXCEPTION),
    ("make exception", EXCEPTION),
    ("manager exception", EXCEPTION),
    ("need an exception", EXCEPTION),
    ("need exception", EXCEPTION),
    ("not authorized by me", FRAUD),
    ("not authorized to charge", FRAUD),
    ("order exception", EXCEPTION),
    ("order not authorized", FRAUD),
    ("payment not authorized", FRAUD),
    ("policy exception", EXCEPTION),
    ("purchase not authorized", FRAUD),
    ("refund exception", EXCEPTION),
    ("refund not authorized", FRAUD),
    ("request an exception", EXCEPTION),
    ("request exception", EXCEPTION),
    ("return exception", EXCEPTION),
    ("seek an exception", EXCEPTION),
    ("seek exception", EXCEPTION),
    ("supervisor exception", EXCEPTION),
    ("transaction not authorized", FRAUD),
    ("unauthorized", FRAUD),
    ("want an exception", EXCEPTION),
    ("want exception", EXCEPTION),
    ("warranty exception", EXCEPTION),
)


@pytest.fixture
def routing(tmp_path: Path, routing_version: str) -> tuple[str, RoutingConfiguration]:
    model_version = ROUTING_MODELS[routing_version]

    def name_the_routing_version(document: JsonDocument) -> None:
        document["assets"]["routing"]["version"] = routing_version
        document["assets"]["model"]["version"] = model_version
        document["assets"]["routing"]["model_version"] = model_version

    source = ROUTING_SOURCES / routing_version / "routing.json"
    assets = with_changes({"routing": {"routing/routing.json": source.read_bytes()}})
    manifest = write_release(tmp_path, change=name_the_routing_version, assets=assets)
    files = verify_release(manifest).asset_files("routing")
    return routing_version, read_routing_configuration(files, model_version)


def test_the_routing_sources_are_exactly_the_versions_that_these_tests_check() -> None:
    assert sorted(path.name for path in ROUTING_SOURCES.iterdir()) == ROUTING_VERSIONS


@pytest.mark.parametrize("routing_version", ROUTING_VERSIONS)
def test_the_routing_source_is_the_only_file_of_its_version(routing_version: str) -> None:
    assert [path.name for path in (ROUTING_SOURCES / routing_version).iterdir()] == ["routing.json"]


@pytest.mark.parametrize("routing_version", ROUTING_VERSIONS)
def test_each_routing_configuration_holds_the_values_of_main_for_its_model(
    routing: tuple[str, RoutingConfiguration],
) -> None:
    routing_version, configuration = routing
    assert (configuration.version, configuration.model_version) == (
        routing_version,
        ROUTING_MODELS[routing_version],
    )
    assert (
        configuration.min_top_probability,
        configuration.min_top_two_gap,
        configuration.rerank_weight,
        configuration.high_band_min_probability,
        configuration.sensitive_intent_min_probability,
    ) == (0.7, 0.1, 0.15, 0.9, 0.1)
    assert configuration.sensitive_intents == {
        IntentName("cancel_order"),
        IntentName("request_refund"),
        IntentName("return_product"),
        IntentName("payment_issue"),
    }


@pytest.mark.parametrize("routing_version", ROUTING_VERSIONS)
def test_each_routing_configuration_keeps_the_53_terms_of_main_with_their_categories(
    routing: tuple[str, RoutingConfiguration],
) -> None:
    _routing_version, configuration = routing
    # Each term exactly, so a typo or a term in another category fails (ADR-0025).
    assert sorted((term.term, term.category) for term in configuration.sensitive_terms) == list(
        MAIN_TERMS
    )
    assert Counter(category for _term, category in MAIN_TERMS) == {
        EXCEPTION: 28,
        FRAUD: 14,
        LEGAL: 7,
        DISPUTE: 4,
    }
