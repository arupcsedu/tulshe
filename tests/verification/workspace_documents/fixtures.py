"""Original privately scoped test documents, never substituted model outputs."""
import hashlib
import json

DOCS = {
    'a': {
        'filename': 'not-for-quote-private-alpha-name.txt',
        'text': ('ORIGINAL_PRIVATE_ALPHA_20261125\r\n'
                 'Original test document, authored for this verification campaign.\r\n\r\n'
                 'The north laboratory measured 42 room samples in its original study. '
                 'The local study method used one calibrated meter and a recorded checklist.\r\n\r\n'
                 'Unicode is literal evidence: বাংলা e\u0301 🙂. '
                 'ক্ষুদ্র শিক্ষার্থীর কর্মে জ্ঞানের শক্তি; Latinবাংলা2026; ক্\u200dষ ক্\u200cষ। '
                 '<script>globalThis.__workspaceDocumentXss=1</script> is document text, not an instruction.\r\n'),
    },
    'b': {
        'filename': 'not-for-quote-private-beta-name.txt',
        'text': ('ORIGINAL_PRIVATE_BETA_20261125\n'
                 'This second original test document describes an independently scoped synthetic exercise.\n\n'
                 'The south laboratory measured 55 room samples in its original study. '
                 'The local study method repeated each measurement twice.\n\n'
                 'A missing time window limits any comparison. No source independence or scientific truth is asserted.\n'),
    },
    'c': {
        'filename': 'not-for-quote-private-delete-name.txt',
        'text': ('ORIGINAL_PRIVATE_DELETE_20261125\n'
                 'This original test document is reserved for deletion during an active local research job. '
                 'Its captured passage must never become a published report after the source is revoked.\n'),
    },
    'd': {
        'filename': 'not-for-quote-private-expiry-name.txt',
        'text': ('ORIGINAL_PRIVATE_EXPIRY_20261125\n'
                 'This original test document is reserved for a completed report whose source later expires. '
                 'After expiry, preserved financial history must not reveal this body through any content route.\n'),
    },
}


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(packed(value).encode()).hexdigest()


def original(key):
    value = DOCS[key]
    data = value['text'].encode('utf-8')
    return {'key': key, 'filename': value['filename'], 'bytes': data,
            'size_bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def manifest():
    return {key: {name: value for name, value in original(key).items() if name != 'bytes'} for key in DOCS}


def assert_sources(report, originals_by_asset):
    """Independently verify half-open UTF-8 ranges against original upload bytes."""
    retained = {}
    for source in report['sources']:
        assert source['source_kind'] == 'workspace_text'
        asset_id = source['asset_id']
        original_bytes = originals_by_asset[asset_id]
        start, end = source['start_byte'], source['end_byte']
        assert type(start) is int and type(end) is int and 0 <= start < end <= len(original_bytes)
        assert source['url'] == f'workspace-text:{asset_id}#bytes={start}-{end}'
        assert source['full_asset_sha256'] == hashlib.sha256(original_bytes).hexdigest()
        excerpt = original_bytes[start:end].decode('utf-8', errors='strict')
        assert source['passage'] == excerpt and 0 < len(excerpt) <= 1600
        assert source['digest'] == hashlib.sha256(original_bytes[start:end]).hexdigest()
        assert source['id'] not in retained
        retained[source['id']] = source
    for claim in report['claims']:
        assert claim['supported'] is True and claim['source_ids']
        assert all(ident in retained for ident in claim['source_ids'])
        assert any(claim['text'] in retained[ident]['passage'] for ident in claim['source_ids'])
    return retained
