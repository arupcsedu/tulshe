"""Deterministic discovery inside an explicitly reviewed public source collection.

The question never becomes a URL or an outbound search request. Entries only
select already approved literal page URLs; text remains untrusted evidence.
"""
from dataclasses import dataclass
import re
from urllib.parse import urlsplit
from .engine import ResearchError, canonical_url

KIND = 'curated-primary-v1'
MAX_ENTRIES = 64
MAX_CLAIMS_PER_SOURCE = 3
MAX_CLAIM_CHARS = 800
STOP = frozenset('a an and are as at be been by can could describe did do does explain for from had has have how i in into is it its may of on or our should show than that the their them there these they this those to up us was were what when where which who why will with would you your'.split())

@dataclass(frozen=True)
class Entry:
    title: str
    url: str
    topics: tuple[str, ...]


def _text(value, maximum):
    return (isinstance(value, str) and 1 <= len(value) <= maximum and value.strip() == value
            and all(ord(c) >= 32 and ord(c) != 127 for c in value))


def words(text):
    values = re.findall(r'[^\W_]+', text.casefold(), flags=re.UNICODE)
    return {word[:-1] if len(word) > 4 and word.endswith('s') else word
            for word in values if len(word) > 1 and word not in STOP}


def parse_entries(rows, source_for):
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ENTRIES:
        raise ResearchError('SOURCE_POLICY', 'The reviewed collection requires one to64 literal page entries')
    result = []; seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'title', 'url', 'topics'} or not _text(row['title'], 160) or not _text(row['url'], 2048):
            raise ResearchError('SOURCE_POLICY', 'Each reviewed page requires bounded title, literal URL and topics')
        try:
            part = urlsplit(row['url'])
            if part.query or part.fragment or row['url'] in seen:
                raise ResearchError('SOURCE_POLICY', 'Reviewed literal pages cannot contain query, fragment or duplicates')
            source = source_for(row['url'])
            if canonical_url(row['url'], {source.policy.host}) != row['url']:
                raise ResearchError('SOURCE_POLICY', 'Reviewed page identity must already be canonical HTTPS')
        except ValueError as error:
            if isinstance(error, ResearchError):
                raise
            raise ResearchError('SOURCE_POLICY', 'Reviewed literal page URL is malformed') from None
        topics = row['topics']
        if not isinstance(topics, list) or not 1 <= len(topics) <= 16 or any(not _text(topic, 64) for topic in topics) or len(set(topics)) != len(topics):
            raise ResearchError('SOURCE_POLICY', 'Reviewed page topics must be distinct bounded text')
        if not words(row['title'] + ' ' + ' '.join(topics)):
            raise ResearchError('SOURCE_POLICY', 'Reviewed page discovery needs meaningful local topic terms')
        seen.add(row['url']); result.append(Entry(row['title'], row['url'], tuple(topics)))
    return tuple(result)


def candidates(entries, question):
    """Return only literal entries with a lexical topic match, in stable order."""
    query = words(question)
    ranked = []
    for position, entry in enumerate(entries):
        score = 2 * len(query & words(entry.title)) + len(query & words(' '.join(entry.topics)))
        if score:
            ranked.append((-score, position, {'url': entry.url, 'title': entry.title}))
    return [row for _, _, row in sorted(ranked, key=lambda item: item[:2])]


def excerpts(passage, question):
    """Rank bounded exact source sentences; this is relevance, not entailment."""
    query = words(question)
    if not query:
        return []
    ranked = []
    # Preserve source offsets. Claims are exact substrings, never normalized prose.
    spans = []; start = 0
    for boundary in re.finditer(r'(?<=[.!?])\s+', passage):
        spans.append((start, boundary.start())); start = boundary.end()
    spans.append((start, len(passage)))
    for offset, end in spans:
        text = passage[offset:end].strip()
        if len(text) < 20:
            continue
        common = query & words(text)
        if not common:
            continue
        if len(text) > MAX_CLAIM_CHARS:
            hit = next((m.start() for m in re.finditer(r'[^\W_]+', text, flags=re.UNICODE) if words(m.group(0)) & query), 0)
            start = max(0, min(hit - 120, len(text) - MAX_CLAIM_CHARS))
            text = text[start:start + MAX_CLAIM_CHARS].strip()
        # Measurement-bearing relevant sentences rank ahead of generic mentions.
        measurement = bool(re.search(r'\d(?:[\d.,–− -]*\d)?\s*(?:km|kilomet|mile|percent|%|°|metre|meter|year|billion|million)', text, re.I))
        score = len(common) * 4 + min(3, len(re.findall(r'\d+', text))) + 2 * measurement
        ranked.append((-score, offset, text))
    selected = sorted(ranked, key=lambda item: item[:2])[:MAX_CLAIMS_PER_SOURCE]
    # Read in original source order once relevance selection is done.
    seen = set(); result = []
    for _, _, text in sorted(selected, key=lambda item: item[1]):
        if text not in seen:
            seen.add(text); result.append(text)
    return result
