"""The name and address rules find nothing in the product names of the seed (ADR-0040, Checks).

The seed v2 takes its product names from the shared order file, so a rule that read one of them
as a name or an address would replace a product in every message that names it. Each product
name is checked as written, in title case, after a quantity, and in a sentence. Every value is a
product name of the catalog, which is Public, so a failure may print it.
"""

from pathlib import Path

import pytest

from app.composition_root.seed_commands import SEED_FILE, load_seed_document
from app.pseudonymization.domain import AddressRuleDetector, VietnameseNameDetector

SEED_PATH = Path(__file__).parents[3] / SEED_FILE
PRODUCT_NAMES = tuple(product.name for product in load_seed_document(SEED_PATH).commerce.products)
FORMS = {
    "as-written": "{name}",
    "title-case": "{title}",
    "after-a-quantity": "2 {name}",
    "in-a-sentence": "I ordered the {name} last week and it has not arrived yet.",
}


def texts_of(product_name: str) -> list[str]:
    return [form.format(name=product_name, title=product_name.title()) for form in FORMS.values()]


@pytest.mark.parametrize("product_name", PRODUCT_NAMES)
def test_name_rules_find_no_name_in_a_product_name_of_the_seed(product_name: str) -> None:
    detections = [
        text[detection.start : detection.end]
        for text in texts_of(product_name)
        for detection in VietnameseNameDetector().detect(text, ())
    ]

    assert detections == []


@pytest.mark.parametrize("product_name", PRODUCT_NAMES)
def test_address_rule_finds_no_address_in_a_product_name_of_the_seed(product_name: str) -> None:
    detections = [
        text[detection.start : detection.end]
        for text in texts_of(product_name)
        for detection in AddressRuleDetector().detect(text, ())
    ]

    assert detections == []
