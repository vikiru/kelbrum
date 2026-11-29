"""Default feature configuration values."""

from enum import StrEnum

DEFAULT_EMBEDDING_MODEL = 'sentence-transformers/all-mpnet-base-v2'
DEFAULT_EMBEDDING_BATCH_SIZE = 16


class KnownEmbeddingModel(StrEnum):
    """Pre-defined, calibrated embedding model short aliases (ordered by preference)."""

    MPNET = 'mpnet'
    BGE_BASE = 'bge-base'
    MINILM = 'minilm'


EMBEDDING_MODEL_ALIASES: dict[KnownEmbeddingModel, str] = {
    KnownEmbeddingModel.MPNET: 'sentence-transformers/all-mpnet-base-v2',
    KnownEmbeddingModel.BGE_BASE: 'BAAI/bge-base-en-v1.5',
    KnownEmbeddingModel.MINILM: 'sentence-transformers/all-MiniLM-L6-v2',
}


def resolve_embedding_model_id(model_name_or_alias: str) -> str:
    """Resolve a known alias (e.g. 'mpnet', 'bge-base') to its HF repo ID, or pass custom IDs through."""
    normalized = model_name_or_alias.strip()
    try:
        return EMBEDDING_MODEL_ALIASES[KnownEmbeddingModel(normalized.lower())]
    except ValueError:
        return normalized


EMBEDDING_MODEL_CALIBRATIONS: dict[str, tuple[float, float]] = {
    'sentence-transformers/all-mpnet-base-v2': (0.42, 0.54),
    'sentence-transformers/all-MiniLM-L6-v2': (0.30, 0.375),
    'BAAI/bge-base-en-v1.5': (0.6534, 0.7179),
}

EMBEDDING_MODEL_BATCH_SIZES: dict[str, int] = {
    'sentence-transformers/all-mpnet-base-v2': 8,
    'sentence-transformers/all-MiniLM-L6-v2': 128,
    'BAAI/bge-base-en-v1.5': 32,
}


def default_embedding_gate(model_identifier: str | None = None) -> tuple[float, float]:
    """Return calibrated (tau_min, tau_max) embedding soft-gate thresholds for a given model."""
    if not model_identifier:
        return EMBEDDING_MODEL_CALIBRATIONS[DEFAULT_EMBEDDING_MODEL]
    if model_identifier in EMBEDDING_MODEL_CALIBRATIONS:
        return EMBEDDING_MODEL_CALIBRATIONS[model_identifier]
    ident_lower = model_identifier.lower()
    if 'mpnet' in ident_lower:
        return EMBEDDING_MODEL_CALIBRATIONS['sentence-transformers/all-mpnet-base-v2']
    if 'minilm' in ident_lower:
        return EMBEDDING_MODEL_CALIBRATIONS['sentence-transformers/all-MiniLM-L6-v2']
    if 'bge' in ident_lower:
        return EMBEDDING_MODEL_CALIBRATIONS['BAAI/bge-base-en-v1.5']
    return EMBEDDING_MODEL_CALIBRATIONS[DEFAULT_EMBEDDING_MODEL]


def default_embedding_batch_size(model_identifier: str | None = None) -> int:
    """Return the memory-calibrated embedding batch size for a model."""
    if not model_identifier:
        return EMBEDDING_MODEL_BATCH_SIZES.get(DEFAULT_EMBEDDING_MODEL, DEFAULT_EMBEDDING_BATCH_SIZE)
    if model_identifier in EMBEDDING_MODEL_BATCH_SIZES:
        return EMBEDDING_MODEL_BATCH_SIZES[model_identifier]
    ident_lower = model_identifier.lower()
    if 'mpnet' in ident_lower:
        return EMBEDDING_MODEL_BATCH_SIZES['sentence-transformers/all-mpnet-base-v2']
    if 'minilm' in ident_lower:
        return EMBEDDING_MODEL_BATCH_SIZES['sentence-transformers/all-MiniLM-L6-v2']
    if 'bge-base' in ident_lower:
        return EMBEDDING_MODEL_BATCH_SIZES['BAAI/bge-base-en-v1.5']
    return DEFAULT_EMBEDDING_BATCH_SIZE
