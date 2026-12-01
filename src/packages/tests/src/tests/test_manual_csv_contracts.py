from pathlib import Path

from anime_catalogue.tag_assignment import TagAssignment, load_manual_tag_assignments
from graph.contracts import IdentityIntent, SameStoryIntent, TraversalMode
from graph.registry import load_manual_relationships
from normalization.metadata import OriginLanguage
from processing.origin_language_overrides import load_manual_origin_languages


def test_manual_tag_csv_loads_sample_row(tmp_path: Path) -> None:
    path = tmp_path / 'anime_manual_tags.csv'
    path.write_text('source id,tags\n999001,ninja\n', encoding='utf-8')

    assert load_manual_tag_assignments(path) == (TagAssignment((999001,), ('ninja',)),)


def test_manual_relationship_csv_loads_sample_row(tmp_path: Path) -> None:
    path = tmp_path / 'anime_relations.csv'
    path.write_text(
        'source_id,source_title,target_id,target_title,relation_type,'
        'same_story_intent,traversal_mode,identity_intent,provenance\n'
        '999001,Sample One,999002,Sample Two,Manual,franchise-only,endpoint-only,distinct,sample\n',
        encoding='utf-8',
    )

    (row,) = load_manual_relationships(path)
    assert (row.source_id, row.source_title) == (999001, 'Sample One')
    assert (row.target_id, row.target_title) == (999002, 'Sample Two')
    assert row.relation_type == 'Manual'
    assert row.same_story_intent is SameStoryIntent.FRANCHISE_ONLY
    assert row.traversal_mode is TraversalMode.ENDPOINT_ONLY
    assert row.identity_intent is IdentityIntent.DISTINCT
    assert row.provenance == 'sample'


def test_manual_origin_language_csv_loads_sample_row(tmp_path: Path) -> None:
    path = tmp_path / 'anime_manual_origin_language.csv'
    path.write_text('anime_id,language\n999001,Japanese\n', encoding='utf-8')

    assert load_manual_origin_languages(path)[999001] is OriginLanguage.JAPANESE
