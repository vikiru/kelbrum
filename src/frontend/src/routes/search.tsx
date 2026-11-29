import { createFileRoute } from '@tanstack/react-router';

import { loadFilterIndex } from '@/features/search/lib/search-filter-index';
import {
  getSearchCatalogueQueryOptions,
  getSearchFilterOptionsQueryOptions,
} from '@/features/search/model/search-catalogue';
import { SearchScreen } from '@/pages/search/SearchPage';

export const Route = createFileRoute('/search')({
  loader: async ({ context }) => {
    if (typeof window === 'undefined') return;
    await Promise.all([
      loadFilterIndex(),
      context.queryClient.ensureQueryData(getSearchCatalogueQueryOptions()),
      context.queryClient.ensureQueryData(getSearchFilterOptionsQueryOptions()),
    ]);
  },
  component: SearchScreen,
  head: () => ({
    meta: [
      { title: 'Search Anime | Kelbrum' },
      {
        name: 'description',
        content: 'Search by title or browse the catalogue using filters to find something you want to watch.',
      },
      { name: 'robots', content: 'noindex, follow' },
    ],
  }),
});
