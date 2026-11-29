"""Typed JSONL reader validated via msgspec Structs."""

from pathlib import Path

import msgspec

from storage.errors import CorruptArtifactError, require_artifact


def read_jsonl[T](path: Path, row_type: type[T]) -> tuple[T, ...]:
    """Stream a UTF-8 JSONL file line-by-line and validate every non-empty line against ``row_type``."""
    require_artifact(path, 'JSONL')
    rows: list[T] = []
    try:
        with path.open('rb') as stream:
            for line_number, raw_line in enumerate(stream, 1):
                if not raw_line.strip():
                    continue
                try:
                    rows.append(msgspec.json.decode(raw_line, type=row_type))
                except msgspec.MsgspecError as error:
                    raise CorruptArtifactError(f'Invalid JSONL line {line_number} in {path}: {error}') from error
    except OSError as error:
        raise CorruptArtifactError(f'Could not read JSONL artifact: {path}') from error
    return tuple(rows)
