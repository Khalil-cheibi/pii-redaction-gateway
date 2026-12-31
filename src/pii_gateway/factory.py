"""Builds the redaction pipeline from settings (policy file and optional gazetteer)."""

from pii_gateway.analyzer import Analyzer
from pii_gateway.config import Settings
from pii_gateway.detectors import default_detectors
from pii_gateway.detectors.person import load_gazetteer
from pii_gateway.policy import DEFAULT_POLICY, load_policy
from pii_gateway.pseudonymiser import Pseudonymiser


def build_pseudonymiser(settings: Settings) -> Pseudonymiser:
    """Fail fast (ConfigurationError) if the policy or gazetteer file is unusable."""
    policy = load_policy(settings.policy_path) if settings.policy_path else DEFAULT_POLICY
    given_names = (
        load_gazetteer(settings.names_gazetteer_path) if settings.names_gazetteer_path else None
    )
    analyzer = Analyzer(default_detectors(given_names), min_score=policy.min_score)
    return Pseudonymiser(analyzer, policy)
