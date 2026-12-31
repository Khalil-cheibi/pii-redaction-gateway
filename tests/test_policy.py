from pathlib import Path

import pytest

from pii_gateway.entities import EntityType
from pii_gateway.errors import PolicyError
from pii_gateway.policy import DEFAULT_POLICY, Action, Policy, load_policy

EXAMPLE_POLICY = Path(__file__).parents[1] / "config" / "policy.yaml"


def test_default_policy_blocks_cards_and_pseudonymises_the_rest() -> None:
    assert DEFAULT_POLICY.action_for(EntityType.CARD) is Action.BLOCK
    others = set(EntityType) - {EntityType.CARD}
    assert {DEFAULT_POLICY.action_for(entity) for entity in others} == {Action.PSEUDONYMISE}


def test_shipped_example_policy_matches_the_default() -> None:
    loaded = load_policy(EXAMPLE_POLICY)
    assert loaded.min_score == DEFAULT_POLICY.min_score
    for entity in EntityType:
        assert loaded.action_for(entity) is DEFAULT_POLICY.action_for(entity)


def test_load_policy_with_partial_entities_uses_default_action(tmp_path: Path) -> None:
    path = tmp_path / "policy.yaml"
    path.write_text("default_action: redact\nentities:\n  EMAIL: pseudonymise\n", "utf-8")
    policy = load_policy(path)
    assert policy.action_for(EntityType.EMAIL) is Action.PSEUDONYMISE
    assert policy.action_for(EntityType.IBAN) is Action.REDACT


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("entities:\n  PASSPORT: block\n", "invalid policy"),
        ("entities:\n  EMAIL: encrypt\n", "invalid policy"),
        ("min_score: 2\n", "invalid policy"),
        ("unexpected: true\n", "invalid policy"),
        ("entities: [unclosed\n", "not valid YAML"),
        ("- just\n- a list\n", "mapping"),
    ],
)
def test_load_policy_rejects_bad_files(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "policy.yaml"
    path.write_text(content, "utf-8")
    with pytest.raises(PolicyError, match=message):
        load_policy(path)


def test_load_policy_reports_missing_file(tmp_path: Path) -> None:
    with pytest.raises(PolicyError, match="cannot read"):
        load_policy(tmp_path / "absent.yaml")


def test_load_policy_reports_a_file_that_is_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "latin1.yaml"
    path.write_bytes("default_action: redact # défaut\n".encode("latin-1"))
    with pytest.raises(PolicyError, match="UTF-8"):
        load_policy(path)


def test_policy_is_immutable() -> None:
    with pytest.raises(ValueError, match="frozen"):
        DEFAULT_POLICY.min_score = 0.1  # type: ignore[misc]


def test_empty_yaml_means_default_policy(tmp_path: Path) -> None:
    path = tmp_path / "empty.yaml"
    path.write_text("", "utf-8")
    assert load_policy(path) == Policy()
