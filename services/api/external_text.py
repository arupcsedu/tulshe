"""Explicit hosted text profiles; private durable dispatch, no automatic retry.

OpenAI uses Chat Completions; Gemini uses generateContent and Claude uses
native Messages. Public capability/quote data never contains credentials or
operator URLs. No profiles are published unless separately enabled/approved.
"""
from dataclasses import dataclass,field
from datetime import datetime, timezone
from decimal import Decimal
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time

import httpx

from services.provider_gateway.gateway import ProviderError
from services.provider_gateway.text_models import TextProfile, TextModelGateway, TextInvocation, packed, private_file, secret, require
from . import config
from .errors import fail

PROVIDERS = {
    'openai': ('OpenAI', 'https://api.openai.com/v1', 'live-provider-text-openai'),
    'anthropic': ('Anthropic Claude', 'https://api.anthropic.com/v1', 'live-provider-text-anthropic'),
    'google': ('Google Gemini', 'https://generativelanguage.googleapis.com/v1beta', 'live-provider-text-gemini'),
}
ROUTES = {row[2] for row in PROVIDERS.values()}
FIELDS = {'id', 'provider_id', 'label', 'release_id', 'enabled', 'price_credits', 'price_approved',
          'policy_version', 'terms_approved', 'processor_approved', 'region_approved', 'rates_approved',
          'rate_revision', 'rate_expires_at', 'cost_ceiling_minor', 'currency', 'authorization_id',
          'execution_expires_at', 'max_spend_minor', 'model_profile', 'anthropic_workspace_id'}


def selected(value):
    return isinstance(value, dict) and value.get('route') in ROUTES


def root():
    return config.DATA_ROOT / 'external-text'


def timestamp(value):
    require(isinstance(value, str) and len(value) <= 64)
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(result.tzinfo is not None)
    return result.timestamp()


def integer(value, low, high):
    return type(value) is int and low <= value <= high


@dataclass(frozen=True)
class Profile:
    raw: dict = field(repr=False)
    model: TextProfile = field(repr=False)
    digest: str

    @property
    def id(self):
        return self.raw['id']

    @property
    def provider(self):
        return self.raw['provider_id']

    @property
    def expiry(self):
        return min(self.model.expiry(), timestamp(self.raw['rate_expires_at']), timestamp(self.raw['execution_expires_at']))

    def details(self):
        return {'id': self.provider, 'name': PROVIDERS[self.provider][0], 'region': self.model.region,
                'policy_version': self.raw['policy_version'], 'retention_policy': self.model.retention_policy,
                'retention': self.model.retention_policy, 'currency': 'USD',
                'max_spend_minor': self.raw['cost_ceiling_minor']}


def parse(raw, *, current=True):
    require(type(raw) is dict and set(raw) == FIELDS)
    require(raw['provider_id'] in PROVIDERS and raw['enabled'] is True and raw['currency'] == 'USD')
    require(all(isinstance(raw[key], str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', raw[key])
                for key in ('id', 'release_id', 'policy_version', 'rate_revision', 'authorization_id')))
    require(isinstance(raw['label'], str) and 1 <= len(raw['label']) <= 100)
    require(all(raw[key] is True for key in ('price_approved', 'terms_approved', 'processor_approved', 'region_approved', 'rates_approved')))
    require(integer(raw['price_credits'], 1, 1000000) and integer(raw['cost_ceiling_minor'], 1, 1000000)
            and integer(raw['max_spend_minor'], raw['cost_ceiling_minor'], 1000000000))
    model = TextProfile.model_validate(raw['model_profile'])
    require(model.id == raw['id'] and model.base_url.rstrip('/') == PROVIDERS[raw['provider_id']][1]
            and model.allow_loopback_http is False and model.api_key_file is not None and model.enable_thinking is None)
    require(model.max_calls * raw['cost_ceiling_minor'] <= raw['max_spend_minor'])
    require(model.response_retention_seconds >= model.timeout_seconds + 60)
    require(raw['anthropic_workspace_id'] is None or raw['provider_id'] == 'anthropic'
            and isinstance(raw['anthropic_workspace_id'], str)
            and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', raw['anthropic_workspace_id']))
    if raw['provider_id'] in {'anthropic', 'google'}:
        require(model.output_token_parameter == 'max_tokens')
    if raw['provider_id'] == 'google':
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', model.model_id))
    from .billing import premium_floor
    require(raw['price_credits'] >= premium_floor(Decimal(raw['cost_ceiling_minor']) / 100))
    result = Profile(raw, model, hashlib.sha256(packed(raw)).hexdigest())
    if current:
        require(result.expiry > time.time() + model.timeout_seconds, 'TEXT_PROFILE_EXPIRED')
        secret(model.api_key_file)
    return result


def profiles(*, strict=False, admission=True):
    if os.getenv('TULSHE_EXTERNAL_TEXT_ENABLED') != '1':
        return {}
    try:
        path = os.getenv('TULSHE_EXTERNAL_TEXT_PROFILES_FILE', str(config.DATA_ROOT / 'external-text-profiles.json'))
        data = json.loads(private_file(path))
        require(type(data) is dict and set(data) == {'schema_version', 'profiles'} and data['schema_version'] == '1.0.0'
                and type(data['profiles']) is list and len(data['profiles']) <= 8)
        result = {}
        for raw in data['profiles']:
            if type(raw) is dict and raw.get('enabled') is False:
                continue
            profile = parse(raw, current=admission)
            if not admission:
                require(profile.expiry > time.time(), 'TEXT_PROFILE_EXPIRED')
            require(profile.id not in result)
            result[profile.id] = profile
        return result
    except (ProviderError, OSError, ValueError, TypeError, KeyError):
        if strict:
            raise ProviderError('EXTERNAL_TEXT_UNAVAILABLE', 'The approved hosted text profile is unavailable.') from None
        return {}


def freeze(profile):
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    require(root().resolve() == root() and not root().stat().st_mode & 0o077)
    folder = root() / 'profiles'
    folder.mkdir(exist_ok=True, mode=0o700)
    require(folder.resolve() == folder and not folder.stat().st_mode & 0o077)
    path = folder / (profile.digest + '.json')
    temporary = folder / ('.publish-' + secrets.token_hex(16))
    descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(packed(profile.raw)); stream.flush(); os.fsync(stream.fileno())
        try:
            os.link(temporary, path, follow_symlinks=False)
        except FileExistsError:
            pass
        require(hashlib.sha256(private_file(path)).hexdigest() == profile.digest)
    finally:
        temporary.unlink(missing_ok=True)


def frozen(quote):
    digest = quote.get('provider_profile_digest')
    require(isinstance(digest, str) and re.fullmatch('[a-f0-9]{64}', digest))
    profile = parse(json.loads(private_file(root() / 'profiles' / (digest + '.json'))), current=False)
    require(profile.id == quote.get('provider_profile_id') and profile.digest == digest
            and quote['route'] == PROVIDERS[profile.provider][2] and quote['model_id'] == profile.model.model_id
            and quote['release_id'] == profile.raw['release_id'])
    return profile


def capabilities(plan, retention_days):
    result = []
    for p in profiles().values():
        maximum = p.model.max_output_tokens
        result.append({'id': p.id, 'label': p.raw['label'], 'name': p.raw['label'], 'mode': 'text',
            'model_id': p.model.model_id, 'release_id': p.raw['release_id'], 'route': PROVIDERS[p.provider][2],
            'price_credits': p.raw['price_credits'], 'environment_profile': 'provider-staging', 'readiness': 'dev_ready',
            'qualified': False, 'available': plan != 'free', 'unavailable_reason': None if plan != 'free' else 'A paid workspace plan is required.',
            'external': True, 'auto_eligible': False, 'paid_only': True, 'provider': p.provider,
            'provider_profile_id': p.id, 'provider_profile_digest': p.digest, 'provider_details': p.details(),
            'inputs': ['text'], 'outputs': ['text'], 'supports_reference_images': False,
            'parameters': {'max_output_tokens': {'type': 'integer', 'minimum': 1, 'maximum': maximum, 'default': min(512, maximum)}},
            'limits': {'max_input_characters': p.model.max_input_chars, 'max_prompt_utf16_units': p.model.max_input_chars * 2,
                       'max_input_tokens': p.model.max_input_chars * 4,
                       'max_output_tokens': maximum, 'max_execution_seconds': p.model.timeout_seconds,
                       'max_provider_units_ms': p.model.timeout_seconds * 1000},
            'retention_days': retention_days, 'data_handling_terms': p.model.retention_policy,
            'cancel_terms': 'Cancellation never resubmits the provider request. Unknown acceptance remains reconciling with its reservation held.',
            'partial_terms': 'Only a nonempty validated text response is charged within the quoted maximum. An output-token limit can truncate the response. Supplier fiat cost remains unverified until authoritative evidence.',
            'limitation': 'Explicit plain text only; no attachments, tools or structured-output presets. Bounded eligible current-chat history transfers only with the accepted provider consent. Hosted account/model access requires separate verification.'})
    return result


def parameters(profile, body):
    inputs, values = body.get('input'), body.get('parameters', {})
    require(type(inputs) is dict and not set(inputs) - {'prompt', 'asset_ids'}
            and type(inputs.get('asset_ids', [])) is list and not inputs.get('asset_ids'), 'UNSUPPORTED_INPUT')
    prompt = inputs.get('prompt')
    require(isinstance(prompt, str) and prompt.strip() and '\0' not in prompt and len(prompt) <= profile.model.max_input_chars, 'INVALID_INPUT')
    prompt.encode('utf-8', 'strict')
    require(type(values) is dict and not set(values) - {'max_output_tokens'}, 'UNSUPPORTED_INPUT')
    tokens = values.get('max_output_tokens', min(512, profile.model.max_output_tokens))
    require(integer(tokens, 1, profile.model.max_output_tokens), 'TEXT_LIMIT_EXCEEDED')
    return tokens


def validate_quote(conn, workspace, body, cap):
    try:
        p = profiles(strict=True).get(cap.get('provider_profile_id'))
        require(p is not None and p.digest == cap.get('provider_profile_digest') and cap['route'] == PROVIDERS[p.provider][2]
                and cap['model_id'] == p.model.model_id and cap['release_id'] == p.raw['release_id']
                and cap['price_credits'] == p.raw['price_credits'])
        require(workspace['plan'] != 'free', 'ENTITLEMENT_REQUIRED')
        require(p.provider in workspace['provider_allowlist'], 'PROVIDER_NOT_ALLOWED')
        parameters(p, body)
        expected = {'accepted': True, 'provider': p.provider, 'region': p.model.region,
                    'policy_version': p.raw['policy_version'], 'retention_policy': p.model.retention_policy}
        consent = body.get('consent')
        require(type(consent) is dict and not set(consent) - set(expected) - {'accepted_at'}
                and consent.get('accepted') is True and all(consent.get(key) == value for key, value in expected.items()), 'CONSENT_REQUIRED')
        if 'accepted_at' in consent:
            require(timestamp(consent['accepted_at']) <= time.time(), 'CONSENT_REQUIRED')
        freeze(p)
        return {'provider_profile_id': p.id, 'provider_profile_digest': p.digest}
    except (ProviderError, ValueError, UnicodeError) as error:
        code = error.code if isinstance(error, ProviderError) else 'INVALID_INPUT'
        fail(422 if code in {'INVALID_INPUT', 'UNSUPPORTED_INPUT', 'CONSENT_REQUIRED', 'TEXT_LIMIT_EXCEEDED', 'ENTITLEMENT_REQUIRED'} else 503,
             code.lower(), 'The hosted model, approved provider terms or explicit transfer consent is unavailable.')


def validate_accepted(conn, workspace, quote, cap):
    pins = validate_quote(conn, workspace, {'input': quote['input'], 'parameters': quote['parameters'], 'consent': quote.get('consent')}, cap)
    require(all(quote.get(key) == value for key, value in pins.items()), 'TEXT_PROFILE_CHANGED')


class Gateway(TextModelGateway):
    def __init__(self, profile, directory, **options):
        self.profile = profile
        super().__init__({profile.id: profile.model}, directory, **options)

    async def _perform(self, profile, invocation, key):
        if self.profile.provider == 'google':
            from services.provider_gateway.gemini_text import perform
            return await perform(profile, invocation, key, transport=self.transport)
        if self.profile.provider != 'anthropic':
            return await super()._perform(profile, invocation, key)
        result = {'schema_version': '1.0.0', 'request_id': invocation.request_id, 'workspace_id': invocation.workspace_id,
                  'profile_id': profile.id, 'model_id': profile.model_id, 'state': 'unknown', 'text': None, 'usage': None}
        headers = {'x-api-key': key, 'anthropic-version': '2023-06-01', 'Content-Type': 'application/json'}
        if self.profile.raw['anthropic_workspace_id']:
            headers['anthropic-workspace-id'] = self.profile.raw['anthropic_workspace_id']
        body = {'model': profile.model_id, 'max_tokens': invocation.max_output_tokens,
                'messages': [{'role': 'user', 'content': invocation.prompt}]}
        try:
            async with asyncio.timeout(profile.timeout_seconds), httpx.AsyncClient(transport=self.transport,
                    timeout=profile.timeout_seconds, trust_env=False, follow_redirects=False) as client:
                async with client.stream('POST', profile.base_url.rstrip('/') + '/messages', headers=headers, json=body) as response:
                    require(response.status_code == 200, 'UPSTREAM_REJECTED')
                    payload = bytearray()
                    async for chunk in response.aiter_bytes():
                        payload.extend(chunk); require(len(payload) <= 1048576, 'UPSTREAM_RESPONSE_LIMIT')
            data = json.loads(payload)
            require(type(data) is dict and data.get('type') == 'message' and data.get('role') == 'assistant'
                    and data.get('model') in profile.response_model_ids, 'UPSTREAM_MODEL_MISMATCH')
            require(data.get('stop_reason') in {'end_turn', 'max_tokens', 'stop_sequence'}, 'UPSTREAM_RESPONSE_INVALID')
            content = data.get('content')
            require(type(content) is list and content and all(type(row) is dict and row.get('type') == 'text'
                    and isinstance(row.get('text'), str) for row in content), 'UPSTREAM_RESPONSE_INVALID')
            text = ''.join(row['text'] for row in content)
            require(text.strip() and len(text) <= 262144, 'UPSTREAM_RESPONSE_INVALID')
            usage = data.get('usage')
            require(type(usage) is dict and all(type(usage.get(k)) is int and usage[k] >= 0 for k in ('input_tokens', 'output_tokens')), 'UPSTREAM_USAGE_INVALID')
            inputs = usage['input_tokens']
            for name in ('cache_creation_input_tokens', 'cache_read_input_tokens'):
                require(type(usage.get(name, 0)) is int and usage.get(name, 0) >= 0, 'UPSTREAM_USAGE_INVALID')
                inputs += usage.get(name, 0)
            require(0 < usage['output_tokens'] <= invocation.max_output_tokens, 'UPSTREAM_USAGE_INVALID')
            return {**result, 'model_id': data['model'], 'state': 'completed', 'text': text,
                    'finish_reason': 'length' if data['stop_reason'] == 'max_tokens' else 'stop',
                    'usage': {'prompt_tokens': inputs, 'completion_tokens': usage['output_tokens'], 'total_tokens': inputs + usage['output_tokens']}}
        except ProviderError as error:
            return {**result, 'error_code': error.code}
        except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, UnicodeError):
            return {**result, 'error_code': 'UPSTREAM_ACCEPTANCE_UNKNOWN'}


def runtime_for(quote, *, transport=None):
    profile = frozen(quote)
    directory = root() / 'operations'
    directory.mkdir(mode=0o700, exist_ok=True)
    require(directory.resolve() == directory and not directory.stat().st_mode & 0o077)
    return Gateway(profile, directory / profile.model.digest, transport=transport)


def public_usage(usage, provider_usage=None):
    result = {'input_tokens': usage['prompt_tokens'], 'output_tokens': usage['completion_tokens'],
              'total_tokens': usage['total_tokens'], 'authoritative': True, 'scope': 'hosted_model_response'}
    cached = (provider_usage or {}).get('cached_input_tokens')
    if type(cached) is int and 0 <= cached <= usage['prompt_tokens']:
        result['cached_tokens'] = cached
    return result


def invocation(profile, workspace_id, request_id, quote):
    return {'schema_version': '1.0.0', 'request_id': request_id, 'workspace_id': workspace_id,
            'profile_id': profile.id, 'profile_sha256': profile.model.digest, 'prompt': quote['input']['prompt'],
            'max_output_tokens': parameters(profile, quote),
            'consent': {'accepted': True, 'profile_sha256': profile.model.digest}}


def publication_guard(conn, quote, result=None, *, job_id=None):
    """Recheck current policy after moderation and during settlement lock waits."""
    try:
        from .operations import assert_route
        assert_route(conn, quote, accepted=True)
        profile = profiles(strict=True, admission=False).get(quote.get('provider_profile_id'))
        require(profile is not None and profile.digest == quote.get('provider_profile_digest'), 'TEXT_PROFILE_CHANGED')
        workspace = conn.execute('SELECT * FROM workspaces WHERE id=%s', (quote['workspace_id'],)).fetchone()
        require(workspace is not None and workspace['plan'] != 'free' and profile.provider in workspace['provider_allowlist'], 'PROVIDER_NOT_ALLOWED')
        parameters(profile, quote)
        require(quote['route'] == PROVIDERS[profile.provider][2] and quote['model_id'] == profile.model.model_id
                and quote['release_id'] == profile.raw['release_id'] and quote['max_credits'] == profile.raw['price_credits'], 'TEXT_PROFILE_CHANGED')
        consent = quote.get('consent', {})
        require(consent.get('accepted') is True and consent.get('provider') == profile.provider
                and consent.get('region') == profile.model.region and consent.get('policy_version') == profile.raw['policy_version']
                and consent.get('retention_policy') == profile.model.retention_policy, 'CONSENT_REQUIRED')
        if result is not None:
            provenance = result.get('provenance', {})
            usage = provenance.get('usage')
            require(isinstance(result.get('text'), str) and result['text'].strip() and len(result['text']) <= 262144
                    and type(usage) is dict and set(usage) == {'prompt_tokens', 'completion_tokens', 'total_tokens'}
                    and all(type(value) is int and value >= 0 for value in usage.values())
                    and 0 < usage['completion_tokens'] <= parameters(profile, quote)
                    and usage['total_tokens'] == usage['prompt_tokens'] + usage['completion_tokens']
                    and result.get('usage') == public_usage(usage, provenance.get('provider_usage')), 'EXTERNAL_TEXT_RESULT_INVALID')
            require(provenance.get('provider_profile_digest') == profile.digest and provenance.get('provider_profile_id') == profile.id
                    and provenance.get('provider_id') == profile.provider and provenance.get('synthetic') is False
                    and provenance.get('model_id') in profile.model.response_model_ids
                    and provenance.get('release_id') == quote['release_id'] and provenance.get('usage') == usage
                    and provenance.get('response_sha256') == hashlib.sha256(packed({'text': result['text'], 'usage': usage, 'model_id': provenance.get('model_id')})).hexdigest()
                    and (job_id is None or provenance.get('provider_request_id') == job_id + '_external_text'), 'EXTERNAL_TEXT_RESULT_SCOPE')
            require(job_id is not None, 'EXTERNAL_TEXT_RESULT_SCOPE')
            from services.provider_gateway.text_models import completion_digest
            gateway = runtime_for(quote)
            request_id = job_id + '_external_text'
            receipt = gateway.completion_receipt(request_id, quote['workspace_id'])
            expected_input = TextInvocation.model_validate(invocation(profile, quote['workspace_id'], request_id, quote)).model_dump()
            candidate = {'text': result['text'], 'model_id': provenance['model_id'], 'usage': usage,
                         'finish_reason': provenance.get('finish_reason')}
            if 'provider_usage' in provenance:
                candidate['provider_usage'] = provenance['provider_usage']
            require(receipt['state'] == 'completed' and receipt['profile_digest'] == profile.model.digest
                    and receipt['body_hash'] == hashlib.sha256(packed(expected_input)).hexdigest()
                    and receipt['completion_sha256'] == completion_digest(candidate), 'EXTERNAL_TEXT_RESULT_SCOPE')
    except (ProviderError, OSError, ValueError, TypeError, KeyError):
        fail(409, 'external_text_profile_withdrawn', 'The hosted text profile, transfer approval or result binding changed before publication.')


def run(job, cancelled):
    """Recover the one durable operation or dispatch once behind the job lease."""
    from .db import transaction
    from .worker import _owns, LeaseLost
    from .provider_bridge import ProviderPending
    q = job['payload']; request_id = job['id'] + '_external_text'
    gateway = runtime_for(q); profile = gateway.profile
    try:
        result = gateway.status(request_id, job['workspace_id'])
    except ProviderError as error:
        if error.code != 'NOT_FOUND':
            raise ProviderPending('external_text_reconciliation_required') from None
        result = None
    with transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (job['workspace_id'],))
        current = conn.execute('SELECT * FROM jobs WHERE id=%s FOR UPDATE', (job['id'],)).fetchone()
        if not _owns(conn, job):
            raise LeaseLost('Hosted text dispatch lease was superseded')
        if current['state'] in config.TERMINAL:
            return None
        prior = conn.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()
        if result is None and current['cancel_requested'] and not prior:
            return None
        if result is None and prior:
            raise ProviderPending('external_text_acceptance_unknown')
        if result is None:
            active = profiles(strict=True).get(profile.id)
            require(active is not None and active.digest == profile.digest, 'TEXT_PROFILE_CHANGED')
            from .operations import assert_route
            assert_route(conn, q, accepted=True)
            conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s)',
                         (job['id'], job['workspace_id'], q['route'], q['input_digest'], job.get('_lease_token')))
    if result is None:
        if cancelled():
            raise InterruptedError('Cancelled before the hosted request was dispatched')
        try:
            result = gateway.generate(invocation(profile, job['workspace_id'], request_id, q))
        except Exception:
            raise ProviderPending('external_text_acceptance_unknown') from None
    if result.get('state') != 'completed':
        raise ProviderPending('external_text_acceptance_unknown')
    require(result.get('request_id') == request_id and result.get('workspace_id') == job['workspace_id']
            and result.get('profile_id') == profile.id and result.get('model_id') in profile.model.response_model_ids,
            'EXTERNAL_TEXT_RESULT_SCOPE')
    outcome = {'text': result['text'], 'usage': public_usage(result['usage'], result.get('provider_usage')), 'provenance': {
        'environment_profile': 'provider-staging', 'synthetic': False, 'live_vendor_qualified': False,
        'provider_id': profile.provider, 'provider_profile_id': profile.id, 'provider_profile_digest': profile.digest,
        'provider_request_id': request_id, 'model_id': result['model_id'], 'release_id': q['release_id'],
        'engine': q['route'], 'amount_minor': None, 'currency': 'USD', 'fiat_reconciling': True,
        'usage': result['usage'], 'finish_reason': result['finish_reason'],
        'response_sha256': hashlib.sha256(packed({'text': result['text'], 'usage': result['usage'], 'model_id': result['model_id']})).hexdigest()}}
    if result.get('provider_usage'):
        outcome['provenance']['provider_usage'] = result['provider_usage']
    return outcome


def purge(job_id, workspace_id, quote):
    gateway = runtime_for(quote)
    with gateway.connect() as conn:
        conn.execute('UPDATE operations SET response=NULL,expires=MIN(expires,?) WHERE workspace=? AND request=?',
                     (time.time(), workspace_id, job_id + '_external_text'))
    return True
