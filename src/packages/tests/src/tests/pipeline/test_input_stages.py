from collections.abc import Sequence
from pathlib import Path

import pytest

from fetch.contracts import TenraiAnimeEntry, TenraiListResponse
from fetch.enrichment import enrich_entries
from fetch.filters import CatalogueFilters
from fetch.updates import update_anime_records
from pipeline.__main__ import _catalogue_profile
from pipeline.input_stages import load_or_enrich, load_or_fetch
from storage.json_io import read_json, write_json


class FakeCatalogueClient:
    route_name = 'fixture-route'
    catalogue_url = 'https://test.example/catalogue'

    def __init__(self, entries: list[TenraiAnimeEntry]) -> None:
        self.entries = entries
        self.catalogue_calls: list[tuple[Path, Path]] = []
        self.enrich_calls: list[tuple[tuple[int, ...], Path]] = []

    def full_entry(self, anime_id: int) -> TenraiAnimeEntry:
        return next(entry for entry in self.entries if entry.mal_id == anime_id)

    def catalogue_page(self, page: int, *, filters: CatalogueFilters) -> TenraiListResponse[TenraiAnimeEntry]:
        raise AssertionError(f'Targeted update should never request page {page} with filters {filters}')

    def wait(self) -> None:
        pass

    def catalogue(
        self,
        *,
        filters: CatalogueFilters,
        checkpoint_path: Path,
        entries_path: Path,
        overwrite: bool,
    ) -> list[TenraiAnimeEntry]:
        del filters, overwrite
        self.catalogue_calls.append((checkpoint_path, entries_path))
        write_json(entries_path, self.entries)
        return self.entries

    def enrich(
        self,
        anime_ids: Sequence[int],
        output_path: Path,
        *,
        overwrite: bool,
        profile: str | None,
    ) -> tuple[TenraiAnimeEntry, ...]:
        assert overwrite == output_path.exists()
        self.enrich_calls.append((tuple(anime_ids), output_path))
        return enrich_entries(self, anime_ids, output_path, overwrite=overwrite, profile=profile)


def test_input_workflow_uses_only_explicit_temporary_paths(tmp_path: Path) -> None:
    entries = [TenraiAnimeEntry(mal_id=20, title='Example')]
    client = FakeCatalogueClient(entries)
    snapshot = tmp_path / 'snapshot.json'
    checkpoint = tmp_path / 'checkpoint.json'
    full_artifact = tmp_path / 'full.json'

    fetched = load_or_fetch(client, snapshot, checkpoint, CatalogueFilters.all_anime(), overwrite=False)
    enriched = load_or_enrich(client, fetched, full_artifact, overwrite=False, profile='fixture')

    assert enriched == entries
    assert client.catalogue_calls == [(checkpoint, snapshot)]
    assert client.enrich_calls == [((20,), full_artifact)]
    assert set(tmp_path.iterdir()) == {snapshot, full_artifact, tmp_path / 'full.manifest.json'}


@pytest.mark.parametrize('existing_full_ids', [(), (1,), (1, 2)], ids=['missing', 'partial', 'complete'])
def test_targeted_update_resolves_enrichment_coverage(tmp_path: Path, existing_full_ids: tuple[int, ...]) -> None:
    records = [TenraiAnimeEntry(mal_id=i, title=f'Anime {i}', synopsis='A forest adventure.') for i in (1, 2, 3)]
    client = FakeCatalogueClient(records)
    snapshot = tmp_path / 'snapshot.json'
    full_artifact = tmp_path / 'full.json'
    manifest = tmp_path / 'full.manifest.json'
    write_json(snapshot, records[:2])
    if existing_full_ids:
        write_json(full_artifact, [entry for entry in records if entry.mal_id in existing_full_ids])

    profile = _catalogue_profile('default')
    update_anime_records(
        client,
        [3],
        snapshot_path=snapshot,
        full_artifact_path=full_artifact,
        profile_name=profile.name,
    )

    assert manifest.is_file() == (existing_full_ids == (1, 2))
    updated_snapshot = read_json(snapshot, list[TenraiAnimeEntry])
    assert updated_snapshot == records
    for _ in range(2):
        assert load_or_enrich(client, updated_snapshot, full_artifact, overwrite=False, profile='default') == records
    expected_calls: list[tuple[tuple[int, ...], Path]] = (
        [] if existing_full_ids == (1, 2) else [((1, 2, 3), full_artifact)]
    )
    assert client.enrich_calls == expected_calls
