"""Two original MP4s only; explicit root opt-in to the pinned offline CPU decoder.

No generation, HTTP admission, database writes, source changes or job replay.
The decoder owns only its short-lived no-network/no-GPU sandbox containers.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = None
CLIENT_SHA = 'c2b222b328db55daa68c2c5fab44c81940c742146ba2238a2d3fde40fc6adee2'
DECODER_RUNTIME_SHA = None
DECODER_IMAGE = None


def need(value, code):
    if not value:
        raise RuntimeError(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source-sha256', 'verifier-sha256', 'execute-cpu-decode', 'sql-proof', 'sql-proof-sha256',
                'browser-output', 'plan', 'plan-sha256', 'harness', 'harness-sha256', 'expected-head', 'output',
                'baseline-sha256', 'original-output', 'original-plan', 'original-plan-sha256',
                'original-harness', 'original-harness-sha256', 'original-guard-code',
                'original-raw-sha256','original-report-sha256','original-journal-sha256',
                'root','evidence-root','runtime','runtime-sha256','system-identifier',
                'decoder-runtime','decoder-runtime-sha256','decoder-image'):
        parser.add_argument('--' + key, required=True)
    args = parser.parse_args()
    global ROOT, DECODER_RUNTIME_SHA, DECODER_IMAGE
    ROOT=Path(args.root);DECODER_RUNTIME_SHA=args.decoder_runtime_sha256;DECODER_IMAGE=args.decoder_image
    need(len(DECODER_RUNTIME_SHA)==64 and all(c in '0123456789abcdef' for c in DECODER_RUNTIME_SHA)
         and DECODER_IMAGE.startswith('sha256:') and len(DECODER_IMAGE)==71
         and all(c in '0123456789abcdef' for c in DECODER_IMAGE[7:]), 'EXPLICIT_DECODER_IMAGE_AND_RUNTIME_PIN')
    decoder_runtime=Path(args.decoder_runtime)
    need(decoder_runtime.is_absolute() and decoder_runtime.resolve()==decoder_runtime
         and decoder_runtime.is_relative_to(ROOT/'.data'),'SCOPED_DECODER_RUNTIME')
    os.umask(0o077)
    need(args.execute_cpu_decode == 'TWO_PINNED_CPU_VIDEO_DECODES_ONLY', 'EXPLICIT_CPU_DECODE_SCOPE')
    need(sha(Path(__file__).read_bytes()) == args.source_sha256, 'EXACT_REVIEWED_DECODE_SCRIPT')
    code = HERE / 'verify_combined.py'
    need(sha(code.read_bytes()) == args.verifier_sha256 == 'd6546bdf51c75cbe16eae20591c01d6cfa4a007e9c3d15a85ea94be97a75947c', 'EXACT_REVIEWED_CAMPAIGN_VERIFIER')
    spec = importlib.util.spec_from_file_location('original_campaign_readonly_contract', code)
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    verifier.configure_paths(args)
    h = verifier.helper()
    h.current_source(args.expected_head)
    sql_proof, _ = h.document(args.sql_proof, args.sql_proof_sha256)
    need(sql_proof.get('passed') is True and sql_proof.get('schema_version') == 'concurrent-native-main-combined-verification-v2',
         'ORIGINAL_SQL_ACCEPTANCE_REQUIRED')
    directory, raw, report, cases, evidence, original, continuation = verifier.browser(h, args)
    need(evidence == sql_proof['browser_evidence'], 'EXACT_SQL_BROWSER_RECEIPT_BINDING')
    need(not os.getenv('DOCKER_HOST') and not os.getenv('DOCKER_CONTEXT'), 'LOCAL_DECODER_DOCKER_CONTEXT_ONLY')
    need(sha((ROOT / 'services/asset_processing/client.py').read_bytes()) == CLIENT_SHA
         and sha((decoder_runtime).read_bytes()) == DECODER_RUNTIME_SHA, 'PINNED_CPU_DECODER_SOURCES_AND_RUNTIME')
    sys.path.insert(0, str(ROOT))
    from services.asset_processing.client import configuration, probe
    original = {key: os.environ.get(key) for key in ('TULSHE_PROFILE', 'TULSHE_DECODE_MODE', 'TULSHE_DECODE_RUNTIME_FILE', 'DOCKER_CONTEXT')}
    os.environ.update(TULSHE_PROFILE='cpu-dev', TULSHE_DECODE_MODE='host',
                      TULSHE_DECODE_RUNTIME_FILE=str(decoder_runtime), DOCKER_CONTEXT='default')
    results = {}
    try:
        need(configuration()['image_id'] == DECODER_IMAGE, 'PINNED_NO_GPU_NO_NETWORK_DECODER_IMAGE')
        for case_id in ('wave1-video', 'wave2-video'):
            row = cases[case_id]
            downloads = row['downloads']
            need(len(downloads) == 1, 'ONE_ORIGINAL_DOWNLOAD_PER_VIDEO')
            item = downloads[0]
            download_directory = Path(row['_download_directory'])
            path = download_directory / item['filename']
            need(path.parent == download_directory and path.resolve() == path, 'ORIGINAL_PRIVATE_DOWNLOAD_PATH')
            data = h.file_bytes(path, 128 * 1024 ** 2)
            need(len(data) == item['size_bytes'] and sha(data) == item['sha256']
                 and sql_proof['jobs'][case_id]['asset']['sha256'] == item['sha256'], 'EXACT_SQL_ACK_DOWNLOAD_BYTES')
            decoded = probe(path, count_frames=True, timeout=45, max_duration_seconds=5.1,
                            max_width=1280, max_height=720, max_tracks=2, max_frame_rate=24, max_frames=121)
            need(decoded.get('_sandbox', {}).get('full_decode') is True
                 and decoded['_sandbox']['image_id'] == DECODER_IMAGE and decoded['_sandbox']['network'] == 'none',
                 'ACTUAL_PINNED_FULL_CPU_DECODE')
            streams = decoded['streams']
            videos = [value for value in streams if value['codec_type'] == 'video']
            audio = [value for value in streams if value['codec_type'] == 'audio']
            need(len(streams) == 2 and len(videos) == len(audio) == 1, 'EXACT_AUDIO_VIDEO_TRACKS')
            v, a = videos[0], audio[0]
            need((v['width'], v['height'], v['codec_name'], int(v['nb_read_frames']), v['r_frame_rate'])
                 == (1280, 720, 'h264', 121, '24/1')
                 and (a['codec_name'], int(a['sample_rate']), int(a['channels'])) == ('aac', 44100, 2),
                 'EXACT_NATIVE720_CODECS_GEOMETRY_AUDIO')
            vd, ad = float(v['duration']), float(a['duration'])
            need(5 <= vd <= 5.1 and 4.9 <= ad <= 5.1 and abs(vd - ad) <= .1, 'EXACT_DURATION_AND_BOUNDED_AV_DRIFT')
            need(sha(h.file_bytes(path, 128 * 1024 ** 2)) == item['sha256'], 'ORIGINAL_DOWNLOAD_UNCHANGED')
            results[case_id] = {'sha256': item['sha256'], 'size_bytes': item['size_bytes'],
                'full_decode_passed': True, 'decoder_image': DECODER_IMAGE, 'probe': decoded,
                'human_quality_qualified': False, 'lip_sync_qualified': False}
    finally:
        for key, value in original.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    result = {'schema_version': 'concurrent-native-combined-original-download-full-decode-v2', 'passed': True,
        'source_head': args.expected_head, 'script_sha256': args.source_sha256,
        'sql_verification_sha256': args.sql_proof_sha256, 'browser_evidence': evidence,
        'cases': results, 'maximum_decoder_calls': 2, 'decoder_calls': len(results),
        'new_model_calls': 0, 'new_admission_posts': 0, 'database_writes': 0,
        'gpu_or_network_decode': False, 'human_quality_qualified': False}
    h.write_new(Path(args.output), result)
    print(json.dumps({'passed': True, 'output_sha256': sha(h.file_bytes(args.output)), 'decoder_calls': 2,
                      'new_model_calls': 0, 'database_writes': 0}, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'passed': False, 'error_class': type(error).__name__,
                          'original_files_preserved': True, 'new_model_calls': 0, 'database_writes': 0}), flush=True)
        raise SystemExit(2)
