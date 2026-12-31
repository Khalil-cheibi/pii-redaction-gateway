"""Per-entity redaction policy, loaded from YAML."""

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pii_gateway.analyzer import DEFAULT_MIN_SCORE
from pii_gateway.entities import EntityType
from pii_gateway.errors import PolicyError, describe_validation_error


class Action(StrEnum):
    PSEUDONYMISE = "pseudonymise"  # reversible placeholder, restored in the response
    REDACT = "redact"  # irreversible marker
    BLOCK = "block"  # reject the whole request


class Policy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    default_action: Action = Action.PSEUDONYMISE
    min_score: float = Field(default=DEFAULT_MIN_SCORE, ge=0.0, le=1.0)
    entities: dict[EntityType, Action] = Field(default_factory=dict)

    def action_for(self, entity_type: EntityType) -> Action:
        return self.entities.get(entity_type, self.default_action)


# Card numbers are blocked: sending them to a third party widens PCI DSS scope.
DEFAULT_POLICY = Policy(entities={EntityType.CARD: Action.BLOCK})


def load_policy(path: Path) -> Policy:
    """Load and validate a policy file; every problem becomes a PolicyError."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as error:
        msg = f"cannot read policy file {path.name!r}: {error.strerror}"
        raise PolicyError(msg) from error
    except UnicodeDecodeError as error:
        msg = f"policy file {path.name!r} is not valid UTF-8"
        raise PolicyError(msg) from error
    except yaml.YAMLError as error:
        msg = f"policy file {path.name!r} is not valid YAML: {error}"
        raise PolicyError(msg) from error
    if raw is None:
        return Policy()
    if not isinstance(raw, dict):
        msg = f"policy file {path.name!r} must contain a mapping at the top level"
        raise PolicyError(msg)
    try:
        return Policy.model_validate(raw)
    except ValidationError as error:
        msg = f"invalid policy in {path.name!r}: {describe_validation_error(error)}"
        raise PolicyError(msg) from error
