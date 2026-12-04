"""Synthetic DNS/transport failures only; no network or source approval."""
from datetime import datetime, timedelta, timezone
import socket
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest

from . import fetch, web
from .engine import ResearchError, verify_report


class Clock:
    def __init__(self):
        self.now = 10.0

    def monotonic(self):
        return self.now


@pytest.fixture
def no_transport(monkeypatch):
    tcp = Mock(side_effect=AssertionError('DNS refusal must not open a socket'))
    https = Mock(side_effect=AssertionError('DNS refusal must not create an HTTP connection'))
    monkeypatch.setattr(fetch.socket, 'create_connection', tcp)
    monkeypatch.setattr(fetch.http.client, 'HTTPSConnection', https)
    yield tcp, https
    tcp.assert_not_called()
    https.assert_not_called()


def get(*, resolver, cancelled=lambda: False, deadline=100.0):
    return fetch.pinned_get('https://source.example.test/article', deadline=deadline,
                            cancelled=cancelled, maximum=1024, resolver=resolver)


@pytest.mark.parametrize('failure', [
    socket.gaierror(-2, 'private-resolver-diagnostic.example'),
    OSError(5, 'private resolver diagnostics'),
])
def test_dns_os_failures_become_static_typed_source_errors(monkeypatch, no_transport, failure):
    monkeypatch.setattr(fetch.time, 'monotonic', lambda: 10.0)
    dns = Mock(side_effect=failure)
    monkeypatch.setattr(fetch.socket, 'getaddrinfo', dns)
    with pytest.raises(ResearchError) as caught:
        get(resolver=fetch.public_addresses)
    assert caught.value.code == 'SOURCE_UNAVAILABLE'
    assert str(caught.value) == 'The approved source address could not be resolved securely'
    assert 'private' not in str(caught.value)
    assert dns.call_count == 1


def test_direct_public_address_failure_is_also_typed(monkeypatch):
    monkeypatch.setattr(fetch.socket, 'getaddrinfo', Mock(side_effect=socket.gaierror(-3, 'internal DNS details')))
    with pytest.raises(ResearchError) as caught:
        fetch.public_addresses('source.example.test')
    assert caught.value.code == 'SOURCE_UNAVAILABLE'
    assert 'internal' not in str(caught.value)


def test_injected_resolver_os_failure_has_same_static_contract(monkeypatch, no_transport):
    monkeypatch.setattr(fetch.time, 'monotonic', lambda: 10.0)
    resolver = Mock(side_effect=OSError('sensitive local resolver detail'))
    with pytest.raises(ResearchError) as caught:
        get(resolver=resolver)
    assert caught.value.code == 'SOURCE_UNAVAILABLE'
    assert str(caught.value) == 'The approved source address could not be resolved securely'
    resolver.assert_called_once_with('source.example.test')


@pytest.mark.parametrize('condition,expected', [('cancelled', 'CANCELLED'), ('expired', 'DEADLINE')])
def test_terminal_fetch_does_not_resolve_or_connect(monkeypatch, no_transport, condition, expected):
    monkeypatch.setattr(fetch.time, 'monotonic', lambda: 10.0)
    resolver = Mock(side_effect=AssertionError('No DNS is allowed before the terminal guard'))
    with pytest.raises(ResearchError) as caught:
        get(resolver=resolver, cancelled=lambda: condition == 'cancelled',
            deadline=10.0 if condition == 'expired' else 100.0)
    assert caught.value.code == expected
    resolver.assert_not_called()


@pytest.mark.parametrize('condition,expected', [('cancelled', 'CANCELLED'), ('expired', 'DEADLINE')])
def test_resolution_success_rechecks_terminal_condition_before_http(monkeypatch, no_transport, condition, expected):
    clock = Clock()
    stopped = [False]
    monkeypatch.setattr(fetch.time, 'monotonic', clock.monotonic)

    def resolve(_host):
        if condition == 'cancelled':
            stopped[0] = True
        else:
            clock.now = 100.0
        return ['8.8.8.8']

    resolver = Mock(side_effect=resolve)
    with pytest.raises(ResearchError) as caught:
        get(resolver=resolver, cancelled=lambda: stopped[0])
    assert caught.value.code == expected
    assert resolver.call_count == 1


@pytest.mark.parametrize('through_public_addresses', [False, True])
@pytest.mark.parametrize('condition,expected', [('cancelled', 'CANCELLED'), ('expired', 'DEADLINE')])
def test_dns_outage_reports_concurrent_cancel_or_expiry_without_retry(
        monkeypatch, no_transport, through_public_addresses, condition, expected):
    clock = Clock()
    stopped = [False]
    monkeypatch.setattr(fetch.time, 'monotonic', clock.monotonic)

    def fail(*_args, **_kwargs):
        if condition == 'cancelled':
            stopped[0] = True
        else:
            clock.now = 100.0
        raise socket.gaierror(-3, 'private DNS detail')

    dns = Mock(side_effect=fail)
    if through_public_addresses:
        monkeypatch.setattr(fetch.socket, 'getaddrinfo', dns)
        resolver = fetch.public_addresses
    else:
        resolver = dns
    with pytest.raises(ResearchError) as caught:
        get(resolver=resolver, cancelled=lambda: stopped[0])
    assert caught.value.code == expected and dns.call_count == 1


@pytest.mark.parametrize('addresses', [
    ['127.0.0.1'], ['8.8.8.8', '10.0.0.8'], ['169.254.169.254'], ['::1'], []
])
def test_private_mixed_and_empty_resolution_remain_policy_refusals(monkeypatch, no_transport, addresses):
    monkeypatch.setattr(fetch.time, 'monotonic', lambda: 10.0)
    with pytest.raises(ResearchError) as caught:
        get(resolver=Mock(return_value=addresses))
    assert caught.value.code == 'URL_POLICY'


@pytest.mark.parametrize('code', ['URL_POLICY', 'ROBOTS_POLICY', 'SOURCE_POLICY'])
def test_existing_typed_resolver_refusals_are_not_relabelled(monkeypatch, no_transport, code):
    monkeypatch.setattr(fetch.time, 'monotonic', lambda: 10.0)
    refusal = ResearchError(code, 'Existing explicit refusal')
    with pytest.raises(ResearchError) as caught:
        get(resolver=Mock(side_effect=refusal))
    assert caught.value is refusal


def profile():
    # Operator approval fields and all text below are original fixture data.
    return web.parse_profile({
        'schema_version': '2.0.0', 'id': 'synthetic-dns-boundary',
        'label': 'Original synthetic DNS fixture', 'version': 'fixture-v1',
        'search_recipients': [], 'terms_version': 'synthetic-not-live-approval',
        'retention_policy': 'Synthetic two-day fixture only', 'terms_approved': True,
        'sources_approved': True, 'no_paid_upstreams': True,
        'expires_at': (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        'discovery': {'kind': 'curated-primary-v1', 'entries': [
            {'title': 'Solar energy reference alpha', 'url': 'https://alpha.example.test/docs/solar',
             'topics': ['solar', 'energy']},
            {'title': 'Solar energy reference beta', 'url': 'https://beta.example.test/docs/solar',
             'topics': ['solar', 'energy']}]},
        'sources': [{'host': host, 'license': 'Original synthetic CC0 fixture',
                     'retention_days': 2, 'max_capture_chars': 2048, 'path_prefixes': ['/docs/']}
                    for host in ('alpha.example.test', 'beta.example.test')]})


@pytest.mark.parametrize('outcome,reason', [
    ('outage', 'curated_results_exhausted'), ('cancelled', 'cancelled'), ('expired', 'deadline_exhausted')
])
def test_later_dns_failure_preserves_usable_earlier_web_source(
        monkeypatch, no_transport, outcome, reason):
    clock = Clock()
    stopped = [False]
    monkeypatch.setattr(fetch.time, 'monotonic', clock.monotonic)
    requests = []

    def failed_dns(*_args, **_kwargs):
        if outcome == 'cancelled':
            stopped[0] = True
        elif outcome == 'expired':
            clock.now = 1000.0
        raise socket.gaierror(-3, 'private DNS diagnostic must not enter report')

    dns = Mock(side_effect=failed_dns)
    monkeypatch.setattr(fetch.socket, 'getaddrinfo', dns)
    passage = 'Original solar collectors convert sunlight into usable energy.'

    def request(url, **kwargs):
        requests.append(url)
        if urlsplit(url).hostname == 'beta.example.test':
            return fetch.pinned_get(url, **kwargs)
        assert urlsplit(url).hostname == 'alpha.example.test'
        if urlsplit(url).path == '/robots.txt':
            return 404, {'content-type': 'text/plain'}, b''
        return 200, {'content-type': 'text/plain'}, passage.encode()

    configured = profile()
    report = web.run_web_research('How do solar collectors use energy?', profile=configured,
                                  _request=request, cancelled=lambda: stopped[0])
    assert report['coverage'] == 'partial' and report['completion_reason'] == reason
    assert len(report['sources']) == len(report['claims']) == 1
    assert report['sources'][0]['url'] == 'https://alpha.example.test/docs/solar'
    assert report['claims'][0]['text'] == passage and report['summary'] == passage
    assert report['budget']['pages_used'] == 2 and report['budget']['searches_used'] == 1
    assert 'Candidate page unavailable: ' + ('SOURCE_UNAVAILABLE' if outcome == 'outage' else
                                           'CANCELLED' if outcome == 'cancelled' else 'DEADLINE') in report['unresolved_questions']
    assert requests == ['https://alpha.example.test/robots.txt',
                        'https://alpha.example.test/docs/solar', 'https://beta.example.test/robots.txt']
    assert dns.call_count == 1
    assert not report['qualification']['qualified'] and not report['qualification']['llm_synthesis']
    verify_report(report, allowed_hosts=configured.hosts)
    assert 'private DNS diagnostic' not in str(report)
