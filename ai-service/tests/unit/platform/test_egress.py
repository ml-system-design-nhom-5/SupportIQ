"""The egress allow-list file is read strictly, and each client reaches only its hosts (SEC-40).

Every client here sends through `RecordingNetwork`, so a refused request is one that never
reached the network.
"""

import json
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest

from app.platform.adapters.egress import (
    ALLOW_LIST_FILE_NAME,
    EgressAllowList,
    EgressAllowListInvalidError,
    EgressRefusedError,
    TelemetryEndpointRefusedError,
    check_local_telemetry_endpoint,
    check_telemetry_endpoint,
    create_egress_client,
    create_local_telemetry_client,
    load_egress_allow_list,
)
from tests.unit.platform.fakes import RecordingNetwork

GEMINI_HOST = "generativelanguage.googleapis.com"
TELEMETRY_HOST = "otlp-gateway.example.test"
LLM_HOSTS = frozenset({GEMINI_HOST})
ALLOW_LIST = EgressAllowList(
    version="2", llm_hosts=LLM_HOSTS, telemetry_hosts=frozenset({TELEMETRY_HOST})
)
ALLOWED_URL = f"https://{GEMINI_HOST}/v1beta/models/gemini-test:generateContent"
LOCAL_ENDPOINT = "http://otel-lgtm:4318"


def write_allow_list(directory: Path, document: object) -> Path:
    path = directory / ALLOW_LIST_FILE_NAME
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def a_file(llm_hosts: object, telemetry_hosts: object) -> dict[str, object]:
    return {"version": "2", "llm_hosts": llm_hosts, "telemetry_hosts": telemetry_hosts}


def test_a_valid_file_gives_its_version_and_its_two_lists(tmp_path: Path) -> None:
    path = write_allow_list(tmp_path, a_file([GEMINI_HOST, "api.example.test"], [TELEMETRY_HOST]))

    allow_list = load_egress_allow_list(path)

    assert allow_list == EgressAllowList(
        "2", frozenset({GEMINI_HOST, "api.example.test"}), frozenset({TELEMETRY_HOST})
    )


def test_an_empty_telemetry_list_is_valid(tmp_path: Path) -> None:
    path = write_allow_list(tmp_path, a_file([GEMINI_HOST], []))

    assert load_egress_allow_list(path).telemetry_hosts == frozenset()


@pytest.mark.parametrize(
    "document",
    [
        {"version": "2", "llm_hosts": [GEMINI_HOST]},
        {"version": "2", "telemetry_hosts": []},
        {"version": "1", "hosts": [GEMINI_HOST]},
        {"version": "1", "llm_hosts": [GEMINI_HOST], "telemetry_hosts": []},
        {"version": 2, "llm_hosts": [GEMINI_HOST], "telemetry_hosts": []},
        a_file([], []),
        a_file(GEMINI_HOST, []),
        a_file([GEMINI_HOST], TELEMETRY_HOST),
        a_file([GEMINI_HOST, GEMINI_HOST], []),
        a_file([GEMINI_HOST], [TELEMETRY_HOST, "otlp-other.example.test"]),
        a_file([GEMINI_HOST], [GEMINI_HOST]),
        a_file([GEMINI_HOST, TELEMETRY_HOST], [TELEMETRY_HOST]),
        {**a_file([GEMINI_HOST], []), "ports": [443]},
        [GEMINI_HOST],
    ],
)
def test_a_file_that_breaks_the_format_is_refused(tmp_path: Path, document: object) -> None:
    path = write_allow_list(tmp_path, document)

    with pytest.raises(EgressAllowListInvalidError) as raised:
        load_egress_allow_list(path)

    assert raised.value.file_name == ALLOW_LIST_FILE_NAME


@pytest.mark.parametrize(
    "host",
    [
        f"https://{GEMINI_HOST}",
        f"{GEMINI_HOST}:443",
        f"{GEMINI_HOST}/v1beta",
        f"{GEMINI_HOST}.",
        "*.googleapis.com",
        "GenerativeLanguage.googleapis.com",
        f" {GEMINI_HOST}",
        "203.0.113.10",
        "localhost",
        "otel-lgtm",
        "-gemini.example.test",
        f"{'a' * 64}.example.test",
        f"{'a.' * 126}test",
        "",
    ],
)
@pytest.mark.parametrize("list_name", ["llm_hosts", "telemetry_hosts"])
def test_a_host_that_is_not_a_lowercase_dns_name_is_refused_in_either_list(
    tmp_path: Path, host: str, list_name: str
) -> None:
    lists = {"llm_hosts": [GEMINI_HOST], "telemetry_hosts": [], list_name: [host]}
    path = write_allow_list(tmp_path, {"version": "2", **lists})

    with pytest.raises(EgressAllowListInvalidError):
        load_egress_allow_list(path)


@pytest.mark.parametrize("content", [b"{", b"\xff\xfe{}", b""])
def test_a_file_that_is_not_json_in_utf_8_is_refused(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / ALLOW_LIST_FILE_NAME
    path.write_bytes(content)

    with pytest.raises(EgressAllowListInvalidError):
        load_egress_allow_list(path)


def test_a_missing_file_is_refused_and_the_error_names_only_the_file(tmp_path: Path) -> None:
    with pytest.raises(EgressAllowListInvalidError) as raised:
        load_egress_allow_list(tmp_path / ALLOW_LIST_FILE_NAME)

    assert (
        raised.value.detail
        == f"The egress allow-list {ALLOW_LIST_FILE_NAME} is missing or invalid."
    )


@pytest.mark.parametrize(
    "url",
    [
        ALLOWED_URL,
        f"https://{GEMINI_HOST}:443/v1beta/models",
        "https://GenerativeLanguage.GoogleAPIs.com/v1beta/models",
    ],
)
def test_https_on_the_default_port_to_a_host_of_the_list_reaches_the_network(url: str) -> None:
    network = RecordingNetwork()

    with create_egress_client(LLM_HOSTS, network) as client:
        response = client.post(url, json={})

    assert response.status_code == HTTPStatus.OK
    assert [request.url.host for request in network.requests] == [GEMINI_HOST]


@pytest.mark.parametrize(
    "url",
    [
        f"http://{GEMINI_HOST}/v1beta/models",
        f"https://{GEMINI_HOST}:8443/v1beta/models",
        f"https://evil.{GEMINI_HOST}/v1beta/models",
        f"https://{GEMINI_HOST}.evil.example.test/v1beta/models",
        f"https://{TELEMETRY_HOST}/otlp/v1/traces",
        "https://example.test/collect",
        "https://203.0.113.10/collect",
        "https://localhost/collect",
        "http://otel-lgtm:4318/v1/traces",
    ],
)
def test_every_request_outside_the_list_is_refused_before_it_reaches_the_network(
    url: str,
) -> None:
    network = RecordingNetwork()

    with create_egress_client(LLM_HOSTS, network) as client, pytest.raises(EgressRefusedError):
        client.get(url)

    assert network.requests == []


def test_a_client_of_the_telemetry_list_never_reaches_the_llm_provider() -> None:
    network = RecordingNetwork()

    with (
        create_egress_client(ALLOW_LIST.telemetry_hosts, network) as client,
        pytest.raises(EgressRefusedError),
    ):
        client.post(ALLOWED_URL, json={})

    assert network.requests == []


def test_a_refusal_is_a_request_error_that_repeats_no_part_of_the_request() -> None:
    network = RecordingNetwork()

    with (
        create_egress_client(LLM_HOSTS, network) as client,
        pytest.raises(httpx.RequestError) as raised,
    ):
        client.get("https://example.test/collect?q=secret")

    assert isinstance(raised.value, EgressRefusedError)
    assert str(raised.value) == "The request is outside the egress allow-list."


def test_a_redirect_is_never_followed() -> None:
    network = RecordingNetwork(HTTPStatus.TEMPORARY_REDIRECT, {"Location": ALLOWED_URL})

    with create_egress_client(LLM_HOSTS, network) as client:
        response = client.post(ALLOWED_URL, json={})

    assert response.status_code == HTTPStatus.TEMPORARY_REDIRECT
    assert len(network.requests) == 1


def test_proxy_variables_of_the_environment_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(variable, "http://proxy.example.test:3128")
    network = RecordingNetwork()

    with create_egress_client(LLM_HOSTS, network) as client:
        client.post(ALLOWED_URL, json={})

    assert client.trust_env is False
    assert client.follow_redirects is False
    assert len(network.requests) == 1


def test_closing_the_client_closes_the_network() -> None:
    network = RecordingNetwork()

    create_egress_client(LLM_HOSTS, network).close()

    assert network.closed


@pytest.mark.parametrize(
    "endpoint",
    [
        f"https://{TELEMETRY_HOST}/otlp",
        f"https://{TELEMETRY_HOST}",
        f"https://{TELEMETRY_HOST}:443/otlp",
        "https://OTLP-Gateway.Example.Test/otlp",
    ],
)
def test_an_https_endpoint_on_the_telemetry_list_passes_the_check(endpoint: str) -> None:
    check_telemetry_endpoint(endpoint, ALLOW_LIST)


@pytest.mark.parametrize(
    "endpoint",
    [
        f"http://{TELEMETRY_HOST}/otlp",
        f"https://{TELEMETRY_HOST}:8443/otlp",
        f"https://{GEMINI_HOST}/otlp",
        "https://otlp.elsewhere.example.test/otlp",
        "https://203.0.113.10/otlp",
        "http://otel-lgtm:4318",
        f"https://user:token@{TELEMETRY_HOST}/otlp",
        f"https://{TELEMETRY_HOST}/otlp?tenant=1",
        f"https://{TELEMETRY_HOST}/otlp#part",
        f"{TELEMETRY_HOST}/otlp",
        "https://[::1/otlp",
        "",
    ],
)
def test_any_other_endpoint_of_otlp_is_refused(endpoint: str) -> None:
    with pytest.raises(TelemetryEndpointRefusedError) as raised:
        check_telemetry_endpoint(endpoint, ALLOW_LIST)

    assert str(raised.value) == "The OTLP endpoint is not an allowed telemetry destination."


def test_with_an_empty_telemetry_list_every_endpoint_of_otlp_is_refused() -> None:
    allow_list = EgressAllowList("2", LLM_HOSTS, frozenset())

    with pytest.raises(TelemetryEndpointRefusedError):
        check_telemetry_endpoint(f"https://{TELEMETRY_HOST}/otlp", allow_list)


@pytest.mark.parametrize(
    "endpoint",
    [
        LOCAL_ENDPOINT,
        "http://otel-lgtm",
        "http://127.0.0.1:4318",
        "http://127.0.0.2:4318/",
        "http://[::1]:4318",
    ],
)
def test_plain_http_to_otel_lgtm_or_a_loopback_address_is_a_local_endpoint(
    endpoint: str,
) -> None:
    check_local_telemetry_endpoint(endpoint)


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://otel-lgtm:4318",
        "https://127.0.0.1:4318",
        "http://localhost:4318",
        "http://otel-lgtm.example.test:4318",
        "http://collector.example.test:4318",
        "http://203.0.113.10:4318",
        "http://0.0.0.0:4318",
        f"http://{TELEMETRY_HOST}:4318",
        "http://user:token@otel-lgtm:4318",
        "http://otel-lgtm:4318?tenant=1",
        "otel-lgtm:4318",
        "",
    ],
)
def test_any_other_endpoint_of_otlp_local_is_refused(endpoint: str) -> None:
    with pytest.raises(TelemetryEndpointRefusedError):
        check_local_telemetry_endpoint(endpoint)

    with pytest.raises(TelemetryEndpointRefusedError):
        create_local_telemetry_client(endpoint, RecordingNetwork())


def test_the_local_client_reaches_its_endpoint_over_plain_http() -> None:
    network = RecordingNetwork()

    with create_local_telemetry_client(LOCAL_ENDPOINT, network) as client:
        response = client.post(f"{LOCAL_ENDPOINT}/v1/traces", content=b"")

    assert response.status_code == HTTPStatus.OK
    assert [str(request.url) for request in network.requests] == [f"{LOCAL_ENDPOINT}/v1/traces"]


@pytest.mark.parametrize(
    "url",
    [
        "https://otel-lgtm:4318/v1/traces",
        "http://otel-lgtm:4317/v1/traces",
        "http://otel-lgtm/v1/traces",
        "http://127.0.0.1:4318/v1/traces",
        f"https://{TELEMETRY_HOST}/otlp/v1/traces",
        ALLOWED_URL,
    ],
)
def test_the_local_client_refuses_every_other_destination_before_it_connects(url: str) -> None:
    network = RecordingNetwork()

    with (
        create_local_telemetry_client(LOCAL_ENDPOINT, network) as client,
        pytest.raises(EgressRefusedError),
    ):
        client.post(url, content=b"")

    assert network.requests == []


def test_the_local_client_ignores_proxies_and_never_follows_a_redirect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.test:3128")
    network = RecordingNetwork(
        HTTPStatus.TEMPORARY_REDIRECT, {"Location": f"https://{TELEMETRY_HOST}/otlp"}
    )

    with create_local_telemetry_client(LOCAL_ENDPOINT, network) as client:
        response = client.post(f"{LOCAL_ENDPOINT}/v1/logs", content=b"")

    assert response.status_code == HTTPStatus.TEMPORARY_REDIRECT
    assert (client.trust_env, client.follow_redirects) == (False, False)
    assert len(network.requests) == 1
