"""Replaces detected personal data according to the policy, with reversible placeholders."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType

from pii_gateway.analyzer import Analyzer
from pii_gateway.entities import Detection, EntityType
from pii_gateway.errors import BlockedByPolicyError
from pii_gateway.placeholders import find_placeholders, format_placeholder, redaction_marker
from pii_gateway.policy import Action, Policy


@dataclass(frozen=True, slots=True)
class PseudonymisedBatch:
    """Result for all texts of one request.

    ``restore_map`` (placeholder -> original) is the only place where the personal data
    survives. It lives in memory for the request and is never logged or repr'd.
    """

    texts: tuple[str, ...]
    restore_map: Mapping[str, str] = field(repr=False)
    entity_counts: Mapping[EntityType, int]
    action_counts: Mapping[Action, int]


class _PlaceholderAssigner:
    """Gives each distinct (type, canonical value) a numbered placeholder. Request-scoped."""

    def __init__(self, reserved: frozenset[str]) -> None:
        self._reserved = reserved
        self._by_value: dict[tuple[EntityType, str], str] = {}
        self._originals: dict[str, str] = {}
        self._counters: Counter[EntityType] = Counter()

    def placeholder_for(self, detection: Detection) -> str:
        key = (detection.entity_type, detection.canonical)
        existing = self._by_value.get(key)
        if existing is not None:
            return existing
        placeholder = self._next_free(detection.entity_type)
        self._by_value[key] = placeholder
        self._originals[placeholder] = detection.text
        return placeholder

    def _next_free(self, entity_type: EntityType) -> str:
        while True:
            self._counters[entity_type] += 1
            placeholder = format_placeholder(entity_type, self._counters[entity_type])
            if placeholder not in self._reserved:
                return placeholder

    def restore_map(self) -> Mapping[str, str]:
        return MappingProxyType(dict(self._originals))


class Pseudonymiser:
    def __init__(self, analyzer: Analyzer, policy: Policy) -> None:
        self._analyzer = analyzer
        self._policy = policy

    def pseudonymise(self, texts: Sequence[str]) -> PseudonymisedBatch:
        """Analyse every text, enforce ``block``, then rewrite with placeholders/markers."""
        analysed = [(text, self._analyzer.analyze(text)) for text in texts]
        detections = [detection for _, found in analysed for detection in found]
        self._enforce_block(detections)
        assigner = _PlaceholderAssigner(find_placeholders(texts))
        rewritten = tuple(self._rewrite(text, found, assigner) for text, found in analysed)
        actions = Counter(self._policy.action_for(d.entity_type) for d in detections)
        return PseudonymisedBatch(
            texts=rewritten,
            restore_map=assigner.restore_map(),
            entity_counts=MappingProxyType(dict(Counter(d.entity_type for d in detections))),
            action_counts=MappingProxyType(dict(actions)),
        )

    def _enforce_block(self, detections: Sequence[Detection]) -> None:
        blocked = Counter(
            d.entity_type
            for d in detections
            if self._policy.action_for(d.entity_type) is Action.BLOCK
        )
        if blocked:
            raise BlockedByPolicyError(blocked)

    def _rewrite(
        self, text: str, detections: Sequence[Detection], assigner: _PlaceholderAssigner
    ) -> str:
        parts: list[str] = []
        cursor = 0
        for detection in detections:
            parts.append(text[cursor : detection.start])
            if self._policy.action_for(detection.entity_type) is Action.REDACT:
                parts.append(redaction_marker(detection.entity_type))
            else:
                parts.append(assigner.placeholder_for(detection))
            cursor = detection.end
        parts.append(text[cursor:])
        return "".join(parts)
