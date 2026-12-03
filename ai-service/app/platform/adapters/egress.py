"""The egress allow-list and the only factory of HTTP clients that leave the system (SEC-40).

ai-service calls outside the system only the hosts of the egress allow-list (ADR-0010, Egress
control, as ADR-0039 changes it). The list is the file `egress-allow-list.v2.json` next to this
module. It holds two lists that share no host: `llm_hosts`, the LLM provider hosts, and
`telemetry_hosts`, at most one OTLP host (ADR-0039, Destination and egress, statements 1 and 2).
It ships inside the package and is not a setting, so only a reviewed change in the repository
can change it (ADR-0010, Egress control, statement 2; ARCH-37).

The hosting has no outbound filter, so egress is enforced here, in code (ADR-0018, Egress).
Every client of `create_egress_client` is bound to one list and refuses, before it connects, a
request that is not HTTPS on the default port to a host of that list, so the LLM client never
reaches the telemetry host and the telemetry client never reaches the LLM provider. The client
of `create_local_telemetry_client` reaches only the local Grafana stack of the local run, over
plain HTTP (ADR-0039, Destination and egress, statement 4). No other module of ai-service
creates an HTTP client (ARCH-19), and a guardrail test checks that.
"""

import ipaddress
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Annotated, ClassVar, Literal, Self

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.platform import AiServiceError, ErrorCode

ALLOW_LIST_FILE_NAME = "egress-allow-list.v2.json"
# The host of the local Grafana stack in the Compose network of the local run (ADR-0007). With
# a loopback address, it is the only destination of `TELEMETRY_EXPORTER=otlp_local`.
LOCAL_TELEMETRY_HOST = "otel-lgtm"
_ALLOW_LIST_PACKAGE = "app.platform.adapters"
_ALLOWED_SCHEME = "https"
_LOCAL_SCHEME = "http"
# ADR-0039, Destination and egress, statement 2: the OTLP host of the Grafana Cloud stack only.
_MAX_TELEMETRY_HOSTS = 1
# A lowercase DNS name of two labels or more whose last label is alphabetic, so no scheme,
# port, path, wildcard, or IP address fits (RFC 1035, section 2.3.4, for the lengths).
_HOST_NAME_PATTERN = r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
_HOST_NAME_MAX_LENGTH = 253

HostName = Annotated[
    str, StringConstraints(max_length=_HOST_NAME_MAX_LENGTH, pattern=_HOST_NAME_PATTERN)
]


class EgressAllowListInvalidError(AiServiceError):
    """The egress allow-list file is missing or breaks its format, so ai-service stops."""

    code: ClassVar[ErrorCode] = ErrorCode.INTERNAL_ERROR

    def __init__(self, file_name: str) -> None:
        """Keep the name of the file, never its content.

        Args:
            file_name: The name of the allow-list file.
        """
        super().__init__(f"The egress allow-list {file_name} is missing or invalid.")
        self.file_name = file_name


class TelemetryEndpointRefusedError(AiServiceError):
    """The OTLP endpoint is not a destination that its client may reach, so ai-service stops."""

    code: ClassVar[ErrorCode] = ErrorCode.INTERNAL_ERROR

    def __init__(self) -> None:
        """Build the error with a fixed message, which repeats no part of the endpoint."""
        super().__init__("The OTLP endpoint is not an allowed telemetry destination.")


class EgressRefusedError(httpx.RequestError):
    """A request outside the egress allow-list, refused before any connection.

    It is an `httpx.RequestError`, so the LLM client handles it like every other failed
    call: no draft, and the outcome `llm_unavailable` (ADR-0010, Failure handling). A telemetry
    exporter drops its batch.
    """

    def __init__(self, request: httpx.Request) -> None:
        """Build the error with a fixed message, which repeats no part of the request.

        Args:
            request: The refused request.
        """
        super().__init__("The request is outside the egress allow-list.", request=request)


@dataclass(frozen=True, slots=True)
class EgressAllowList:
    """The hosts outside the system that ai-service may call, in two lists that share no host.

    Attributes:
        version: The version of the allow-list file.
        llm_hosts: The LLM provider hosts, in lowercase. Only the LLM client reaches them.
        telemetry_hosts: At most one OTLP host, in lowercase. Only the telemetry client of
            `TELEMETRY_EXPORTER=otlp` reaches it.
    """

    version: str
    llm_hosts: frozenset[str]
    telemetry_hosts: frozenset[str]


class _AllowListFile(BaseModel):
    """The format of the allow-list file: read strictly, every other field refused."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: Literal["2"]
    llm_hosts: Annotated[list[HostName], Field(min_length=1)]
    telemetry_hosts: Annotated[list[HostName], Field(max_length=_MAX_TELEMETRY_HOSTS)]

    @model_validator(mode="after")
    def _each_host_is_listed_once_in_one_list(self) -> Self:
        hosts = [*self.llm_hosts, *self.telemetry_hosts]
        if len(set(hosts)) != len(hosts):
            message = "every host is listed once, in one list"
            raise ValueError(message)
        return self


def load_egress_allow_list(source: Traversable) -> EgressAllowList:
    """Read an egress allow-list file and check its format.

    Args:
        source: The file: the packaged one in production, a temporary one in tests.

    Returns:
        The allow-list.

    Raises:
        EgressAllowListInvalidError: The file is missing or unreadable, is not JSON in UTF-8,
            or breaks the format of `_AllowListFile`.
    """
    try:
        document = _AllowListFile.model_validate_json(source.read_bytes())
    except (OSError, ValidationError) as error:
        raise EgressAllowListInvalidError(source.name) from error
    return EgressAllowList(
        version=document.version,
        llm_hosts=frozenset(document.llm_hosts),
        telemetry_hosts=frozenset(document.telemetry_hosts),
    )


def packaged_egress_allow_list() -> EgressAllowList:
    """Read the allow-list file that ships with ai-service, and check its format.

    Returns:
        The allow-list.

    Raises:
        EgressAllowListInvalidError: The packaged file is missing or invalid.
    """
    return load_egress_allow_list(
        resources.files(_ALLOW_LIST_PACKAGE).joinpath(ALLOW_LIST_FILE_NAME)
    )


def check_telemetry_endpoint(endpoint: str, allow_list: EgressAllowList) -> None:
    """Check the endpoint of `TELEMETRY_EXPORTER=otlp` before anything is created.

    Its client comes from `create_egress_client` with the telemetry list, so an endpoint that
    this check refuses would have every export refused; ai-service stops instead (ADR-0039,
    Destination and egress, statement 5).

    Args:
        endpoint: The OTLP base URL of the setting `OTLP_ENDPOINT`.
        allow_list: The checked allow-list.

    Raises:
        TelemetryEndpointRefusedError: The endpoint is not HTTPS on the default port to the
            host of `telemetry_hosts`, or it holds a user, a query, or a fragment.
    """
    if not _is_https_to(_endpoint_url(endpoint), allow_list.telemetry_hosts):
        raise TelemetryEndpointRefusedError


def check_local_telemetry_endpoint(endpoint: str) -> None:
    """Check the endpoint of `TELEMETRY_EXPORTER=otlp_local` before anything is created.

    Args:
        endpoint: The OTLP base URL of the setting `OTLP_ENDPOINT`.

    Raises:
        TelemetryEndpointRefusedError: The endpoint is not plain HTTP to `otel-lgtm` or a
            loopback address, or it holds a user, a query, or a fragment (ADR-0039,
            Destination and egress, statements 4 and 5).
    """
    _local_endpoint_url(endpoint)


class AllowListedTransport(httpx.BaseTransport):
    """Send a request only when it is HTTPS on the default port to a host of one list."""

    def __init__(self, hosts: frozenset[str], network: httpx.BaseTransport) -> None:
        """Wrap the transport that opens the connections.

        Args:
            hosts: The one list of the allow-list that requests may reach.
            network: The transport that sends the allowed requests.
        """
        self._hosts = hosts
        self._network = network

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Send an allowed request, and refuse every other one before it connects.

        Args:
            request: The request.

        Returns:
            The response of the network transport.

        Raises:
            EgressRefusedError: The request is not HTTPS, names a port, or goes to a host
                outside the list.
        """
        if not _is_https_to(request.url, self._hosts):
            raise EgressRefusedError(request)
        return self._network.handle_request(request)

    def close(self) -> None:
        """Close the network transport."""
        self._network.close()


class LocalTelemetryTransport(httpx.BaseTransport):
    """Send a request only to the scheme, host, and port of the checked local endpoint."""

    def __init__(self, endpoint: httpx.URL, network: httpx.BaseTransport) -> None:
        """Wrap the transport that opens the connections.

        Args:
            endpoint: The local endpoint, checked by `_local_endpoint_url`.
            network: The transport that sends the allowed requests.
        """
        self._origin = (endpoint.scheme, endpoint.host, endpoint.port)
        self._network = network

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Send a request to the local endpoint, and refuse every other one before it connects.

        Args:
            request: The request.

        Returns:
            The response of the network transport.

        Raises:
            EgressRefusedError: The request goes to another scheme, host, or port.
        """
        url = request.url
        if (url.scheme, url.host, url.port) != self._origin:
            raise EgressRefusedError(request)
        return self._network.handle_request(request)

    def close(self) -> None:
        """Close the network transport."""
        self._network.close()


def create_egress_client(
    hosts: frozenset[str], network: httpx.BaseTransport | None = None
) -> httpx.Client:
    """Create an HTTP client that reaches only the hosts of one list of the allow-list.

    The client reads nothing from the environment (`trust_env=False`): with it, httpx would
    add a proxy transport from `HTTPS_PROXY` that bypasses `AllowListedTransport`. It never
    follows a redirect (`follow_redirects=False`). Only the composition root calls this
    function, once per list at startup, and closes the client at shutdown (ARCH-21, ARCH-24).

    Args:
        hosts: One list of the checked allow-list: `llm_hosts` for the LLM client, and
            `telemetry_hosts` for the telemetry client of `TELEMETRY_EXPORTER=otlp`.
        network: The transport that opens the connections. The composition root leaves the
            default, a new `httpx.HTTPTransport`; tests pass a fake.

    Returns:
        The client.
    """
    return _client(AllowListedTransport(hosts, _network(network)))


def create_local_telemetry_client(
    endpoint: str, network: httpx.BaseTransport | None = None
) -> httpx.Client:
    """Create the telemetry client of `TELEMETRY_EXPORTER=otlp_local`, for the local run only.

    It reaches only the scheme, host, and port of the endpoint, which is plain HTTP to
    `otel-lgtm` or a loopback address, so the traffic stays on the machine (ADR-0039,
    Destination and egress, statement 4). Like every client of this module, it reads no proxy
    from the environment and follows no redirect.

    Args:
        endpoint: The OTLP base URL of the setting `OTLP_ENDPOINT`.
        network: The transport that opens the connections; tests pass a fake.

    Returns:
        The client.

    Raises:
        TelemetryEndpointRefusedError: The endpoint is not a local telemetry destination.
    """
    return _client(LocalTelemetryTransport(_local_endpoint_url(endpoint), _network(network)))


def _client(transport: httpx.BaseTransport) -> httpx.Client:
    return httpx.Client(transport=transport, trust_env=False, follow_redirects=False)


def _network(network: httpx.BaseTransport | None) -> httpx.BaseTransport:
    return httpx.HTTPTransport() if network is None else network


def _is_https_to(url: httpx.URL, hosts: frozenset[str]) -> bool:
    # httpx writes the host in lowercase and drops the default port of the scheme, so an
    # explicit `:443` passes and every other port is refused.
    return url.scheme == _ALLOWED_SCHEME and url.port is None and url.host in hosts


def _endpoint_url(endpoint: str) -> httpx.URL:
    # A user in the URL would send credentials outside the secret setting, and the exporters add
    # the path of each signal to a base URL without a query or a fragment.
    try:
        url = httpx.URL(endpoint)
    except httpx.InvalidURL as error:
        raise TelemetryEndpointRefusedError from error
    if not url.is_absolute_url or url.userinfo or url.query or url.fragment:
        raise TelemetryEndpointRefusedError
    return url


def _local_endpoint_url(endpoint: str) -> httpx.URL:
    url = _endpoint_url(endpoint)
    if url.scheme != _LOCAL_SCHEME or not _is_local_telemetry_host(url.host):
        raise TelemetryEndpointRefusedError
    return url


def _is_local_telemetry_host(host: str) -> bool:
    # A loopback address only as a literal: a name such as `localhost` could resolve elsewhere.
    if host == LOCAL_TELEMETRY_HOST:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
