"""Deterministic domain-safe English text normalization (ADR-0043).

Normalizes Unicode formatting, smart quotes, elongated character repeats, and conservative
single-edit typos against a corpus-frequency vocabulary while preserving placeholder tokens such
as `[ORDER_ID]`, capitalized names/acronyms, inflections, and compound words verbatim.
Pure standard library (ARCH-12).
"""

import itertools
import re
import unicodedata
from collections.abc import Mapping

_PLACEHOLDER_RE = re.compile(r"(\[[A-Z0-9_]+\])")
_ALPHA_WORD_RE = re.compile(r"[A-Za-z]+")
_REPEAT_3PLUS_RE = re.compile(r"([a-z])\1{2,}")
_ALPHABET = "abcdefghijklmnopqrstuvwxyz"
_MIN_WORD_RANK_LENGTH = 3
_MIN_SHORT_EDIT_LENGTH = 4
_MIN_FULL_EDIT_LENGTH = 5
_MAX_EDIT_CANDIDATE_RANK = 15_000
_MAX_MIXED_REPEAT_RUNS = 4

_SMART_PUNCTUATION_TABLE = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u00a0": " ",
    }
)


def word_ranks_from_vocab(
    vocab: Mapping[str, int],
    *,
    min_token_id: int = 1996,
    min_length: int = _MIN_WORD_RANK_LENGTH,
) -> dict[str, int]:
    """Build a lowercase English word rank lookup from a WordPiece vocabulary mapping."""
    return {
        token: token_id
        for token, token_id in vocab.items()
        if token_id >= min_token_id
        and len(token) >= min_length
        and token.isascii()
        and token.isalpha()
    }


def normalize_english_text(text: str, word_ranks: Mapping[str, int] | None = None) -> str:
    """Normalize smart punctuation, elongated repeats, and safe typos outside placeholders.

    Args:
        text: Pseudonymized customer message.
        word_ranks: Optional lowercase word -> corpus frequency rank lookup (lower = more common).

    Returns:
        Normalized message with `[PLACEHOLDER]` spans preserved verbatim.
    """
    unified = unicodedata.normalize("NFKC", text).translate(_SMART_PUNCTUATION_TABLE)
    segments = _PLACEHOLDER_RE.split(unified)
    return "".join(
        segment if _PLACEHOLDER_RE.fullmatch(segment) else _normalize_segment(segment, word_ranks)
        for segment in segments
    )


def _normalize_segment(segment: str, word_ranks: Mapping[str, int] | None) -> str:
    return _ALPHA_WORD_RE.sub(
        lambda match: _normalize_word(match.group(0), word_ranks),
        segment,
    )


def _normalize_word(token: str, word_ranks: Mapping[str, int] | None) -> str:
    if len(token) > 1 and token.isupper():
        return token
    lower = token.lower()
    if word_ranks is None:
        return _REPEAT_3PLUS_RE.sub(r"\1\1", token)
    if _is_known_or_compound(lower, word_ranks):
        return token
    collapsed = _collapse_repeats(lower, word_ranks)
    if collapsed != lower:
        return collapsed
    # Skip 1-edit rewriting on capitalized words (brands, proper nouns) and words < 4 chars.
    if not token.islower() or len(lower) < _MIN_SHORT_EDIT_LENGTH:
        return token
    edited = _best_one_edit(lower, word_ranks)
    return edited if edited is not None else token


def _is_known_or_compound(word: str, word_ranks: Mapping[str, int]) -> bool:
    if word in word_ranks or _has_known_stem(word, word_ranks):
        return True
    return any(
        word[:cut] in word_ranks and word[cut:] in word_ranks
        for cut in range(_MIN_WORD_RANK_LENGTH, len(word) - _MIN_WORD_RANK_LENGTH + 1)
    )


def _has_known_stem(word: str, word_ranks: Mapping[str, int]) -> bool:
    candidates: list[str] = []
    if word.endswith(("ies", "ied")) and len(word) > _MIN_SHORT_EDIT_LENGTH:
        candidates.append(f"{word[:-3]}y")
    if word.endswith("ing") and len(word) > _MIN_FULL_EDIT_LENGTH:
        stem = word[:-3]
        candidates.extend((stem, f"{stem}e"))
        if len(stem) > 1 and stem[-1] == stem[-2]:
            candidates.append(stem[:-1])
    if word.endswith("ed") and len(word) > _MIN_SHORT_EDIT_LENGTH:
        stem = word[:-2]
        candidates.extend((stem, word[:-1]))
        if len(stem) > 1 and stem[-1] == stem[-2]:
            candidates.append(stem[:-1])
    if word.endswith(("es", "er", "ly")) and len(word) > _MIN_SHORT_EDIT_LENGTH:
        stem = word[:-2]
        candidates.extend((stem, f"{stem}e"))
    if word.endswith(("ment", "ness", "able", "less")) and len(word) > _MIN_FULL_EDIT_LENGTH:
        candidates.append(word[:-4])
    if word.endswith("s") and len(word) > _MIN_WORD_RANK_LENGTH:
        candidates.append(word[:-1])
    return any(cand in word_ranks for cand in candidates)


def _collapse_repeats(word: str, word_ranks: Mapping[str, int]) -> str:
    runs = list(_REPEAT_3PLUS_RE.finditer(word))
    if not runs:
        return word
    double_collapsed = _REPEAT_3PLUS_RE.sub(r"\1\1", word)
    if _is_known_or_compound(double_collapsed, word_ranks):
        return double_collapsed
    single_collapsed = _REPEAT_3PLUS_RE.sub(r"\1", word)
    if _is_known_or_compound(single_collapsed, word_ranks):
        return single_collapsed
    if 1 < len(runs) <= _MAX_MIXED_REPEAT_RUNS:
        mixed = _best_mixed_collapse(word, runs, word_ranks)
        if mixed is not None:
            return mixed
    return double_collapsed


def _best_mixed_collapse(
    word: str, runs: list[re.Match[str]], word_ranks: Mapping[str, int]
) -> str | None:
    best: str | None = None
    best_rank = float("inf")
    for lengths in itertools.product((2, 1), repeat=len(runs)):
        parts: list[str] = []
        cursor = 0
        for run, keep in zip(runs, lengths, strict=True):
            parts.append(word[cursor : run.start()])
            parts.append(run.group(1) * keep)
            cursor = run.end()
        parts.append(word[cursor:])
        candidate = "".join(parts)
        rank = word_ranks.get(candidate)
        if rank is not None and rank < best_rank:
            best = candidate
            best_rank = rank
    return best


def _best_one_edit(word: str, word_ranks: Mapping[str, int]) -> str | None:
    splits = [(word[:idx], word[idx:]) for idx in range(len(word) + 1)]
    transposes = (
        left + right[1] + right[0] + right[2:] for left, right in splits if len(right) > 1
    )
    inserts = (left + ch + right for left, right in splits for ch in _ALPHABET)
    if len(word) < _MIN_FULL_EDIT_LENGTH:
        pool = itertools.chain(transposes, inserts)
    else:
        deletes = (left + right[1:] for left, right in splits if right)
        replaces = (
            left + ch + right[1:]
            for left, right in splits
            if right
            for ch in _ALPHABET
            if ch != right[0]
        )
        pool = itertools.chain(deletes, transposes, replaces, inserts)
    best: str | None = None
    best_rank = _MAX_EDIT_CANDIDATE_RANK + 1
    for candidate in pool:
        if len(candidate) < _MIN_SHORT_EDIT_LENGTH:
            continue
        rank = word_ranks.get(candidate)
        if rank is not None and rank < best_rank:
            best = candidate
            best_rank = rank
    return best
