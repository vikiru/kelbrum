"""Deterministic identities for stages, caches, and generated artifacts."""

from collections.abc import Mapping
from hashlib import sha256
from math import isfinite

import msgspec
import orjson


class IdentityInputs(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """Semantic inputs that determine whether an artifact can be reused."""

    contract_identity: str
    source_identity: str
    # Row-aligned artifacts become incompatible when the same IDs are reordered.
    ordered_ids: tuple[int, ...] = ()
    configuration_identity: str = '-'
    policy_identity: str = '-'
    registry_identity: str = '-'
    producer_identity: str = '-'


def derive_identity(inputs: IdentityInputs) -> str:
    """Return a stable identity from explicit semantic and implementation inputs."""
    return derive_payload_identity(inputs)


def derive_stage_identity(
    stage: str,
    *,
    source_identity: str,
    contract_identity: str | None = None,
    ordered_ids: tuple[int, ...] = (),
    configuration_identity: str = '-',
    policy_identity: str = '-',
    registry_identity: str = '-',
    producer_identity: str = '-',
) -> str:
    """Build one identity for a derived stage from its semantic inputs."""
    if not stage.strip():
        raise ValueError('stage identity requires a non-empty stage')
    resolved_contract = f'{stage}:{contract_identity}' if contract_identity else stage
    return derive_identity(
        IdentityInputs(
            contract_identity=resolved_contract,
            source_identity=source_identity,
            ordered_ids=ordered_ids,
            configuration_identity=configuration_identity,
            policy_identity=policy_identity,
            registry_identity=registry_identity,
            producer_identity=producer_identity,
        )
    )


_ORJSON_IDENTITY_OPTIONS = orjson.OPT_SORT_KEYS | orjson.OPT_NON_STR_KEYS


def derive_payload_identity(value: object) -> str:
    """Return a stable hash for a JSON-compatible semantic payload."""
    payload = orjson.dumps(_canonicalize(value), option=_ORJSON_IDENTITY_OPTIONS)
    return sha256(payload).hexdigest()


def _canonicalize(value: object) -> object:
    """Normalize unordered containers before serializing an identity payload."""
    # orjson encodes non-finite floats as null, so preserve them with a type marker.
    if isinstance(value, float) and not isfinite(value):
        return {'__type__': 'non_finite_float', 'value': str(value)}
    if isinstance(value, msgspec.Struct):
        return {
            '__type__': type(value).__qualname__,
            'fields': {
                field.name: _canonicalize(getattr(value, field.name)) for field in msgspec.structs.fields(type(value))
            },
        }
    if isinstance(value, Mapping):
        return {_canonical_mapping_key(key): _canonicalize(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        items = [_canonicalize(item) for item in value]
        return {'__type__': 'set', 'items': sorted(items, key=_canonical_sort_key)}
    if isinstance(value, list):
        return [_canonicalize(item) for item in value]
    if isinstance(value, tuple):
        return {'__type__': 'tuple', 'items': [_canonicalize(item) for item in value]}
    return msgspec.to_builtins(value)


def _canonical_mapping_key(key: object) -> object:
    """Convert mapping keys (including tuple keys) into orjson-safe canonical keys."""
    if isinstance(key, (str, int, float, bool)) or key is None:
        return key
    return orjson.dumps(_canonicalize(key), option=_ORJSON_IDENTITY_OPTIONS).decode('utf-8')


def _canonical_sort_key(value: object) -> bytes:
    return orjson.dumps(value, option=_ORJSON_IDENTITY_OPTIONS)
