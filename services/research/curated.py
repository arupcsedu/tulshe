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
MAX_CLAIMS_PER_SOURCE = 8
MAX_CLAIM_CHARS = 640
STOP = frozenset('a an and are as at be been by can could describe did do does explain for from had has have how i in into is it its may of on or our should show than that the their them there these they this those to up us was were what when where which who why will with would you your'.split())
# Instructions describe the requested answer, not the subject to retrieve.
# In particular, question "Give ..." must not match a title containing "Gives".
QUERY_FRAMING = ('according using use please provide source captured article page facts keep preserve '
                 'explain describe compare distinguish state say approximately give concise explanation citation approved')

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
    ranked = []
    for position, entry in enumerate(entries):
        score = 2 * len(query & words(entry.title)) + len(query & words(' '.join(entry.topics)))
        if score:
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
    framing=set(_retrieval_terms(QUERY_FRAMING))
    query=set(_retrieval_terms(question))-framing
    if not query:return []
    spans=_sentence_spans(passage);documents=[set(_retrieval_terms(passage[a:b]))for a,b in spans]
    query &= set().union(*documents) if documents else set()
    if not query:return []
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
            candidates[(left,right)]=(score,matched,text)
    selected=[];covered=set()
    while candidates and len(selected)<MAX_CLAIMS_PER_SOURCE:
        ranked=[]
        for (left,right),(score,matched,text)in candidates.items():
            overlap=max((max(0,min(right,r)-max(left,l))/min(right-left,r-l)for l,r,_,_ in selected),default=0)
            # Do not discard useful adjacent context merely to fill remaining
            # slots with lower-ranked boilerplate. Residual overlap is an
            # explicit quality limitation, not independent corroboration.
            if overlap>.7:continue
            novelty=sum(weights[t]for t in matched-covered)
            ranked.append((score+novelty,-overlap,-left,left,right,matched,text))
        if not ranked:break
        _,_,_,left,right,matched,text=max(ranked,key=lambda row:row[:3]);selected.append((left,right,matched,text));covered.update(matched);del candidates[(left,right)]
    return [text for _,_,_,text in selected]
