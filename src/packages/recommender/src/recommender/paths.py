"""Independent retrieval paths used as inputs to the evidence-preserving Union."""

from recommender.affinity_path import AffinityPathIndex as AffinityPathIndex
from recommender.categorical_path import CategoricalPathIndex as CategoricalPathIndex
from recommender.synopsis_path import (
    MAX_FULL_MATRIX_SCORE_BYTES as MAX_FULL_MATRIX_SCORE_BYTES,
)
from recommender.synopsis_path import (
    SynopsisPathIndex as SynopsisPathIndex,
)
from recommender.synopsis_path import (
    build_synopsis_path_index as build_synopsis_path_index,
)
from recommender.union import RetrievalPath as RetrievalPath
