"""The prompts of a release are its prompt files, read as they are (DATA-38)."""

from pathlib import Path

import pytest

from app.drafting.adapters.prompt_files import (
    DEFAULT_JUDGE_SYSTEM_INSTRUCTIONS,
    DraftingPrompts,
    read_drafting_prompts,
)
from tests.unit.release.fakes import EXAMPLE_VERSIONS
from tests.unit.release.release_folder import (
    AssetFileChanges,
    asset_refusal,
    verified_release,
)

SYSTEM_PATH = "prompts/drafting-system.txt"
AUTHORITY_PATH = "prompts/drafting-requires-authority.txt"


def test_the_prompts_are_read_with_the_version_of_their_asset(tmp_path: Path) -> None:
    prompts = read_drafting_prompts(verified_release(tmp_path).asset_files("prompts"))

    assert prompts == DraftingPrompts(
        version=EXAMPLE_VERSIONS.prompt_version,
        system_instructions="A fake system prompt for tests.\n",
        requires_authority_instructions="A fake prompt for authority.\n",
    )


# Each way to break the prompts asset, with the path that the refusal names.
PROMPT_BREAKS: dict[str, tuple[AssetFileChanges, str | None]] = {
    "a third file": ({"prompts": {"prompts/drafting-extra.txt": b"An extra prompt.\n"}}, None),
    "no authority prompt": (
        {"prompts": {AUTHORITY_PATH: None, "prompts/other.txt": b"Another prompt.\n"}},
        None,
    ),
    "a system prompt that is not UTF-8": (
        {"prompts": {SYSTEM_PATH: b"\xff\xfe"}},
        SYSTEM_PATH,
    ),
    "an authority prompt of spaces": ({"prompts": {AUTHORITY_PATH: b"  \n"}}, AUTHORITY_PATH),
}


@pytest.mark.parametrize("name", sorted(PROMPT_BREAKS))
def test_a_prompts_asset_that_breaks_its_format_is_refused(tmp_path: Path, name: str) -> None:
    changes, file_path = PROMPT_BREAKS[name]
    files = verified_release(tmp_path, changes).asset_files("prompts")

    error = asset_refusal(lambda: read_drafting_prompts(files))

    assert (error.asset, error.file_path) == ("prompts", file_path)


JUDGE_PATH = "prompts/judge-system.txt"


def test_a_judge_prompt_replaces_the_built_in_judge_instructions(tmp_path: Path) -> None:
    changes: AssetFileChanges = {"prompts": {JUDGE_PATH: b"A fake judge prompt.\n"}}
    files = verified_release(tmp_path, changes).asset_files("prompts")

    prompts = read_drafting_prompts(files, require_judge=True)

    assert prompts.judge_instructions == "A fake judge prompt.\n"


def test_a_release_without_a_judge_prompt_keeps_the_built_in_instructions(
    tmp_path: Path,
) -> None:
    files = verified_release(tmp_path).asset_files("prompts")

    assert read_drafting_prompts(files).judge_instructions == DEFAULT_JUDGE_SYSTEM_INSTRUCTIONS


def test_a_candidate_without_a_judge_prompt_is_refused(tmp_path: Path) -> None:
    files = verified_release(tmp_path).asset_files("prompts")

    error = asset_refusal(lambda: read_drafting_prompts(files, require_judge=True))

    assert (error.asset, error.file_path) == ("prompts", None)


def test_the_built_in_judge_instructions_are_those_of_the_latest_prompts() -> None:
    # A release without its own judge prompt is judged as `grounded-v5` judges (judge alignment
    # design), so the built-in text never drifts from the file.
    latest = Path(__file__).parents[3] / "prompts" / "grounded-v5" / "judge-system.txt"

    assert latest.read_text(encoding="utf-8") == DEFAULT_JUDGE_SYSTEM_INSTRUCTIONS
