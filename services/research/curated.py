"""Deterministic discovery inside an explicitly reviewed public source collection.

The question never becomes a URL or an outbound search request. Entries only
select already approved literal page URLs; text remains untrusted evidence.
"""
from dataclasses import dataclass
import re
from urllib.parse import urlsplit
from .engine import ResearchError, canonical_url
from .source_focus import focus_ids

KIND = 'curated-primary-v1'
MAX_ENTRIES = 64
MAX_CLAIMS_PER_SOURCE = 8
MAX_CLAIM_CHARS = 640
STOP = frozenset('a an and are as at be been by can could describe did do does explain for from had has have how i in into is it its may of on or our should show than that the their them there these they this those to up us was were what when where which who why will with would you your'.split())
# Instructions describe the requested answer, not the subject to retrieve.
# In particular, question "Give ..." must not match a title containing "Gives".
QUERY_FRAMING = ('according using use please provide source captured article page facts keep preserve '
                 'explain describe compare distinguish state say approximately give concise explanation citation approved')
# A requested quantitative facet need not occur literally in the source: a
# source can express "numerical precision" with a measured value and +/- error.
# Keep this intent before intersecting query terms with source vocabulary.
_NUMERIC_QUESTION = re.compile(
    r'\b(?:numeric(?:al)?|quantitative|values?|rates?|measurements?|precision|'
    r'uncertaint(?:y|ies)|errors?|percent(?:age)?s?)\b', re.I)
_NUMERIC_FRAMING = ('numeric numerical quantitative value rate measurement precision '
                    'uncertainty error percent percentage method historical current knowledge')
_NUMBER = r'(?<![\w.])[+-]?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?'
# Conventional physical/statistical units, not arbitrary words after a number.
# A calendar year, page number or figure number alone is not a measurement.
_UNIT = (r'(?:kilomet(?:er|re)s?|met(?:er|re)s?|centimet(?:er|re)s?|millimet(?:er|re)s?|'
         r'parsecs?|kiloparsecs?|megaparsecs?|light[- ]years?|seconds?|milliseconds?|'
         r'microseconds?|nanoseconds?|minutes?|hours?|days?|hertz|kilohertz|megahertz|'
         r'gigahertz|kelvins?|degrees?(?:\s+(?:celsius|fahrenheit))?|'
         r'kilograms?|grams?|milligrams?|lit(?:er|re)s?|millilit(?:er|re)s?|'
         r'volts?|millivolts?|watts?|kilowatts?|joules?|pascals?|bars?|'
         r'ohms?|amperes?|teslas?|gauss|units?|percent(?:age)?|%|'
         r'GHz|MHz|kHz|Hz|km|cm|mm|nm|Mpc|kpc|pc|mV|kW|kPa|Pa|'
         r'mL|kg|mg|ms|ns|[µμ]s|[µμ]m|°[CFK]|[msgLKVWJA])')
_QUANTITY = re.compile(_NUMBER + r'\s*(?:(?:million|billion|thousand)\s+)?'
                       + _UNIT + r'(?![\w])', re.I)
_PRECISION = re.compile(r'(?:\b(?:uncertaint\w*|errors?|precision)\b|±|\+/-)', re.I)
_METHOD = re.compile(r'\b(?:measur\w*|methods?|calibrat\w*|estimat\w*|calculat\w*|observ\w*)\b', re.I)
MAX_NUMERIC_BUNDLES = 2
MAX_DISTANCE_BUNDLES = 2
_DISTANCE_REQUEST = re.compile(r'\b(?:distances?|how far|how distant|distance ranges?|sample ranges?)\b', re.I)
_CADENCE_REQUEST = re.compile(r'\b(?:cadence|intervals?|how often|sampling frequenc\w*|sampling rates?|repeated positions?)\b', re.I)
_DIRECTION_REQUEST = re.compile(r'\b(?:direction\w*|shorter|longer|faster|slower|higher|lower|earlier|later)\b', re.I)
_DISTANCE_QUANTITY = re.compile(_NUMBER + r'\s*(?:(?:million|billion|thousand)\s+)?'
    r'(?:light[- ]years?|parsecs?|kiloparsecs?|megaparsecs?|astronomical units?|AU|'
    r'kilomet(?:er|re)s?|met(?:er|re)s?|centimet(?:er|re)s?|millimet(?:er|re)s?|'
    r'miles?|feet|inches|km|cm|mm|m)(?![\w])', re.I)
_TIME_UNIT = r'(?:microseconds?|milliseconds?|seconds?|minutes?|hours?|days?|weeks?|months?|years?)'
_CADENCE = re.compile(r'\b(?:(?:every|each)\s+(?:[^\W_]+\s+){0,2}' + _TIME_UNIT +
    r'|(?:times?|samples?|readings?|scans?|positions?|observations?)\s+(?:a|an|per)\s+' + _TIME_UNIT + r')\b', re.I)
_COMPARATIVE = re.compile(r'\b(?:shorter|longer|faster|slower|higher|lower|earlier|later)\b', re.I)
_FACET_FRAMING = ('sample distance range cadence interval sampling frequency rate direction '
                  'shorter longer faster slower higher lower earlier later')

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
    query = words(question) - words(QUERY_FRAMING)
    focused = focus_ids(query_terms(question), [
        {'id': entry.url, 'terms': frozenset(query_terms(entry.title))} for entry in entries])
    ranked = []
    for position, entry in enumerate(entries):
        if focused and entry.url not in focused:continue
        score = 2 * len(query & words(entry.title)) + len(query & words(' '.join(entry.topics)))
        if score or entry.url in focused:
            ranked.append((-score, position, {'url': entry.url, 'title': entry.title}))
    return [row for _, _, row in sorted(ranked, key=lambda item: item[:2])]


# Sentence boundaries keep decimal values, common abbreviations and initials in
# context. Windows always preserve one contiguous slice of the captured source.
def _sentence_spans(passage):
    abbreviations = re.compile(r'(?:\b(?:e\.g|i\.e|etc|vs|dr|mr|mrs|ms|prof|st|fig|dept|approx)|\b[A-Z]|(?:\b[A-Z]\.)+[A-Z])\.$', re.I)
    start = 0; spans = []
    for match in re.finditer(r'[.!?][\"\u201d\u2019\)\]]*\s+', passage):
        punctuation = passage[match.start()]
        if punctuation == '.' and abbreviations.search(passage[max(start, match.start()-24):match.start()+1]):
            continue
        end = match.end()
        if passage[start:end].strip():
            spans.append((start, end))
        start = end
    if passage[start:].strip():spans.append((start, len(passage)))
    return spans


def _retrieval_terms(value):
    result = []
    for token in re.findall(r'[^\W_]+', value.casefold(), flags=re.UNICODE):
        if len(token)<2 or token in STOP:continue
        if token.endswith('ies') and len(token)>4:token=token[:-3]+'y'
        elif token.endswith('s') and len(token)>4:token=token[:-1]
        for suffix in ('ation','ing','ed','al'):
            if token.endswith(suffix) and len(token)-len(suffix)>=4:
                token=token[:-len(suffix)];break
        if token.endswith('e') and len(token)>4:token=token[:-1]
        result.append(token)
    return result


def query_terms(question):
    """Shared local subject terms; instruction words are not evidence facets."""
    return frozenset(_retrieval_terms(question))-frozenset(_retrieval_terms(QUERY_FRAMING))


def _numeric_bundle(text, domain_terms, offset):
    """Ranking hints only: a local quantity with relevant subject context.

    Values and any nearby precision/method/date remain in the original exact
    window. No conversion, inferred uncertainty or semantic support is added.
    Percentage error alone cannot displace a missing primary measurement.
    """
    if not domain_terms.intersection(_retrieval_terms(text)):
        return frozenset(), 0
    quantities = []
    for match in _QUANTITY.finditer(text):
        if re.search(r'(?:%|percent(?:age)?)$', match.group(), re.I):
            before = text[max(0, match.start()-48):match.start()]
            after = text[match.end():match.end()+24]
            if (re.search(r'\b(?:uncertaint\w*|errors?|precision)\s*(?:(?:of|is|was|about|at)\s*)?$', before, re.I)
                    or re.match(r'\s*(?:uncertaint\w*|errors?|precision)\b', after, re.I)):
                continue
        quantities.append(match)
    if not quantities:
        return frozenset(), 0
    precision = any(_PRECISION.search(text[max(0, m.start()-80):min(len(text), m.end()+100)])
                    for m in quantities)
    method = bool(_METHOD.search(text))
    dated = bool(re.search(r'(?<!\d)(?:18|19|20)\d{2}(?!\d)', text))
    return (frozenset((offset+m.start(), offset+m.end()) for m in quantities),
            4*int(precision) + 2*int(method) + int(dated))


def numeric_bundle_priority(question, text):
    """A bounded 0..8 ranking hint, never a factual/semantic qualification.

    Callers selecting a smaller native evidence envelope can preserve the same
    quantitative facet instead of discarding it during their second ranking.
    """
    if not isinstance(question,str) or not isinstance(text,str) or not _NUMERIC_QUESTION.search(question):
        return 0
    domain=query_terms(question)-frozenset(_retrieval_terms(_NUMERIC_FRAMING))
    keys,context=_numeric_bundle(text,domain,0)
    return 1+context if keys else 0


def _requested_facets(question):
    return frozenset(name for name, pattern in (
        ('distance', _DISTANCE_REQUEST), ('cadence', _CADENCE_REQUEST),
        ('direction', _DIRECTION_REQUEST)) if pattern.search(question))


def _distance_spans(text):
    # A speed is not a sample distance merely because its numerator uses a
    # length unit. No conversion or quantitative interpretation is performed.
    return [match for match in _DISTANCE_QUANTITY.finditer(text)
            if not re.match(r'\s*(?:/|per\b)\s*(?:' + _TIME_UNIT + r'|s|h)\b', text[match.end():], re.I)]


def _source_facets(text, requested, domain_terms, *, sample_distance=False):
    """Source-local ranking hints only; no inferred value or relation is added."""
    if not requested or not domain_terms.intersection(_retrieval_terms(text)):
        return frozenset()
    found = set()
    if 'distance' in requested:
        distances=_distance_spans(text)
        if distances and (not sample_distance or len(distances)>=2 or re.search(
                r'\b(?:lies?|located|resid\w*|situat\w*|placed|positioned|distance of|distance from)\b', text, re.I)):
            found.add('distance')
    if 'cadence' in requested and _CADENCE.search(text):found.add('cadence')
    if 'direction' in requested and len(set(word.casefold() for word in _COMPARATIVE.findall(text)))>=2:
        found.add('direction')
    return frozenset(found)


def _facet_detail(text, facets):
    return ((min(2,len(_distance_spans(text))) if 'distance' in facets else 0)
            +(min(3,len({m.group().casefold()for m in _CADENCE.finditer(text)}))if 'cadence' in facets else 0)
            +(len({word.casefold()for word in _COMPARATIVE.findall(text)})if 'direction' in facets else 0))


def excerpts(passage, question, *, source_title=''):
    """Rank source-local exact context windows, not generated interpretations.

    IDF de-emphasizes repeated page/topic words; neighboring sentences preserve
    definitions, antecedents and causal details absent from an isolated sentence.
    Relevance order lets the bounded native stage see the useful excerpts first.
    """
    import math
    from collections import Counter
    if not isinstance(passage,str)or not isinstance(question,str):return []
    if len(passage)>24000:raise ResearchError('SOURCE_TOO_LARGE','Captured passage exceeds its admitted source bound')
    query=set(query_terms(question))
    numeric_requested=bool(_NUMERIC_QUESTION.search(question))
    requested=_requested_facets(question)
    sample_distance=bool(re.search(r'\bsamples?\b',question,re.I))
    facet_terms=query-set(_retrieval_terms(_NUMERIC_FRAMING+' '+_FACET_FRAMING))
    if not query:return []
    spans=_sentence_spans(passage);documents=[set(_retrieval_terms(passage[a:b]))for a,b in spans]
    query &= set().union(*documents) if documents else set()
    if not query:return []
    numeric_terms=query-set(_retrieval_terms(_NUMERIC_FRAMING)) if numeric_requested else set()
    title=set(_retrieval_terms(source_title));specific=bool(query-title)
    weights={term:(1+math.log((len(documents)+1)/(1+sum(term in doc for doc in documents))))*(.35 if specific and term in title else 1)for term in query}
    definition=bool(re.search(r'\b(?:defin\w*|distinguish|difference|differ)\b',question,re.I))
    causal=bool(re.search(r'\b(?:why|how|form\w*)\b',question,re.I))
    nav=re.compile(r'\b(?:home|menu|search|subscribe|contact|privacy|disclaimer|glossary|careers|copyright|share|exploring|explore|blog|article|read|topics|contents)\b',re.I)
    candidates={}
    for i,(a,b)in enumerate(spans):
        # Classify the original whole span before slicing. A long navigation
        # preamble otherwise yields short windows that hide its other markers.
        if len(nav.findall(passage[a:b]))>=4:continue
        if not(query & documents[i]):continue
        possible=[]
        if b-a<=640:
            for left in range(max(0,i-2),i+1):
                for right in range(i,min(len(spans),i+4)):
                    if spans[right][1]-spans[left][0]<=640:possible.append((spans[left][0],spans[right][1]))
        else:
            # A navigation-heavy or unpunctuated span must not hide a later
            # relevant clause behind its first occurrence of a topic word.
            for match in re.finditer(r'[^\W_]+',passage[a:b],flags=re.UNICODE):
                if not(set(_retrieval_terms(match.group())) & query):continue
                center=a+match.start();left=max(a,min(center-120,b-640));right=min(b,left+640)
                if left>a:
                    while left<right and not passage[left-1].isspace():left+=1
                if right<b:
                    while right>left and not passage[right].isspace():right-=1
                possible.append((left,right))
        for left,right in possible:
            while left<right and passage[left].isspace():left+=1
            while right>left and passage[right-1].isspace():right-=1
            text=passage[left:right]
            if len(text)<20 or len(text)>640 or len(nav.findall(text))>=4:continue
            tokens=_retrieval_terms(text);counts=Counter(tokens);matched=query & counts.keys()
            if not matched:continue
            coverage=sum(weights[t]for t in matched)
            density=coverage/math.sqrt(max(1,len(tokens)/35))
            formal=len(re.findall(r'\b(?:defined as|refers to|means)\b',text,re.I))
            cause=len(re.findall(r'\b(?:because|for this reason|due to|as a result|when|that is where|that is why)\b',text,re.I))
            score=.6*coverage+.4*density+min(len(text),360)/360+(2*min(formal,2)if definition else 0)+(1.2*min(cause,2)if causal else 0)
            numeric,context=_numeric_bundle(text,numeric_terms,left) if numeric_terms else (frozenset(),0)
            facets=_source_facets(text,requested,facet_terms,sample_distance=sample_distance)
            distances=frozenset((left+m.start(),left+m.end())for m in _distance_spans(text))if 'distance' in facets else frozenset()
            # Requested sample locations have their own bounded coverage
            # preference; do not let them consume both primary-measurement
            # slots and evict a separately requested rate/precision result.
            if distances:numeric=numeric-distances
            candidates[(left,right)]=(score,matched,text,numeric,context,facets,distances)
    selected=[];covered=set();numeric_covered=set();numeric_slots=0;facets_covered=set();distance_covered=set();distance_slots=0
    while candidates and len(selected)<MAX_CLAIMS_PER_SOURCE:
        ranked=[]
        for (left,right),(score,matched,text,numeric,context,facets,distances)in candidates.items():
            overlap=max((max(0,min(right,r)-max(left,l))/min(right-left,r-l)for l,r,_,_ in selected),default=0)
            # Do not discard useful adjacent context merely to fill remaining
            # slots with lower-ranked boilerplate. Residual overlap is an
            # explicit quality limitation, not independent corroboration.
            if overlap>.7:continue
            novelty=sum(weights[t]for t in matched-covered)
            # Reserve at most two of the existing eight slots for distinct
            # relevant measurement bundles. Remaining relevance/context and
            # the existing overlap guard still determine every other slot.
            priority=int(numeric_slots<MAX_NUMERIC_BUNDLES and bool(numeric-numeric_covered))
            # Keep up to two distinct reported distance groups: earlier and
            # later samples are separate source facts, not interchangeable.
            fresh=facets-facets_covered
            distance_priority=int(distance_slots<MAX_DISTANCE_BUNDLES and bool(distances-distance_covered))
            if distance_priority:fresh=fresh|{'distance'}
            ranked.append((len(fresh),_facet_detail(text,fresh),priority,context if priority else 0,score+novelty,-overlap,-left,
                           left,right,matched,text,numeric,facets,distances,distance_priority))
        if not ranked:break
        _,_,priority,_,_,_,_,left,right,matched,text,numeric,facets,distances,distance_priority=max(ranked,key=lambda row:row[:7])
        selected.append((left,right,matched,text));covered.update(matched)
        numeric_covered.update(numeric);numeric_slots+=priority;facets_covered.update(facets)
        distance_covered.update(distances);distance_slots+=distance_priority;del candidates[(left,right)]
    return [text for _,_,_,text in selected]
