"""Validated feature assembly configuration."""

from enum import StrEnum

import msgspec

from features.constants import default_embedding_batch_size

_NGRAM_RANGE_LENGTH = 2


class EmbeddingSource(StrEnum):
    """Identify where an embedding model is resolved from."""

    LOCAL = 'local'
    REMOTE = 'remote'


class EmbeddingModel(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """Describe one embedding model without ambiguous path and boolean flags."""

    source: EmbeddingSource
    identifier: str
    revision: str | None = None

    def __post_init__(self) -> None:
        """Reject empty model references and invalid revision combinations."""
        if not self.identifier.strip():
            raise ValueError('embedding model identifier cannot be empty')
        if self.source is EmbeddingSource.LOCAL and self.revision is not None:
            raise ValueError('local embedding models do not accept a remote revision')

    @property
    def local_only(self) -> bool:
        """Return whether model loading must stay on the local filesystem."""
        return self.source is EmbeddingSource.LOCAL


class FeatureConfig(msgspec.Struct, frozen=True):
    """Behavioral choices that identify a feature bundle."""

    embedding: EmbeddingModel | None = None
    embedding_batch_size: int | None = None
    source_snapshot_id: str | None = None
    include_studios: bool = False
    include_tfidf: bool = False
    # Materialize the BM25 block for reuse. The recommender controls its scoring channels separately.
    include_bm25: bool = False
    include_lsa: bool = False
    synopsis_ngram_range: tuple[int, int] = (1, 2)
    synopsis_sublinear_tf: bool = True
    synopsis_stop_words: str | None = 'english'
    synopsis_min_df: int = 2
    synopsis_max_df: float = 0.95
    synopsis_max_features: int = 5_000
    latent_dimensions: int = 200
    latent_max_iter: int = 200

    def __post_init__(self) -> None:
        if self.synopsis_min_df < 1 or self.synopsis_max_features < 1:
            raise ValueError('synopsis limits must be positive')
        if self.embedding_batch_size is not None and self.embedding_batch_size < 1:
            raise ValueError('embedding batch size must be positive')
        if self.embedding is not None and self.embedding_batch_size is None:
            object.__setattr__(self, 'embedding_batch_size', default_embedding_batch_size(self.embedding.identifier))
        if not 0.0 < self.synopsis_max_df <= 1.0 or self.latent_dimensions < 1 or self.latent_max_iter < 1:
            raise ValueError('invalid synopsis configuration')
        ngram_range = self.synopsis_ngram_range
        if len(ngram_range) != _NGRAM_RANGE_LENGTH or ngram_range[0] < 1 or ngram_range[0] > ngram_range[1]:
            raise ValueError('synopsis ngram range must be an ordered positive pair')
