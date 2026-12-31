import pytest

from pii_gateway.analyzer import Analyzer
from pii_gateway.detectors import default_detectors
from pii_gateway.entities import EntityType
from pii_gateway.errors import BlockedByPolicyError
from pii_gateway.placeholders import restore_text
from pii_gateway.policy import DEFAULT_POLICY, Action, Policy
from pii_gateway.pseudonymiser import Pseudonymiser

EMAIL_A = "anna.muster@example.com"
EMAIL_B = "luca.rossi@example.org"


def _pseudonymiser(policy: Policy = DEFAULT_POLICY) -> Pseudonymiser:
    return Pseudonymiser(Analyzer(default_detectors(), min_score=policy.min_score), policy)


def test_same_value_gets_the_same_placeholder_across_messages() -> None:
    batch = _pseudonymiser().pseudonymise(
        [f"Contact {EMAIL_A} or {EMAIL_B}.", f"Reminder: {EMAIL_A}"]
    )
    assert batch.texts == ("Contact <EMAIL_1> or <EMAIL_2>.", "Reminder: <EMAIL_1>")
    assert batch.entity_counts == {EntityType.EMAIL: 3}


def test_spelling_variants_share_a_placeholder_via_normalisation() -> None:
    batch = _pseudonymiser().pseudonymise(
        ["IBAN CH93 0076 2011 6238 5295 7", "same as CH9300762011623852957"]
    )
    assert batch.texts == ("IBAN <IBAN_1>", "same as <IBAN_1>")


def test_restore_returns_the_original_values() -> None:
    batch = _pseudonymiser().pseudonymise([f"Mail {EMAIL_A}, AVS 756.1234.5678.97"])
    reply = "I wrote to <EMAIL_1> about <AHV_1>."
    assert restore_text(reply, batch.restore_map) == (
        f"I wrote to {EMAIL_A} about 756.1234.5678.97."
    )


def test_redact_action_is_not_reversible() -> None:
    policy = Policy(entities={EntityType.IP: Action.REDACT})
    batch = _pseudonymiser(policy).pseudonymise(["login from 192.0.2.17"])
    assert batch.texts == ("login from <IP_REDACTED>",)
    assert batch.restore_map == {}
    assert batch.action_counts == {Action.REDACT: 1}


def test_block_action_rejects_the_whole_batch_without_echoing_values() -> None:
    with pytest.raises(BlockedByPolicyError) as raised:
        _pseudonymiser().pseudonymise([f"{EMAIL_A}", "card 4111 1111 1111 1111"])
    assert raised.value.counts == {EntityType.CARD: 1}
    assert "4111" not in str(raised.value)


def test_placeholders_already_in_the_input_are_never_reused() -> None:
    batch = _pseudonymiser().pseudonymise([f"Template <EMAIL_1> for {EMAIL_A}"])
    assert batch.texts == ("Template <EMAIL_1> for <EMAIL_2>",)
    assert restore_text("<EMAIL_1> <EMAIL_2>", batch.restore_map) == f"<EMAIL_1> {EMAIL_A}"


def test_text_without_personal_data_is_unchanged() -> None:
    batch = _pseudonymiser().pseudonymise(["Summarise the meeting notes, please."])
    assert batch.texts == ("Summarise the meeting notes, please.",)
    assert batch.entity_counts == {}


def test_repr_never_exposes_the_mapping() -> None:
    batch = _pseudonymiser().pseudonymise([EMAIL_A])
    assert EMAIL_A not in repr(batch)
