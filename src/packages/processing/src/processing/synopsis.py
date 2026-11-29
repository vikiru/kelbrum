"""Separate display synopsis text from conservative feature text."""

import re

_URL = re.compile(r'https?://\S+', re.IGNORECASE)
_SOURCE_LINE = re.compile(r'(?i)^(?:source|read more|watch(?: it)?|official site)\s*:\s*.*$')
_WIKIPEDIA_LINE = re.compile(
    r'(?i)^(?:this article|the plot|plot summary)\s+(?:is|was)\s+(?:from|based on)\s+wikipedia.*$'
)
SOURCE_CITATION_PATTERN = (
    r'(?i)\s+source\s*:\s*(?:\(?\s*)?(?:ann\b|official\s+website\b|myanimelist\b|mal\s+rewrite\b|'
    r'https?://\S+|[\w.-]+\.(?:org|com|net|jp)\b)[^\n]*\s*$'
)
_SOURCE_CITATION = re.compile(SOURCE_CITATION_PATTERN)
ATTRIBUTION_PATTERN = (
    r'(?:'
    r'(?i:\[writt?en by [^\]]+\])'
    r'|(?i:\(writt?en by [^)]+\))'
    r'|(?i:\((?:source|translated by)\s*:[^)]*\))'
    r'|(?i:\[(?:source|translated by)\s*:[^]]*\])'
    r')'
    r'(?:\s*(?:About\s+[A-Z]|(?i:Note\s*(?:that|the|:)|Based on|\*Based on|'
    r'Project by|Double feature|Aired along side))[^\n]*$)?'
)
_ATTRIBUTION = re.compile(ATTRIBUTION_PATTERN)
_WHITESPACE = re.compile(r'\s+')


def feature_synopsis(value: str | None) -> str | None:
    """Remove known metadata and promotional boilerplate from model input only."""
    if not value:
        return None
    narrative_lines = []
    for line in value.splitlines():
        cleaned = _ATTRIBUTION.sub('', line)
        cleaned = _SOURCE_CITATION.sub('', cleaned)
        cleaned = _URL.sub('', cleaned).strip()
        if not cleaned or _SOURCE_LINE.match(cleaned) or _WIKIPEDIA_LINE.match(cleaned):
            continue
        narrative_lines.append(cleaned)
    synopsis = _WHITESPACE.sub(' ', ' '.join(narrative_lines)).strip()
    return synopsis or None
