import itertools

import pytest

from pii_gateway.entities import EntityType
from pii_gateway.placeholders import (
    MAX_PENDING_CHARS,
    StreamRestorer,
    format_placeholder,
    restore_text,
)

MAPPING = {
    "<EMAIL_1>": "anna.muster@example.com",
    "<PHONE_12>": "+41 22 123 45 67",
}


def _stream(fragments: list[str]) -> str:
    restorer = StreamRestorer(MAPPING)
    emitted = [restorer.feed(fragment) for fragment in fragments]
    return "".join(emitted) + restorer.flush()


def test_format_placeholder() -> None:
    assert format_placeholder(EntityType.IBAN, 3) == "<IBAN_3>"


def test_restore_text_leaves_unknown_placeholders_and_markup_alone() -> None:
    text = "Hi <EMAIL_1>, call <PHONE_12>; keep <EMAIL_9>, a<b and <CARD_REDACTED>."
    assert restore_text(text, MAPPING) == (
        "Hi anna.muster@example.com, call +41 22 123 45 67; keep <EMAIL_9>, a<b and "
        "<CARD_REDACTED>."
    )


def test_stream_restores_placeholders_split_at_every_position() -> None:
    text = "Write to <EMAIL_1> or ring <PHONE_12>!"
    expected = restore_text(text, MAPPING)
    for cut_a, cut_b in itertools.combinations(range(1, len(text)), 2):
        fragments = [text[:cut_a], text[cut_a:cut_b], text[cut_b:]]
        assert _stream(fragments) == expected, fragments


def test_stream_restores_character_by_character() -> None:
    text = "<EMAIL_1><PHONE_12> <EMAIL_1"
    assert _stream(list(text)) == restore_text(text, MAPPING)


def test_stream_releases_text_that_cannot_be_a_placeholder() -> None:
    restorer = StreamRestorer(MAPPING)
    assert restorer.feed("if a < b then") == "if a < b then"
    assert restorer.feed("tail <EMA") == "tail "
    assert restorer.feed("IL_1> done") == "anna.muster@example.com done"


@pytest.mark.parametrize("fragment", ["<" + "A" * 40, "<EMAIL_" + "1" * 40])
def test_stream_buffer_is_bounded(fragment: str) -> None:
    restorer = StreamRestorer(MAPPING)
    emitted = restorer.feed(fragment)
    assert len(fragment) - len(emitted) <= MAX_PENDING_CHARS
    assert emitted + restorer.flush() == fragment


def test_flush_emits_an_unfinished_placeholder_verbatim() -> None:
    restorer = StreamRestorer(MAPPING)
    assert restorer.feed("end <EMAIL_") == "end "
    assert restorer.flush() == "<EMAIL_"
    assert restorer.flush() == ""
