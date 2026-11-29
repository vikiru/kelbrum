"""Route adapters for typed catalogue endpoints."""

from typing import Protocol


class CatalogueRoute(Protocol):
    """URL strategy for paginated catalogue and full-entry requests."""

    name: str

    def catalogue_url(self, base_url: str) -> str:
        """Build the paginated catalogue endpoint URL from a base URL."""
        ...

    def full_entry_url(self, base_url: str, anime_id: int) -> str:
        """Build the full-detail endpoint URL for an anime ID."""
        ...


class TenraiAnimeRoute:
    """Default Tenrai anime route."""

    name = 'tenrai-anime'

    def catalogue_url(self, base_url: str) -> str:
        """Return the Tenrai `/anime` catalogue endpoint URL."""
        return f'{base_url.rstrip("/")}/anime'

    def full_entry_url(self, base_url: str, anime_id: int) -> str:
        """Return the Tenrai `/anime/{id}/full` endpoint URL for a positive ID."""
        if anime_id <= 0:
            raise ValueError('anime_id must be positive')
        return f'{base_url.rstrip("/")}/anime/{anime_id}/full'
