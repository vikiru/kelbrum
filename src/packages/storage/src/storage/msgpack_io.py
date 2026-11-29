"""Atomic MessagePack persistence with strict msgspec decoding."""

from pathlib import Path

import msgspec

from storage.atomic import write_atomic
from storage.errors import CorruptArtifactError, require_artifact


def write_msgpack(path: Path, payload: object) -> None:
    """Atomically encode and write a typed payload as MessagePack."""
    encoded = msgspec.msgpack.encode(payload)
    write_atomic(path, lambda temporary_path: temporary_path.write_bytes(encoded))


def read_msgpack[T](path: Path, payload_type: type[T]) -> T:
    """Read and validate a MessagePack artifact into ``payload_type``."""
    require_artifact(path, 'Msgpack')
    try:
        return msgspec.msgpack.decode(path.read_bytes(), type=payload_type)
    except (OSError, msgspec.MsgspecError) as error:
        raise CorruptArtifactError(f'Could not read msgpack artifact: {path}') from error
