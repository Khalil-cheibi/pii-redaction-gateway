import itertools
import re

import pytest

from pii_gateway.checksums import ahv_is_valid, iban_is_valid
from pii_gateway.entities import EntityType
from pii_gateway.evaluation.corpus import (
    LOCALES,
    NEGATIVE_KINDS,
    Sample,
    faker_given_names,
    generate_corpus,
)

Corpus = tuple[Sample, ...]


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return generate_corpus(300, seed=5)


def test_same_seed_same_corpus_and_different_seed_different_corpus(corpus: Corpus) -> None:
    assert generate_corpus(300, seed=5) == corpus
    assert generate_corpus(300, seed=6) != corpus


def test_cycles_through_the_four_locales(corpus: Corpus) -> None:
    assert [s.locale for s in corpus[:4]] == list(LOCALES)
    assert set(LOCALES) == {"fr_CH", "de_CH", "it_CH", "en"}


def test_spans_are_in_bounds_ordered_and_disjoint(corpus: Corpus) -> None:
    for sample in corpus:
        spans = sorted(sample.entities + sample.negatives, key=lambda s: s.start)
        assert all(0 <= s.start < s.end <= len(sample.text) for s in spans)
        assert all(a.end <= b.start for a, b in itertools.pairwise(spans))
        assert all(s.label in NEGATIVE_KINDS for s in sample.negatives)
        assert all(s.label in EntityType.__members__ for s in sample.entities)


def test_checksummed_values_are_valid(corpus: Corpus) -> None:
    values = [value for sample in corpus for value in sample.values()]
    ahv = [re.sub(r"\D", "", v) for kind, v in values if kind is EntityType.AHV]
    iban = [re.sub(r"[ -]", "", v).upper() for kind, v in values if kind is EntityType.IBAN]
    assert ahv
    assert iban
    assert all(ahv_is_valid(number) for number in ahv)
    assert all(iban_is_valid(number) for number in iban)


def test_corpus_contains_every_entity_type_and_negative_kind(corpus: Corpus) -> None:
    labels = {span.label for sample in corpus for span in sample.entities}
    kinds = {span.label for sample in corpus for span in sample.negatives}
    assert labels == {entity.value for entity in EntityType}
    assert kinds == set(NEGATIVE_KINDS)


def test_rejects_empty_corpus() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        generate_corpus(0, seed=1)


def test_known_names_gazetteer_covers_all_locales() -> None:
    names = faker_given_names()
    assert len(names) > 1000
    assert {"Peter", "Achille"} <= names
