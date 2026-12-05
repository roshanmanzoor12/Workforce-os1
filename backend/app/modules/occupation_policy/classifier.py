"""Pure classifier for already authorized observations; no collection or enforcement.
Rules must be loaded from the trusted workspace by the future integration layer.
"""
from dataclasses import dataclass
from typing import Literal, Iterable
import re

Classification = Literal['productive','neutral','non_productive','prohibited','unclassified']
ALLOWED = frozenset(('productive','neutral','non_productive','prohibited'))

@dataclass(frozen=True)
class Rule:
    kind: Literal['application','website']
    value: str
    classification: Classification


def normalize(kind: str, value: str) -> str:
    value = value.strip().casefold()
    if kind == 'website':
        value = value.rstrip('.').encode('idna').decode('ascii')
        if len(value) > 253 or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', x) for x in value.split('.')):
            raise ValueError('Expected hostname only, not URL or query')
    elif kind == 'application':
        if not value or any(c in value for c in '/\\\x00'):
            raise ValueError('Expected application identity, not file path')
    else:
        raise ValueError('Invalid observation kind')
    return value


def classify(kind: str, value: str, rules: Iterable[Rule]) -> Classification:
    target = normalize(kind, value)
    matches = set()
    for rule in rules:
        if rule.kind != kind:
            continue
        if rule.classification not in ALLOWED:
            raise ValueError('Invalid policy classification')
        if normalize(kind, rule.value) == target:
            matches.add(rule.classification)
    # Conflicting rules need human review; never invent a violation.
    return next(iter(matches)) if len(matches) == 1 else 'unclassified'
