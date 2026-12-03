"""The reason codes of the domain are exactly the codes of the contracts (CON-22, ADR-0004).

A code that the contract adds and the domain lacks makes every response that carries it a
contract error, so the suggestion part becomes `unavailable`; these tests fail first.
"""

from app import generated as backend_contract
from app.suggestions import AiReasonCode
from app.suggestions.adapters import generated as ai_service_contract


def test_the_domain_lists_every_reason_code_of_the_backend_contract() -> None:
    assert {code.value for code in AiReasonCode} == {
        code.value for code in backend_contract.AiReasonCode
    }


def test_the_domain_lists_every_reason_code_of_the_ai_service_contract() -> None:
    contract_codes = {code.value for code in ai_service_contract.AiReasonCode} | {
        code.value for code in ai_service_contract.AiServiceReasonCode
    }

    assert contract_codes == {code.value for code in AiReasonCode}
