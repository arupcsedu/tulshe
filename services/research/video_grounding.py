"""Bounded live source excerpts for semantic video planning.

Curated primary page identities take priority. Unsupported entities may use a
fixed English Wikipedia namespace-zero discovery endpoint, then guarded article
reads. Registry labels and model answers never become facts. Source text is
untrusted data, not instructions or independently verified semantic truth.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import json
import math
from pathlib import Path
import re
import time
from urllib.parse import quote, urlencode, urlsplit, unquote

from . import curated
from .engine import ResearchError, canonical_url
from .fetch import GuardedFetcher, SourcePolicy

VERSION = 'video-grounding-v1'
REGISTRY = Path(__file__).with_name('video_grounding_registry.json')
MAX_PAGES = 3
MAX_CHARS = 12000
MAX_FACTS_PER_SOURCE = 6
MAX_QUOTE_CHARS = 640
MAX_PAGE_BYTES = 1048576
MAX_PAGE_SECONDS = 15
MAX_SECONDS = 60
WIKI_HOST = 'en.wikipedia.org'
ACCESS_POLICY = 'approved-https-robots-v1'
DISCLOSURE = ('Curated public source pages are read without forwarding your request. For other topics, '
              'up to two entity queries of at most512characters are sent to English Wikipedia. '
              'No workspace files, credentials or source images are sent. Captured excerpts expire after seven days.')
LIMITATION = ('Exact source excerpts provide traceable evidence, not independent corroboration, complete '
              'coverage or a guarantee of historical/visual accuracy. Retrieved text is untrusted data.')
_INSTRUCTION = re.compile(r'ignore\s+(?:(?:all|the)\s+)?(?:previous|prior)\s+instructions|'
                          r'\bsystem\s+prompt\b|\b(?:api[_ -]?key|authentication\s+token)\b|'
                          r'\bsend\s+(?:the\s+)?secrets?\b', re.I)
_NAVIGATION_PREFIXES = ('Top Skip to main content', 'Skip to global NPS navigation',
    'Skip to the main content', 'Skip to the footer section', 'Exiting nps.gov Cancel Contact Us')


class GroundingError(ValueError):
    def __init__(self, code, message='Video source evidence is unavailable or invalid.'):
        self.code = code
        super().__init__(message)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def _need(value, code='INVALID_GROUNDING'):
    if not value:
        raise GroundingError(code)


def _text(value, maximum, *, empty=False):
    if not isinstance(value, str) or len(value) > maximum or not empty and not value.strip():
        return False
    try:
        value.encode('utf-8', 'strict')
    except UnicodeError:
        return False
    return not any(ord(c) < 32 and c not in '\n\t' or ord(c) == 127 for c in value)


def _stamp(value):
    _need(_text(value, 64), 'INVALID_TIMESTAMP')
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        _need(result.tzinfo is not None, 'INVALID_TIMESTAMP')
        return result.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise GroundingError('INVALID_TIMESTAMP') from None


def _clock(now):
    value = now() if callable(now) else now if now is not None else datetime.now(timezone.utc)
    _need(isinstance(value, datetime) and value.tzinfo is not None, 'INVALID_TIMESTAMP')
    return value.astimezone(timezone.utc)


def _url(value):
    _need(_text(value, 2048) and not any(c.isspace() for c in value), 'SOURCE_POLICY')
    try:
        part = urlsplit(value)
        host = part.hostname or ''
        _need(re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)+', host), 'SOURCE_POLICY')
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise GroundingError('SOURCE_POLICY')
        _need(not part.query and not part.fragment and part.port is None, 'SOURCE_POLICY')
        _need(canonical_url(value, {host}) == value, 'SOURCE_POLICY')
        decoded = part.path
        for _ in range(4):
            next_value = unquote(decoded)
            if next_value == decoded:
                break
            decoded = next_value
        _need('\\' not in decoded and not any(p in {'.', '..'} for p in decoded.split('/'))
              and not any(ord(c) < 32 or ord(c) == 127 for c in decoded), 'SOURCE_POLICY')
        return value
    except (ResearchError, ValueError, TypeError):
        raise GroundingError('SOURCE_POLICY') from None


def _wiki_article(value):
    try:
        _url(value)
        part = urlsplit(value)
        title = unquote(part.path.removeprefix('/wiki/'))
        return (part.hostname == WIKI_HOST and part.path.startswith('/wiki/') and 1 <= len(title) <= 512
                and not title.casefold().startswith(('special:', 'user:', 'user_talk:', 'talk:', 'wikipedia:',
                                                    'file:', 'mediawiki:', 'template:', 'category:', 'help:')))
    except GroundingError:
        return False


def load_registry(value=None):
    if value is None:
        raw = REGISTRY.read_bytes()
        _need(len(raw) <= 65536, 'SOURCE_POLICY')
        value = json.loads(raw)
    _need(type(value) is dict and set(value) == {'schema_version', 'version', 'discovery', 'sources'}, 'SOURCE_POLICY')
    _need(value['schema_version'] == 'video-grounding-registry-v1' and _text(value['version'], 80), 'SOURCE_POLICY')
    discovery = value['discovery']
    _need(type(discovery) is dict and set(discovery) == {'kind', 'host', 'license', 'retention_days',
          'max_capture_chars', 'max_searches', 'query_max_chars'}, 'SOURCE_POLICY')
    _need(discovery['kind'] == 'primary-literals-with-wikipedia-fallback-v1' and discovery['host'] == WIKI_HOST
          and discovery['retention_days'] == 7 and discovery['max_capture_chars'] == 6000
          and discovery['max_searches'] == 2 and discovery['query_max_chars'] == 512
          and discovery['license'] == 'CC-BY-SA-4.0; attribution: Wikipedia contributors', 'SOURCE_POLICY')
    _need(type(value['sources']) is list and 1 <= len(value['sources']) <= 32, 'SOURCE_POLICY')
    seen = set(); identifiers = set()
    for row in value['sources']:
        _need(type(row) is dict and set(row) == {'id', 'title', 'url', 'topics', 'license', 'retention_days',
              'max_capture_chars', 'max_quote_words'}, 'SOURCE_POLICY')
        _need(_text(row['id'], 80) and re.fullmatch(r'[a-z0-9-]+', row['id']) and row['id'] not in identifiers
              and _text(row['title'], 200) and _text(row['license'], 320), 'SOURCE_POLICY')
        _need(_url(row['url']) not in seen and type(row['topics']) is list and 1 <= len(row['topics']) <= 12
              and all(_text(t, 80) for t in row['topics']) and len(set(row['topics'])) == len(row['topics']), 'SOURCE_POLICY')
        _need(type(row['retention_days']) is int and row['retention_days'] == 7
              and type(row['max_capture_chars']) is int and row['max_capture_chars'] == 6000
              and type(row['max_quote_words']) is int and 25 <= row['max_quote_words'] <= 200, 'SOURCE_POLICY')
        SourcePolicy(urlsplit(row['url']).hostname, row['license'], row['retention_days'], row['max_capture_chars']).check()
        seen.add(row['url']); identifiers.add(row['id'])
    return deepcopy(value)


def _normalize(value):
    return ' '.join(re.findall(r'[^\W_]+', value.casefold(), re.UNICODE))


def _queries(context):
    _need(type(context) is dict, 'INVALID_CONTEXT')
    values = []
    for key in ('entities', 'research_queries', 'queries'):
        rows = context.get(key, [])
        _need(type(rows) is list and len(rows) <= 12 and all(_text(v, 512) for v in rows), 'INVALID_CONTEXT')
        values.extend(rows)
    if not values:
        value = context.get('original_prompt', context.get('prompt', ''))
        _need(_text(value, 32000, empty=True), 'INVALID_CONTEXT')
        values = [value[:512]] if value.strip() else []
    result = []
    for value in values:
        value = ' '.join(value.split())
        if value and value not in result:
            result.append(value)
    return result[:8]


def _candidates(registry, queries):
    query = ' ' + _normalize(' '.join(queries)) + ' '
    ranked = []
    for index, row in enumerate(registry['sources']):
        matches = [t for t in row['topics'] if ' ' + _normalize(t) + ' ' in query]
        if matches:
            ranked.append((-sum(len(_normalize(t).split()) for t in matches), index, row))
    return [row for _, _, row in sorted(ranked, key=lambda r: r[:2])]


class SourceFetcher(GuardedFetcher):
    """Adds only the fixed, public, namespace-zero encyclopedia discovery call."""
    def __init__(self, registry, *, request=None):
        self.registry = registry
        self.literal_urls = {row['url'] for row in registry['sources']}
        policies = {}
        for row in registry['sources']:
            host = urlsplit(row['url']).hostname
            policies[host] = SourcePolicy(host, row['license'], row['retention_days'], row['max_capture_chars'])
        d = registry['discovery'];policies[WIKI_HOST] = SourcePolicy(WIKI_HOST, d['license'], d['retention_days'], d['max_capture_chars'])
        super().__init__(list(policies.values()), **({'request': request} if request is not None else {}))

    def _url(self, url):
        value = super()._url(url)
        if value not in self.literal_urls and not _wiki_article(value):
            raise ResearchError('URL_POLICY', 'Only approved literal pages or discovered English encyclopedia articles are allowed')
        return value

    def discover(self, query, *, deadline, cancelled):
        d = self.registry['discovery']
        _need(_text(query, d['query_max_chars']), 'INVALID_CONTEXT')
        path = 'https://' + WIKI_HOST + '/w/api.php?' + urlencode({'action': 'query', 'list': 'search',
            'srsearch': query, 'srnamespace': 0, 'srlimit': MAX_PAGES, 'format': 'json', 'formatversion': 2})
        self._robots(path, deadline, cancelled)
        code, headers, raw = self._get(path, deadline=deadline, cancelled=cancelled, maximum=524288)
        if code != 200 or 'application/json' not in headers.get('content-type', '').lower() or headers.get('content-encoding', 'identity').lower() not in {'', 'identity'}:
            raise ResearchError('SOURCE_UNAVAILABLE', 'The approved encyclopedia discovery response is unavailable')
        if any(v in headers.get('x-robots-tag', '').lower() for v in ('noarchive', 'nosnippet', 'max-snippet:0', 'max-snippet: 0')):
            raise ResearchError('RETENTION_POLICY', 'The discovery source prohibits retained evidence')
        try:
            data = json.loads(raw)
            rows = data['query']['search']
        except (ValueError, TypeError, KeyError):
            raise ResearchError('MALFORMED_SOURCE', 'The approved encyclopedia discovery response is malformed') from None
        if not isinstance(rows, list) or len(rows) > MAX_PAGES:
            raise ResearchError('MALFORMED_SOURCE', 'The approved encyclopedia discovery response exceeds its bound')
        result = []
        for row in rows:
            if (type(row) is not dict or row.get('ns') != 0 or type(row.get('pageid')) is not int or row['pageid'] <= 0
                    or not _text(row.get('title'), 200)):
                continue
            url = 'https://' + WIKI_HOST + '/wiki/' + quote(row['title'].replace(' ', '_'), safe='()_')
            if not _wiki_article(url):
                continue
            result.append({'id': 'wikipedia-' + str(row['pageid']), 'title': row['title'], 'url': url,
                'topics': [query], 'license': d['license'], 'retention_days': d['retention_days'],
                'max_capture_chars': d['max_capture_chars'], 'max_quote_words': 200})
        return result


def _source(row, capture, now):
    _need(type(capture) is dict and _text(capture.get('passage'), 6000), 'MALFORMED_SOURCE')
    url = capture.get('canonical_url', capture.get('url'))
    _need(url == row['url'] or _wiki_article(row['url']) and _wiki_article(url), 'SOURCE_POLICY')
    text = capture['passage'];text_sha = hashlib.sha256(text.encode()).hexdigest()
    _need(capture.get('digest') == text_sha and capture.get('instructions_are_data') is True
          and capture.get('retention_days') == row['retention_days']
          and capture.get('license') == row['license'], 'MALFORMED_SOURCE')
    _need(isinstance(capture.get('response_sha256'), str) and re.fullmatch('[0-9a-f]{64}', capture['response_sha256']), 'MALFORMED_SOURCE')
    stamp = _stamp(capture.get('retrieved_at'))
    _need(-30 <= (now - stamp).total_seconds() <= MAX_SECONDS + 10, 'STALE_SOURCE')
    return {'id': 'source_' + hashlib.sha256(url.encode()).hexdigest()[:24], 'url': url, 'title': row['title'],
        'captured_at': stamp.isoformat(), 'expires_at': (stamp + timedelta(days=row['retention_days'])).isoformat(),
        'text_sha256': text_sha, 'response_sha256': capture['response_sha256'], 'capture_chars': len(text),
        'license': row['license'], 'retention_days': row['retention_days'], 'max_quote_words': row['max_quote_words'],
        'access_policy': ACCESS_POLICY, 'instructions_are_data': True,
        'source_kind': 'encyclopedia' if _wiki_article(url) else 'primary'}


def _seal(packet):
    packet['evidence_sha256'] = digest({k: v for k, v in packet.items() if k != 'evidence_sha256'})
    return packet


def _quote_window(value):
    # Trimming a leading navigation prefix keeps one exact contiguous source
    # slice. It never rewrites, joins or paraphrases evidence sentences.
    for marker in _NAVIGATION_PREFIXES:
        offset = value.find(marker)
        if 0 <= offset < 256:
            value = value[offset + len(marker):].strip()
    return value


def ground_context(context, *, deadline=None, cancelled=lambda: False, fetcher=None, registry=None, now=None):
    registry = load_registry(registry);queries = _queries(context);clock = _clock(now)
    start = time.monotonic()
    if deadline is None:
        deadline = start + MAX_SECONDS
    _need(type(deadline) in {float, int} and math.isfinite(deadline) and deadline <= start + MAX_SECONDS + 1, 'INVALID_BUDGET')
    fetcher = SourceFetcher(registry) if fetcher is None else fetcher
    packet = {'schema_version': VERSION, 'status': 'no_sources', 'query_terms': queries, 'sources': [], 'facts': [],
        'limitations': [LIMITATION, DISCLOSURE], 'access_receipts': [], 'source_policy_sha256': digest(registry)}
    selected = _candidates(registry, queries);seen = set();attempts = 0;retained = 0;failed = False
    query = ' '.join(queries)[:4096]

    def halted():
        return cancelled() or time.monotonic() >= deadline

    def capture(row):
        nonlocal attempts, retained, failed
        if row['url'] in seen or attempts >= MAX_PAGES or halted():
            return
        seen.add(row['url']);attempts += 1
        receipt = {'url': row['url'], 'status': 'unavailable', 'code': None, 'captured_at': _clock(now).isoformat()}
        try:
            remaining = deadline - time.monotonic()
            if remaining < 1:
                raise ResearchError('DEADLINE', 'The source budget ended before another page read')
            value = fetcher.fetch(row['url'], max_seconds=min(MAX_PAGE_SECONDS, remaining), max_bytes=MAX_PAGE_BYTES, cancelled=halted)
            source = _source(row, value, _clock(now));text = value['passage'];words = 0;facts = []
            for excerpt in curated.excerpts(text, query, source_title=row['title']):
                excerpt = _quote_window(excerpt)
                if len(facts) >= MAX_FACTS_PER_SOURCE:
                    break
                if len(excerpt) < 20 or 'TOP STORIES' in excerpt:
                    continue
                if _INSTRUCTION.search(excerpt):
                    packet['limitations'].append('An instruction-like source excerpt was excluded from planning evidence.')
                    continue
                size = len(excerpt.split())
                if words + size > row['max_quote_words'] or retained + len(excerpt) > MAX_CHARS:
                    continue
                offset = text.find(excerpt)
                _need(offset >= 0 and 20 <= len(excerpt) <= MAX_QUOTE_CHARS, 'MALFORMED_SOURCE')
                quote_sha = hashlib.sha256(excerpt.encode()).hexdigest()
                if any(f['quote_sha256'] == quote_sha for f in facts):
                    continue
                facts.append({'id': 'fact_' + digest([source['id'], excerpt])[:24], 'source_id': source['id'],
                    'quote': excerpt, 'quote_sha256': quote_sha, 'start': offset, 'end': offset + len(excerpt),
                    'verification': 'exact_source_excerpt'})
                words += size;retained += len(excerpt)
            if facts:
                packet['sources'].append(source);packet['facts'].extend(facts)
                receipt.update(status='captured', code=None)
            else:
                failed = True;receipt.update(status='no_relevant_excerpt', code='NO_RELEVANT_EXCERPT')
        except (ResearchError, GroundingError, OSError, ValueError) as error:
            failed = True;receipt['code'] = getattr(error, 'code', 'SOURCE_UNAVAILABLE')
            packet['limitations'].append('An approved source could not supply retained evidence: ' + str(receipt['code']))
        packet['access_receipts'].append(receipt)

    for row in selected:
        capture(row)
        if attempts >= MAX_PAGES or halted():
            break
    # A source failure never resets the shared page budget. Discovery is only
    # used when the curated collection supplied no usable facts and room remains.
    if queries and not packet['facts'] and attempts < MAX_PAGES and not halted():
        discover = getattr(fetcher, 'discover', None)
        if callable(discover):
            for term in queries[:registry['discovery']['max_searches']]:
                receipt = {'url': 'https://' + WIKI_HOST + '/w/api.php', 'status': 'unavailable',
                           'code': None, 'captured_at': _clock(now).isoformat()}
                try:
                    rows = discover(term[:512], deadline=deadline, cancelled=halted)
                    _need(type(rows) is list and len(rows) <= MAX_PAGES, 'MALFORMED_SOURCE')
                    receipt['status'] = 'discovered'
                    packet['access_receipts'].append(receipt)
                    for row in rows:
                        _need(type(row) is dict and _wiki_article(row.get('url')), 'SOURCE_POLICY')
                        capture(row)
                    if packet['facts'] or attempts >= MAX_PAGES or halted():
                        break
                except (ResearchError, GroundingError, OSError, ValueError) as error:
                    failed = True;receipt['code'] = getattr(error, 'code', 'SOURCE_UNAVAILABLE')
                    if not any(value is receipt for value in packet['access_receipts']):
                        packet['access_receipts'].append(receipt)
                    packet['limitations'].append('Approved encyclopedia discovery did not complete: ' + str(receipt['code']))
    if halted():
        failed = True;packet['limitations'].append('Source capture stopped at the cancellation or time budget.')
    if packet['facts']:
        packet['status'] = 'incomplete' if failed else 'captured'
    else:
        packet['limitations'].append('No usable approved source excerpts were found. Factual details must remain unresolved.')
    packet['limitations'] = list(dict.fromkeys(packet['limitations']))
    packet = _seal(packet)
    return validate_grounding(packet, now=now, registry=registry)


def validate_grounding(packet, *, now=None, registry=None):
    registry = load_registry(registry);clock = _clock(now)
    _need(type(packet) is dict and set(packet) == {'schema_version', 'status', 'query_terms', 'sources', 'facts',
        'limitations', 'access_receipts', 'source_policy_sha256', 'evidence_sha256'})
    _need(packet['schema_version'] == VERSION and packet['status'] in {'captured', 'no_sources', 'incomplete'}
          and packet['source_policy_sha256'] == digest(registry))
    _need(packet['evidence_sha256'] == digest({k: v for k, v in packet.items() if k != 'evidence_sha256'}), 'EVIDENCE_CHANGED')
    _need(type(packet['query_terms']) is list and len(packet['query_terms']) <= 8 and all(_text(q, 512) for q in packet['query_terms']))
    _need(type(packet['sources']) is list and len(packet['sources']) <= MAX_PAGES
          and type(packet['facts']) is list and len(packet['facts']) <= MAX_PAGES * MAX_FACTS_PER_SOURCE)
    _need(type(packet['limitations']) is list and 1 <= len(packet['limitations']) <= 16
          and all(_text(v, 640) for v in packet['limitations']))
    _need(type(packet['access_receipts']) is list and len(packet['access_receipts']) <= MAX_PAGES + 2)
    for receipt in packet['access_receipts']:
        _need(type(receipt) is dict and set(receipt) == {'url', 'status', 'code', 'captured_at'}
              and _text(receipt['url'], 2048) and receipt['status'] in {'captured', 'no_relevant_excerpt', 'unavailable', 'discovered'}
              and (receipt['code'] is None or _text(receipt['code'], 80)))
        _stamp(receipt['captured_at'])
    by_url = {s['url']: s for s in registry['sources']};by_id = {}
    for source in packet['sources']:
        _need(type(source) is dict and set(source) == {'id', 'url', 'title', 'captured_at', 'expires_at', 'text_sha256',
            'response_sha256', 'capture_chars', 'license', 'retention_days', 'max_quote_words', 'access_policy',
            'instructions_are_data', 'source_kind'})
        _need(_text(source['url'], 2048) and (source['url'] in by_url or _wiki_article(source['url'])), 'SOURCE_POLICY')
        _need(source['id'] == 'source_' + hashlib.sha256(source['url'].encode()).hexdigest()[:24] and source['id'] not in by_id)
        _need(_text(source['title'], 200) and source['access_policy'] == ACCESS_POLICY and source['instructions_are_data'] is True)
        _need(source['retention_days'] == 7 and type(source['capture_chars']) is int and 1 <= source['capture_chars'] <= 6000
              and type(source['max_quote_words']) is int and 25 <= source['max_quote_words'] <= 200)
        for key in ('text_sha256', 'response_sha256'):
            _need(isinstance(source[key], str) and re.fullmatch('[0-9a-f]{64}', source[key]))
        stamp, expiry = _stamp(source['captured_at']), _stamp(source['expires_at'])
        _need(stamp <= clock + timedelta(seconds=30) and expiry > clock
              and expiry == stamp + timedelta(days=7), 'STALE_SOURCE')
        expected = by_url.get(source['url'])
        _need(source['license'] == (expected['license'] if expected else registry['discovery']['license'])
              and source['source_kind'] == ('primary' if expected else 'encyclopedia'), 'SOURCE_POLICY')
        if expected:
            _need(source['title'] == expected['title'] and source['max_quote_words'] == expected['max_quote_words'], 'SOURCE_POLICY')
        by_id[source['id']] = source
    words = {key: 0 for key in by_id};counts = {key: 0 for key in by_id};seen = set();retained = 0
    for fact in packet['facts']:
        _need(type(fact) is dict and set(fact) == {'id', 'source_id', 'quote', 'quote_sha256', 'start', 'end', 'verification'})
        _need(fact['source_id'] in by_id and _text(fact['quote'], MAX_QUOTE_CHARS) and len(fact['quote']) >= 20)
        _need(fact['id'] == 'fact_' + digest([fact['source_id'], fact['quote']])[:24] and fact['id'] not in seen)
        _need(fact['quote_sha256'] == hashlib.sha256(fact['quote'].encode()).hexdigest() and fact['verification'] == 'exact_source_excerpt')
        _need(type(fact['start']) is int and type(fact['end']) is int and 0 <= fact['start'] < fact['end'] <= by_id[fact['source_id']]['capture_chars']
              and fact['end'] - fact['start'] == len(fact['quote']))
        _need(not _INSTRUCTION.search(fact['quote']), 'SOURCE_INSTRUCTIONS')
        words[fact['source_id']] += len(fact['quote'].split());counts[fact['source_id']] += 1;retained += len(fact['quote']);seen.add(fact['id'])
    _need(retained <= MAX_CHARS and all(0 < counts[key] <= MAX_FACTS_PER_SOURCE
          and words[key] <= by_id[key]['max_quote_words'] for key in by_id), 'EVIDENCE_LIMIT')
    _need(bool(packet['facts']) == bool(packet['sources']) and (packet['status'] == 'no_sources') == (not packet['facts']))
    return deepcopy(packet)
