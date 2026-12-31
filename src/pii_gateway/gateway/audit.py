"""Audit trail: one JSON line per request with entity *counts* only, never values."""

import json
import logging
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from pii_gateway.entities import EntityType
from pii_gateway.policy import Action

AUDIT_LOGGER = logging.getLogger("pii_gateway.audit")
_MAX_MODEL_NAME = 100


@dataclass(frozen=True, slots=True)
class AuditTrail:
    endpoint: str
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: float = field(default_factory=time.perf_counter)
    model: str | None = None
    stream: bool = False
    entities: Mapping[EntityType, int] = field(default_factory=dict)
    actions: Mapping[Action, int] = field(default_factory=dict)

    def with_request(self, model: str, stream: bool) -> "AuditTrail":
        return replace(self, model=model[:_MAX_MODEL_NAME], stream=stream)

    def with_counts(
        self, entities: Mapping[EntityType, int], actions: Mapping[Action, int]
    ) -> "AuditTrail":
        return replace(self, entities=entities, actions=actions)

    def emit(self, status_code: int, outcome: str) -> None:
        record = {
            "event": "request",
            "request_id": self.request_id,
            "endpoint": self.endpoint,
            "model": self.model,
            "stream": self.stream,
            "status": status_code,
            "outcome": outcome,
            "duration_ms": round((time.perf_counter() - self.started) * 1000, 2),
            "entities": {entity.value: count for entity, count in sorted(self.entities.items())},
            "actions": {action.value: count for action, count in sorted(self.actions.items())},
        }
        AUDIT_LOGGER.info(json.dumps(record, sort_keys=True))
