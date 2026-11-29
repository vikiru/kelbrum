import { useMemo } from 'react';

import { fisherYatesShuffle } from '@/shared/lib/fisher-yates-shuffle';

export function useRandomRecommendations<T>(items: readonly T[] | undefined, limit: number): T[] {
  return useMemo(() => {
    const availableItems = items ?? [];
    if (availableItems.length <= limit) {
      return availableItems.slice(0, limit);
    }
    return fisherYatesShuffle(availableItems).slice(0, limit);
  }, [items, limit]);
}
