"""Deterministic origin-language evidence derived from catalogue metadata."""

import re
from collections.abc import Mapping

import msgspec

from fetch.contracts import TenraiAnimeEntry
from normalization.metadata import OriginLanguage as OriginLanguage
from normalization.metadata import RelationMediaType


class OriginEvidence(msgspec.Struct, frozen=True):
    """One weighted language signal with its source field and observed value."""

    language: OriginLanguage
    source: str
    value: str
    weight: float


class OriginLanguageFeature(msgspec.Struct, frozen=True):
    """Inferred origin language with confidence and supporting signals."""

    language: OriginLanguage | None
    confidence: float
    evidence: tuple[OriginEvidence, ...]


# Hangul targets Korean; Hiragana and Katakana target Japanese.
_HANGUL = re.compile(r'[\uac00-\ud7af]')
_HIRAGANA = re.compile(r'[\u3040-\u309f]')
_KATAKANA = re.compile(r'[\u30a0-\u30ff]')


def infer_origin_language(
    entry: TenraiAnimeEntry,
    overrides: Mapping[int, OriginLanguage] | None = None,
) -> OriginLanguageFeature:
    """Infer origin language from explicit adaptation and textual signals."""
    override = (overrides or {}).get(entry.mal_id)
    if override is not None:
        override_evidence = OriginEvidence(override, 'manual_override', str(entry.mal_id), 1.5)
        return OriginLanguageFeature(override, 1.0, (override_evidence,))

    evidence = [*_relation_evidence(entry), *_script_evidence(entry.title)]
    return _summarize_evidence(evidence)


def _relation_evidence(entry: TenraiAnimeEntry) -> list[OriginEvidence]:
    evidence: list[OriginEvidence] = []
    for relation in entry.relations:
        for target in relation.entry:
            name = target.name or ''
            # Jikan sets target.type='manga' for all printed works (manga, manhwa, manhua, light novels),
            # so only treat 'manga' as Japanese when explicit media_type distinguishes it.
            explicit_media = (target.media_type or '').casefold()
            fallback_type = (target.type or '').casefold()
            if explicit_media == RelationMediaType.MANHWA or fallback_type == RelationMediaType.MANHWA:
                evidence.append(OriginEvidence(OriginLanguage.KOREAN, 'relation', name, 1.0))
            elif explicit_media == RelationMediaType.MANHUA or fallback_type == RelationMediaType.MANHUA:
                evidence.append(OriginEvidence(OriginLanguage.CHINESE, 'relation', name, 1.0))
            elif explicit_media == RelationMediaType.MANGA:
                evidence.append(OriginEvidence(OriginLanguage.JAPANESE, 'relation', name, 1.0))
    return evidence


def _script_evidence(title: str) -> list[OriginEvidence]:
    if _HANGUL.search(title):
        return [OriginEvidence(OriginLanguage.KOREAN, 'title_script', title, 0.5)]
    if _HIRAGANA.search(title) or _KATAKANA.search(title):
        return [OriginEvidence(OriginLanguage.JAPANESE, 'title_script', title, 0.5)]
    return []


def _summarize_evidence(evidence: list[OriginEvidence]) -> OriginLanguageFeature:
    """Select the strongest language evidence and convert it to confidence."""
    if not evidence:
        return OriginLanguageFeature(None, 0.0, ())

    totals: dict[OriginLanguage, float] = {}
    for item in evidence:
        totals[item.language] = totals.get(item.language, 0.0) + item.weight
    language = max(totals, key=lambda lang: (totals[lang], lang.value))
    total = totals[language]
    confidence = min(total / 1.5, 1.0)
    return OriginLanguageFeature(language, confidence, tuple(evidence))
