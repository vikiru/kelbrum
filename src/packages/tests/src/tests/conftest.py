from pathlib import Path

import pytest

from config.manual_data import MANUAL_GENRE_THEME_CORRECTIONS_CSV_FILENAME


@pytest.fixture
def manual_theme_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide a curation row without relying on local catalogue data."""
    manual_dir = tmp_path / 'manual'
    manual_dir.mkdir()
    (manual_dir / MANUAL_GENRE_THEME_CORRECTIONS_CSV_FILENAME).write_text(
        'source id,manual_genres,manual_themes\n10,,Time Travel\n',
        encoding='utf-8',
    )
    monkeypatch.setenv('KELBRUM_DATA_DIR', str(tmp_path))
