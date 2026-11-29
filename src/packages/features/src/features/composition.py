"""Composable feature-stage definitions for aligned feature assembly."""

from collections.abc import Callable, Iterable

import msgspec
import numpy as np
import polars as pl

from features.blocks import FeatureBlock
from features.categorical_blocks import CategoricalProperty, build_categorical_blocks
from features.config import FeatureConfig
from features.tags import TagAssignment
from features.text_blocks import build_text_blocks

# Matrix row i must correspond to anime_ids[i] in every returned block.
FeatureStageBuilder = Callable[[pl.DataFrame, np.ndarray, FeatureConfig], tuple[FeatureBlock, ...]]


class FeatureStage(msgspec.Struct, frozen=True):
    """One independently replaceable feature-building stage."""

    name: str
    required_columns: frozenset[str]
    builder: FeatureStageBuilder

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError('feature stage name cannot be empty')

    def build(self, frame: pl.DataFrame, anime_ids: np.ndarray, config: FeatureConfig) -> tuple[FeatureBlock, ...]:
        """Build this stage's row-aligned feature blocks."""
        return self.builder(frame, anime_ids, config)


class FeatureAssemblyPlan(msgspec.Struct, frozen=True):
    """Declare the ordered feature stages used to build one feature bundle."""

    stages: tuple[FeatureStage, ...]

    def __post_init__(self) -> None:
        names = tuple(stage.name for stage in self.stages)
        if len(names) != len(set(names)):
            raise ValueError('feature stage names must be unique')

    @classmethod
    def defaults(
        cls,
        *,
        tag_assignments: Iterable[TagAssignment] | None,
        synopsis_embedding_matrix: np.ndarray | None,
        categorical_properties: Iterable[CategoricalProperty] | None = None,
        include_studios: bool = False,
    ) -> 'FeatureAssemblyPlan':
        """Create the production stage order from optional feature inputs."""
        return cls(
            default_feature_stages(
                tag_assignments=tag_assignments,
                synopsis_embedding_matrix=synopsis_embedding_matrix,
                categorical_properties=categorical_properties,
                include_studios=include_studios,
            )
        )


def default_feature_stages(
    *,
    tag_assignments: Iterable[TagAssignment] | None,
    synopsis_embedding_matrix: np.ndarray | None,
    categorical_properties: Iterable[CategoricalProperty] | None = None,
    include_studios: bool = False,
) -> tuple[FeatureStage, ...]:
    """Return the default stages in their stable production order."""
    properties = tuple(categorical_properties) if categorical_properties is not None else None
    categorical_required = (
        frozenset(prop.source_column for prop in properties if prop.source_column is not None)
        if properties is not None
        else frozenset({'genres', 'themes', 'studios'} if include_studios else {'genres', 'themes'})
    )
    return (
        FeatureStage(
            'categorical',
            categorical_required,
            lambda frame, anime_ids, config: build_categorical_blocks(
                frame,
                anime_ids,
                include_studios=config.include_studios,
                tag_assignments=tag_assignments,
                properties=properties,
            ),
        ),
        FeatureStage(
            'text',
            frozenset({'synopsis_features'}),
            lambda frame, anime_ids, config: build_text_blocks(
                frame['synopsis_features'].to_list(),
                anime_ids,
                config=config,
                synopsis_embedding_matrix=synopsis_embedding_matrix,
            ),
        ),
    )
