"""HTTP transport for the Tenrai API."""

import time
from collections.abc import Mapping

import msgspec
import niquests

from config import Settings, bind_logger
from fetch.contracts import TenraiAnimeEntry, TenraiListResponse, TenraiObjectResponse
from fetch.filters import CatalogueFilters
from fetch.routes import CatalogueRoute, TenraiAnimeRoute

HTTP_OK = 200
#: HTTP status codes eligible for automatic retry with backoff.
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
RATE_LIMIT_STATUS = 429
#: Upper bound in seconds for exponential and Retry-After backoff delays.
MAX_BACKOFF_SECONDS = 30.0


class FetchError(RuntimeError):
    """Raised when Tenrai acquisition fails."""


def decode_catalogue(payload: bytes) -> TenraiListResponse[TenraiAnimeEntry]:
    """Decode one Tenrai catalogue response and fail on malformed fields."""
    return msgspec.json.decode(payload, type=TenraiListResponse[TenraiAnimeEntry])


class RequestPacer:
    """Keep requests at or below a configured rate."""

    def __init__(self, requests_per_second: float) -> None:
        """Initialize the pacer with a positive requests-per-second limit."""
        if requests_per_second <= 0:
            raise ValueError('requests_per_second must be positive')
        self._interval = 1.0 / requests_per_second
        self._last_request: float | None = None

    def wait(self) -> None:
        """Sleep if needed so consecutive requests honor the configured rate."""
        now = time.monotonic()
        if self._last_request is not None:
            elapsed = now - self._last_request
            if elapsed < self._interval:
                time.sleep(self._interval - elapsed)
        self._last_request = time.monotonic()

    def record_activity(self) -> None:
        """Record request/retry activity so the next paced call respects the configured RPS."""
        self._last_request = time.monotonic()


def retry_delay(status_code: int, attempt: int, retry_after: str | None) -> float:
    """Return server guidance when valid, otherwise bounded exponential backoff."""
    if status_code == RATE_LIMIT_STATUS and retry_after and retry_after.isdigit():
        return min(max(1.0, float(retry_after)), MAX_BACKOFF_SECONDS)
    return min(2**attempt, MAX_BACKOFF_SECONDS)


def pause(seconds: float) -> None:
    """Pause between requests."""
    time.sleep(seconds)


class TenraiTransport:
    """Perform typed Tenrai requests without checkpoint or file concerns."""

    def __init__(self, settings: Settings, route: CatalogueRoute | None = None) -> None:
        """Initialize the HTTP session, route adapter, and request pacer."""
        self._settings = settings
        self._route = route or TenraiAnimeRoute()
        self._session = niquests.Session()
        self._pacer = RequestPacer(settings.requests_per_second)
        self._log = bind_logger(package='fetch', stage='http')

    def close(self) -> None:
        """Close the underlying HTTP session."""
        self._session.close()

    @property
    def route_name(self) -> str:
        """Return the stable route identity used for resumable artifacts."""
        return self._route.name

    @property
    def catalogue_url(self) -> str:
        """Return the route's catalogue endpoint for provenance metadata."""
        return self._route.catalogue_url(self._settings.tenrai_base_url)

    def _get_with_retries(
        self,
        url: str,
        *,
        target: str,
        params: Mapping[str, str | list[str] | None] | None = None,
    ) -> bytes:
        """Execute a GET request with retries on transient HTTP and transport failures."""
        for attempt in range(self._settings.max_retries + 1):
            if attempt == 0:
                self._pacer.wait()
            started = time.monotonic()
            try:
                if params is None:
                    response = self._session.get(url, timeout=self._settings.timeout_seconds)
                else:
                    response = self._session.get(url, params=params, timeout=self._settings.timeout_seconds)
            except (niquests.RequestException, TimeoutError) as error:
                if attempt == self._settings.max_retries:
                    self._log.error('Tenrai request failed for {} after {} retries: {}', target, attempt, error)
                    raise FetchError(f'Tenrai request failed for {target}: {error}') from error
                delay = retry_delay(0, attempt, None)
                self._log.warning('Retrying {} after transport error ({}) in {:.1f}s.', target, error, delay)
                pause(delay)
                self._pacer.record_activity()
                continue

            elapsed_ms = (time.monotonic() - started) * 1_000.0
            status_code = response.status_code
            self._log.debug('GET {} -> HTTP {} ({:.1f}ms)', target, status_code, elapsed_ms)
            if status_code is None:
                self._log.error('Tenrai response had no status for {}', target)
                raise FetchError(f'Tenrai response had no status for {target}')
            if status_code == HTTP_OK:
                if response.content is None:
                    self._log.error('Tenrai response had no content for {}', target)
                    raise FetchError(f'Tenrai response had no content for {target}')
                return response.content
            if status_code not in RETRYABLE_STATUSES or attempt == self._settings.max_retries:
                self._log.error('Tenrai request failed with HTTP {} for {}', status_code, target)
                raise FetchError(f'Tenrai request failed with HTTP {status_code} for {target}')
            retry_after = response.headers.get('Retry-After')
            delay = retry_delay(status_code, attempt, retry_after)
            self._log.warning('Retrying {} after HTTP {} in {:.1f}s.', target, status_code, delay)
            pause(delay)
            self._pacer.record_activity()
        raise FetchError(f'Tenrai request exhausted retries for {target}')

    def catalogue_page(self, page: int, *, filters: CatalogueFilters) -> TenraiListResponse[TenraiAnimeEntry]:
        """Fetch and decode one filtered catalogue page."""
        url = self._route.catalogue_url(self._settings.tenrai_base_url)
        content = self._get_with_retries(url, params=filters.as_params(page), target=f'page {page}')
        try:
            return decode_catalogue(content)
        except (msgspec.DecodeError, msgspec.ValidationError) as error:
            raise FetchError(f'Tenrai catalogue response had invalid data on page {page}') from error

    def full_entry(self, anime_id: int) -> TenraiAnimeEntry:
        """Fetch and decode one complete anime record."""
        url = self._route.full_entry_url(self._settings.tenrai_base_url, anime_id)
        content = self._get_with_retries(url, target=f'anime {anime_id}')
        try:
            envelope = msgspec.json.decode(content, type=TenraiObjectResponse[TenraiAnimeEntry])
        except (msgspec.DecodeError, msgspec.ValidationError) as error:
            raise FetchError(f'Tenrai full response had invalid data for anime {anime_id}') from error
        return envelope.data

    def wait(self) -> None:
        """No-op: request pacing is enforced automatically inside _get_with_retries."""
