"""Read-only independent CPU export proof; never admits a job or calls a model."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import wave

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def main():
    os.environ.update(json.loads((ROOT / '.data/runtime-env.json').read_text()))
    from services.api.db import transaction
    from services.asset_processing.client import probe, configuration
    private = ROOT / '.data/music120-proof'
    receipt = json.loads((private / 'editor.json').read_text())
    report_path = private / 'editor-fixed-results.json'
    report = json.loads(report_path.read_text())
    if report['stats']['expected'] != 1 or report['stats']['unexpected'] or report['stats']['skipped'] or report['errors']:
        raise ValueError('Actual unconditional CPU editor browser pass absent')
    path = private / 'editor.wav'
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if sha != receipt['manifest']['sha256'] or path.stat().st_size != receipt['manifest']['size_bytes']:
        raise ValueError('Export download differs from canonical manifest')
    with wave.open(str(path), 'rb') as wav:
        frames, rate, channels, width = wav.getnframes(), wav.getframerate(), wav.getnchannels(), wav.getsampwidth()
        pcm = wav.readframes(frames)
        if (frames, rate, channels, width, wav.getcomptype(), len(pcm)) != (240000, 48000, 2, 2, 'NONE', 960000) or wav.readframes(1):
            raise ValueError('Complete exact 5s stereo PCM export absent')
    source = private / 'instrumental-120.wav'
    with wave.open(str(source), 'rb') as wav:
        wav.setpos(48000)
        if wav.readframes(240000) != pcm:
            raise ValueError('Master excerpt changed original PCM')
    full = probe(path, timeout=60, max_duration_seconds=5, max_tracks=1)
    if full.get('_sandbox', {}).get('image_id') != configuration()['image_id'] or full['_sandbox'].get('full_decode') is not True:
        raise ValueError('Pinned full isolated CPU decode absent')
    with transaction() as c:
        job = c.execute('SELECT id,state,charge_state,max_credits,charged_credits,released_credits,payload FROM jobs WHERE id=%s', (receipt['job_id'],)).fetchone()
        payload = job.pop('payload')
        if (job['state'], job['charge_state'], job['max_credits'], job['charged_credits'], job['released_credits'], payload['route']) != ('completed', 'settled', 5, 5, 0, 'editor-export'):
            raise ValueError('Canonical CPU export accounting differs')
        settlements = c.execute("SELECT count(*)n FROM journals WHERE job_id=%s AND kind IN ('settle','release')", (receipt['job_id'],)).fetchone()['n']
        outbox = c.execute('SELECT attempts,done,lease_until FROM outbox WHERE job_id=%s', (receipt['job_id'],)).fetchone()
        intents = c.execute('SELECT count(*)n FROM inference_attempts WHERE job_id=%s', (receipt['job_id'],)).fetchone()['n']
        purges = c.execute('SELECT count(*)n FROM runtime_purges WHERE job_id=%s', (receipt['job_id'],)).fetchone()['n']
        source_row = c.execute('SELECT status,size_bytes,checksum FROM assets WHERE id=%s', (receipt['source_asset_id'],)).fetchone()
        held = c.execute('SELECT COALESCE(sum(held),0)n FROM credit_lots WHERE workspace_id=%s', (receipt['workspace_id'],)).fetchone()['n']
        actor_jobs = c.execute("SELECT count(*)n FROM jobs WHERE workspace_id=%s AND payload->>'route'='editor-export'", (receipt['workspace_id'],)).fetchone()['n']
        if settlements != 1 or outbox['attempts'] != 1 or not outbox['done'] or outbox['lease_until'] is not None or intents or purges or held or actor_jobs != 1:
            raise ValueError('Exactly one CPU-only settled/drained export not established')
        if (source_row['status'], source_row['size_bytes'], source_row['checksum']) != ('ready', receipt['source_size_bytes'], receipt['source_sha256']):
            raise ValueError('Canonical original source changed')
    failed_report = private / 'editor-results.json'
    result = {'schema_version': '1.0.0', 'observed_at': datetime.now(timezone.utc).isoformat(), 'passed': True, 'scope': 'One actual CPU-only 5s WAV excerpt from the existing 23MB 120s generated asset; no new model call or large source upload.', 'browser': receipt, 'independent_decode': {'sha256': sha, 'size_bytes': path.stat().st_size, 'frames': frames, 'sample_rate': rate, 'channels': channels, 'duration_seconds': frames / rate, 'original_pcm_excerpt_exact': True, 'isolated_probe': full}, 'canonical': {'job': job, 'settlement_journals': settlements, 'outbox': outbox, 'inference_intents': intents, 'runtime_purges_not_applicable': purges == 0, 'wallet_held_credits': held, 'actor_editor_export_jobs': actor_jobs, 'original_source': source_row}, 'harness_history': [{'path': str(failed_report.relative_to(ROOT)), 'sha256': hashlib.sha256(failed_report.read_bytes()).hexdigest(), 'outcome': 'Initial exact Master audio label selector timed out before export POST; no product or model failure. Existing cover was reused in corrected fixture.'}], 'browser_report': {'path': str(report_path.relative_to(ROOT)), 'sha256': hashlib.sha256(report_path.read_bytes()).hexdigest(), 'stats': report['stats']}}
    output = ROOT / 'artifacts/verification/media-envelopes/music120/editor-reuse.json'
    output.write_text(json.dumps(result, indent=2, default=str) + '\n')
    print(json.dumps({'passed': True, 'job': receipt['job_id'], 'duration_seconds': frames / rate, 'settlements': settlements, 'new_model_intents': intents, 'held': held}))


if __name__ == '__main__':
    main()
