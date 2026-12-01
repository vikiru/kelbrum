"""Explicit embedding model acquisition for the production feature cache."""

import argparse
from collections.abc import Sequence
from pathlib import Path

from config import Settings, bind_logger, huggingface_model_path, setup_logging
from features.constants import (
    DEFAULT_EMBEDDING_MODEL,
    EMBEDDING_MODEL_ALIASES,
    resolve_embedding_model_id,
)


def _validate_model_directory(path: Path) -> Path:
    required_files = ('config.json', 'modules.json', 'tokenizer.json')
    weight_files = ('model.safetensors', 'pytorch_model.bin')
    missing = [name for name in required_files if not (path / name).is_file()]
    if not any((path / name).is_file() for name in weight_files):
        missing.append('model.safetensors or pytorch_model.bin')
    if missing:
        raise RuntimeError(f'Embedding model is incomplete at {path}: missing {", ".join(missing)}')
    return path


def download_embedding_model(
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    destination: Path | None = None,
) -> Path:
    """Download a known alias or custom HF embedding model into the shared cache."""
    try:
        from huggingface_hub import snapshot_download  # noqa: PLC0415
    except ModuleNotFoundError as error:
        if error.name != 'huggingface_hub':
            raise
        raise RuntimeError('Install the features embeddings extra to download embedding models.') from error

    resolved_id = resolve_embedding_model_id(model_name)
    target = destination or huggingface_model_path(resolved_id)
    downloaded = snapshot_download(
        repo_id=resolved_id,
        local_dir=target,
        allow_patterns=['*.json', '*.safetensors', '*.bin', '*.txt', '*.model'],
    )
    return _validate_model_directory(Path(downloaded))


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for explicit embedding model acquisition."""
    aliases = ', '.join(alias.value for alias in EMBEDDING_MODEL_ALIASES)
    parser = argparse.ArgumentParser(
        prog='python -m features.model_download',
        description=__doc__,
    )
    parser.add_argument(
        '--model',
        type=str,
        default=DEFAULT_EMBEDDING_MODEL,
        help=(f'Known model alias ({aliases}) or custom Hugging Face repo ID (default: {DEFAULT_EMBEDDING_MODEL}).'),
    )
    parser.add_argument(
        '--destination',
        type=Path,
        default=None,
        help='Optional target directory; defaults to the managed Hugging Face model cache path.',
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Provide the root task entrypoint for explicit model acquisition."""
    args = build_parser().parse_args(argv)
    setup_logging(level=Settings().log_level)
    log = bind_logger(package='features', stage='model-download')
    try:
        path = download_embedding_model(model_name=args.model, destination=args.destination)
    except (OSError, RuntimeError, ValueError):
        log.exception('Embedding model download failed.')
        return 1
    log.info('Embedding model available at {}', path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
