"""Optional synopsis embedding generation without persistence concerns."""

from collections.abc import Mapping, Sequence
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from re import compile as re_compile
from typing import Protocol, cast

import numpy as np
from numpy.typing import NDArray

from config import bind_logger
from features.constants import default_embedding_batch_size
from features.synopsis import clean_single_synopsis, is_sparse_sequel_synopsis

log = bind_logger(package='features', stage='embeddings')
_SENTENCE_SPLIT_REGEX = re_compile(r'(?<=[.!?])\s+')


class _CudaModule(Protocol):
    def is_available(self) -> bool: ...


class _TorchModule(Protocol):
    cuda: _CudaModule


class _SentenceTransformersModule(Protocol):
    SentenceTransformer: type['_SentenceTransformer']


class _Tokenizer(Protocol):
    def encode(self, text: str, *, add_special_tokens: bool, truncation: bool) -> list[int]: ...

    def decode(self, token_ids: Sequence[int], *, skip_special_tokens: bool) -> str: ...


class _SentenceTransformer(Protocol):
    def __init__(
        self,
        model_name: str,
        *,
        revision: str | None,
        local_files_only: bool,
        model_kwargs: Mapping[str, object] | None,
        device: str,
    ) -> None: ...

    max_seq_length: int | None
    tokenizer: _Tokenizer

    def get_embedding_dimension(self) -> int | None: ...

    def encode(
        self,
        texts: Sequence[str],
        *,
        batch_size: int,
        normalize_embeddings: bool,
        convert_to_numpy: bool,
        show_progress_bar: bool,
    ) -> NDArray[np.floating]: ...


EMBEDDING_INPUT_WINDOW_SIZE = 384


def encode_synopsis_embeddings(
    texts: Sequence[str | None],
    *,
    model_name: str,
    revision: str | None = None,
    local_only: bool = True,
    batch_size: int | None = None,
    model_path: str | Path | None = None,
) -> NDArray[np.float32]:
    """Encode cleaned synopsis text; unusable placeholders and sequel stubs become zero vectors."""
    if not model_name.strip():
        raise ValueError('embedding model name cannot be empty')
    cleaned: list[str] = []
    for text in texts:
        normalized = clean_single_synopsis(text)
        if normalized and not is_sparse_sequel_synopsis(normalized) and len(normalized.split()) >= 5:
            cleaned.append(normalized)
        else:
            cleaned.append('')
    model_target = str(model_path) if model_path is not None else model_name
    model = _embedding_model(model_target, revision, local_only=local_only, device=_embedding_device())
    resolved_batch_size = batch_size or default_embedding_batch_size(model_name)
    if resolved_batch_size < 1:
        raise ValueError('embedding batch size must be positive')
    return _encode_in_batches(model, cleaned, resolved_batch_size)


def _embedding_device() -> str:
    """Select CUDA when available and retain a portable CPU fallback."""
    torch = cast('_TorchModule', import_module('torch'))
    return 'cuda' if torch.cuda.is_available() else 'cpu'


def clear_embedding_model_cache() -> None:
    """Release cached SentenceTransformer model instances from RAM/VRAM."""
    _embedding_model.cache_clear()


@lru_cache(maxsize=4)
def _embedding_model(
    model_name: str,
    revision: str | None,
    *,
    local_only: bool,
    device: str,
) -> _SentenceTransformer:
    module = cast('_SentenceTransformersModule', import_module('sentence_transformers'))
    model_kwargs: dict[str, object] = {}
    if device == 'cuda':
        torch = import_module('torch')
        model_kwargs['torch_dtype'] = torch.float16
    return module.SentenceTransformer(
        model_name,
        revision=revision,
        local_files_only=local_only,
        model_kwargs=model_kwargs or None,
        device=device,
    )


def _encode_in_batches(
    model: _SentenceTransformer,
    texts: Sequence[str],
    batch_size: int,
) -> NDArray[np.float32]:
    """Encode sentence-aware token chunks and mean-pool each synopsis."""
    if not texts:
        dimension = model.get_embedding_dimension() or 0
        return np.empty((0, dimension), dtype=np.float32)
    sequence_length = model.max_seq_length
    if sequence_length is None or sequence_length < 3:
        tokenizer_max = getattr(model.tokenizer, 'model_max_length', None)
        sequence_length = min(tokenizer_max, 512) if isinstance(tokenizer_max, int) and tokenizer_max >= 3 else 512
    chunk_limit = max(sequence_length - 2, 1)
    chunks: list[str] = []
    owners: list[int] = []
    for owner, text in enumerate(texts):
        text_chunks = _chunk_text(model, text, chunk_limit)
        chunks.extend(text_chunks)
        owners.extend([owner] * len(text_chunks))
    dimension = model.get_embedding_dimension() or 0
    if not chunks:
        return np.zeros((len(texts), dimension), dtype=np.float32)
    order = sorted(range(len(chunks)), key=lambda index: len(chunks[index]))
    chunks = [chunks[index] for index in order]
    owners = [owners[index] for index in order]
    pooled = np.zeros((len(texts), dimension), dtype=np.float32)
    weights = np.zeros(len(texts), dtype=np.float32)
    total_chunks = len(chunks)
    for start in range(0, total_chunks, EMBEDDING_INPUT_WINDOW_SIZE):
        stop = min(start + EMBEDDING_INPUT_WINDOW_SIZE, total_chunks)
        batch_chunks = chunks[start:stop]
        encoded = model.encode(
            batch_chunks,
            batch_size=batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        for vector, chunk_text, owner in zip(
            np.asarray(encoded, dtype=np.float32), batch_chunks, owners[start:stop], strict=True
        ):
            chunk_weight = float(max(1, len(chunk_text.split())))
            pooled[owner] += chunk_weight * vector
            weights[owner] += chunk_weight
        if total_chunks > EMBEDDING_INPUT_WINDOW_SIZE:
            log.info('Encoded {:,}/{:,} synopsis chunks ({:.0f}%).', stop, total_chunks, 100.0 * stop / total_chunks)
    present = weights > 0.0
    pooled[present] /= weights[present, None]
    finite_rows = np.isfinite(pooled).all(axis=1)
    if not bool(np.all(finite_rows)):
        non_finite_count = int(np.count_nonzero(~finite_rows))
        log.warning('Zeroing {} non-finite pooled synopsis embeddings.', non_finite_count)
        pooled[~finite_rows] = np.float32(0.0)
        present &= finite_rows
    norms = np.linalg.norm(pooled[present], axis=1, keepdims=True)
    safe_norms = np.where((norms == 0.0) | ~np.isfinite(norms), np.float32(1.0), norms)
    pooled[present] /= safe_norms
    return pooled


def _chunk_text(model: _SentenceTransformer, text: str, chunk_limit: int) -> list[str]:
    """Split one synopsis into tokenizer-sized, sentence-aware chunks (fast-pathing short synopses)."""
    # Conservative word-count fast path: accounts for Japanese names/honorifics expanding to >1.5 tokens/word.
    if len(text.split()) <= max(1, int(chunk_limit * 0.45)):
        return [text] if text.strip() else []
    tokenizer = model.tokenizer
    sentences = tuple(part.strip() for part in _SENTENCE_SPLIT_REGEX.split(text) if part.strip())
    chunks: list[str] = []
    pending: list[int] = []
    for sentence in sentences:
        sentence_ids = tokenizer.encode(sentence, add_special_tokens=False, truncation=False)
        if len(sentence_ids) > chunk_limit:
            if pending:
                chunks.append(tokenizer.decode(pending, skip_special_tokens=True).strip())
                pending = []
            chunks.extend(
                tokenizer.decode(sentence_ids[start : start + chunk_limit], skip_special_tokens=True).strip()
                for start in range(0, len(sentence_ids), chunk_limit)
            )
            continue
        if pending and len(pending) + len(sentence_ids) > chunk_limit:
            chunks.append(tokenizer.decode(pending, skip_special_tokens=True).strip())
            pending = []
        pending.extend(sentence_ids)
    if pending:
        decoded = tokenizer.decode(pending, skip_special_tokens=True).strip()
        if decoded:
            chunks.append(decoded)
    return [chunk for chunk in chunks if chunk]
