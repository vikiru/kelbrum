import { useMemo } from 'react';

import type { AnimeCardItem } from '@/entities/anime/model/anime-schema';
import type { SearchFilters } from '@/features/search/hooks/use-search-filters';
import type { SearchCatalogueItem } from '@/features/search/model/search-catalogue';
import type { SearchSort } from '@/features/search/model/search-types';

import { getIndexedFilterIds, intersectIds } from '@/features/search/lib/search-filter-index';

const TITLE_COLLATOR = new Intl.Collator('en-US');

interface SearchResultsOptions {
  catalogue: readonly SearchCatalogueItem[];
  indexedIds: readonly string[];
  query: string;
  filters: SearchFilters;
  sort: SearchSort;
}

export interface SearchResultSet {
  items: AnimeCardItem[];
  total: number;
}

export function useSearchResults(options: SearchResultsOptions): SearchResultSet {
  const { catalogue, indexedIds, query, filters, sort } = options;
  const catalogueById = useMemo(() => new Map(catalogue.map((item) => [item.malId, item])), [catalogue]);

  return useMemo(() => {
    const matchingIds = query.trim() ? new Set(indexedIds.map(Number)) : null;
    const filterIds = getIndexedFilterIds(
      filters.type,
      filters.rating,
      filters.demographic,
      filters.genres,
      filters.themes,
      filters.scoreRange,
      filters.yearRange,
      filters.episodeRange,
    );
    const candidateIds = matchingIds ? intersectIds(filterIds, matchingIds) : filterIds;

    const matchedItems: SearchCatalogueItem[] = [];
    for (const id of candidateIds) {
      const item = catalogueById.get(id);
      if (item !== undefined) {
        matchedItems.push(item);
      }
    }
    const results = matchedItems.toSorted((a, b) => compareAnime(a, b, sort));

    return { items: results, total: results.length };
  }, [catalogueById, filters, indexedIds, query, sort]);
}

function compareAnime(a: AnimeCardItem, b: AnimeCardItem, sort: SearchSort): number {
  const direction = sort.endsWith('asc') ? 1 : -1;
  if (sort.startsWith('title')) return direction * TITLE_COLLATOR.compare(a.title, b.title);
  if (sort.startsWith('year')) return compareNullableNumber(a.year, b.year, direction);
  return compareNullableNumber(a.score, b.score, direction);
}

function compareNullableNumber(a: number | null, b: number | null, direction: 1 | -1): number {
  if (a === null && b === null) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  return direction * (a - b);
}
