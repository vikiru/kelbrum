import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from export.contracts import RecommendationChunkManifest
from export.manifest import validate_recommendation_manifest
from features.blocks import FeatureBundle
from features.config import FeatureConfig
from fetch.contracts import TenraiAnimeEntry
from fetch.filters import CatalogueFilters
from pipeline.contracts import CatalogueProfilePaths, PipelineRunRequest
from pipeline.plan import PipelinePlan
from pipeline.recommendation_chunks import RecommendationChunkRequest, write_recommendation_chunks
from pipeline.relationship_cache import CachedRelationshipGraph
from pipeline.run import _processed_cache_matches, run_catalogue_pipeline
from processing.build import canonical_frame
from processing.canonicalize import canonicalize
from processing.eligibility import EligibilityPolicy
from recommender.contracts import RecommendationConfig, RecommendationItem
from recommender.inputs import RecommenderInputs
from recommender.pipeline import Recommender
from recommender.plan import RecommenderPlan
from recommender.synopsis_path import SynopsisPathIndex
from recommender.union import RetrievalPath
from storage.json_io import read_json, write_json
from storage.msgpack_io import read_msgpack


class FakePipelineClient:
    def __init__(self, entries: Sequence[TenraiAnimeEntry]) -> None:
        self.entries = list(entries)

    @property
    def route_name(self) -> str:
        return 'fixture'

    def catalogue(
        self,
        *,
        filters: CatalogueFilters,
        checkpoint_path: Path,
        entries_path: Path,
        overwrite: bool,
    ) -> list[TenraiAnimeEntry]:
        del filters, checkpoint_path, overwrite
        write_json(entries_path, self.entries)
        return self.entries

    def enrich(
        self,
        anime_ids: Sequence[int],
        output_path: Path,
        *,
        overwrite: bool,
        profile: str | None,
    ) -> Sequence[TenraiAnimeEntry]:
        del overwrite
        write_json(output_path, self.entries)
        requested_ids = tuple(sorted(anime_ids))
        digest = hashlib.sha256(output_path.read_bytes()).hexdigest()
        manifest_path = output_path.with_name(f'{output_path.stem}.manifest.json')
        manifest_path.write_text(
            json.dumps(
                {
                    'schema_version': 'tenrai-full-v3',
                    'route': self.route_name,
                    'profile': profile or '-',
                    'requested_ids': requested_ids,
                    'requested_count': len(requested_ids),
                    'covered_ids': requested_ids,
                    'record_count': len(self.entries),
                    'complete': True,
                    'artifact_sha256': digest,
                }
            ),
            encoding='utf-8',
        )
        return self.entries


def _entry(anime_id: int, title: str) -> TenraiAnimeEntry:
    return TenraiAnimeEntry(
        mal_id=anime_id,
        title=title,
        type='TV',
        rating='PG',
        episodes=12,
        duration='24 min per ep',
        year=2024,
        status='Finished Airing',
        score=8.0,
        synopsis=f'{title} is a quiet forest adventure.',
        genres=[],
        themes=[],
        demographics=[],
    )


@pytest.mark.parametrize('cache_damage', [None, 'invalid-file', 'invalid-tags'])
def test_small_pipeline_runs_from_fake_client_to_temporary_export(tmp_path: Path, *, cache_damage: str | None) -> None:
    entries = (_entry(1, 'One'), _entry(2, 'Two'))
    source_dir = tmp_path / 'source'
    output_dir = tmp_path / 'output'
    frontend_dir = tmp_path / 'frontend'
    source_dir.mkdir()
    client = FakePipelineClient(entries)
    paths = CatalogueProfilePaths(
        snapshot=source_dir / 'snapshot.json',
        checkpoint=source_dir / 'checkpoint.json',
        full_artifact=source_dir / 'full.json',
        filters=CatalogueFilters.all_anime(),
    )

    request = PipelineRunRequest(
        client=client,
        profile='fixture',
        profile_paths=paths,
        pipeline_plan=PipelinePlan(feature_config=FeatureConfig(synopsis_min_df=1, synopsis_max_df=1.0)),
        recommendation_config=RecommendationConfig(limit=1),
        output_dir=output_dir,
        frontend_output_dir=frontend_dir,
        embedding_cache=None,
        relationship_graph_path=tmp_path / 'relationship-graph.json',
        recommendation_path=tmp_path / 'recommendations',
        processing_policy=EligibilityPolicy(require_primary_image=False),
        recommendation_batch_size=50,
    )
    run = run_catalogue_pipeline(request)

    assert run.features.block('synopsis-bm25') is None
    synopsis_index = run.recommender._retrieval.synopsis
    assert isinstance(synopsis_index, SynopsisPathIndex)
    assert RetrievalPath.BM25 in synopsis_index.fitted_paths
    assert RetrievalPath.BM25 not in run.recommender._retrieval._enabled_paths
    assert run.manifest.anime_count == 2
    assert tuple(run.features.anime_ids.tolist()) == (1, 2)
    assert (output_dir / 'canonical.parquet').is_file()
    assert (frontend_dir / 'artifact-manifest.json').is_file()
    assert (tmp_path / 'relationship-graph.json').is_file()
    first_manifest = read_json(frontend_dir / 'artifact-manifest.json', dict[str, object])
    first_graph = read_msgpack(tmp_path / 'relationship-graph.json', CachedRelationshipGraph)
    first_chunks = read_json(tmp_path / 'recommendations' / 'chunk-0000.json', dict[str, list[int]])
    first_chunk_bytes = (tmp_path / 'recommendations' / 'chunk-0000.json').read_bytes()
    assert set(first_chunks) == {'1', '2'}
    files = first_manifest['files']
    assert isinstance(files, list)
    manifest_files = {item['path'] for item in files if isinstance(item, dict) and isinstance(item.get('path'), str)}
    assert {'homepage.json', 'top-100.json'} <= manifest_files

    canonical_path = output_dir / 'canonical.parquet'
    if cache_damage == 'invalid-file':
        canonical_path.write_bytes(b'corrupt parquet')
    elif cache_damage == 'invalid-tags':
        pl.read_parquet(canonical_path).with_columns(pl.lit('action').alias('manual_tags')).write_parquet(
            canonical_path
        )

    run_again = run_catalogue_pipeline(request)

    assert canonical_path.read_bytes().startswith(b'PAR1')
    assert pl.read_parquet_schema(canonical_path)['manual_tags'] == pl.List(pl.String)

    assert run_again.manifest.anime_count == run.manifest.anime_count
    assert run_again.manifest.feature_block_names == run.manifest.feature_block_names
    assert run_again.manifest.schema_version == run.manifest.schema_version
    assert (
        read_json(frontend_dir / 'artifact-manifest.json', dict[str, object])['build_identity']
        == first_manifest['build_identity']
    )
    assert (
        read_msgpack(tmp_path / 'relationship-graph.json', CachedRelationshipGraph).build_identity
        == first_graph.build_identity
    )
    assert (tmp_path / 'recommendations' / 'chunk-0000.json').read_bytes() == first_chunk_bytes


def test_corrupt_processing_audit_is_treated_as_a_cache_miss(tmp_path: Path) -> None:
    source_path = tmp_path / 'snapshot.json'
    audit_path = tmp_path / 'processing-audit.json'
    write_json(source_path, ())
    audit_path.write_text('{corrupt', encoding='utf-8')

    assert not _processed_cache_matches(audit_path, source_path, EligibilityPolicy())


def test_recommendation_export_rebuilds_only_the_damaged_chunk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = tuple(range(1, 52))
    records = tuple(canonicalize(_entry(anime_id, f'Anime {anime_id}')) for anime_id in ids)
    bundle = FeatureBundle(np.asarray(ids, dtype=np.int64), ())
    recommender = Recommender(
        RecommenderInputs(canonical_frame(records), bundle),
        RecommenderPlan(retrieval_paths=(), scoring_paths=()),
    )
    ranked_batches: list[tuple[int, ...]] = []

    def rank(source_ids: Sequence[int], *, limit: int) -> dict[int, tuple[RecommendationItem, ...]]:
        assert limit == 1
        ranked_batches.append(tuple(source_ids))
        return {source_id: (RecommendationItem(2 if source_id == 1 else 1, 0.5, ()),) for source_id in source_ids}

    monkeypatch.setattr(recommender, 'recommend_batch', rank)
    request = RecommendationChunkRequest(tmp_path, RecommendationConfig(limit=1), batch_size=50)
    write_recommendation_chunks(recommender, records, request)
    assert ranked_batches == [ids[:50], ids[50:]]
    (tmp_path / 'chunk-0001.json').write_bytes(b'damaged')
    ranked_batches.clear()

    write_recommendation_chunks(recommender, records, request)

    assert ranked_batches == [ids[50:]]
    manifest = read_json(tmp_path / 'manifest.json', RecommendationChunkManifest)
    validate_recommendation_manifest(manifest, ids, tmp_path)
