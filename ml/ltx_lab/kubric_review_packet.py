"""Prepare source-video/caption review inputs, never human decisions."""
import argparse
from collections import Counter
import csv
import hashlib
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
import zipfile

from ml.ltx_lab.kubric import verify_import, file_sha, packed, digest


def _private(path, raw):
    with path.open('xb') as stream: stream.write(raw)
    path.chmod(0o600)


def _notices(root, manifest, output):
    """Copy the already verified license and preserve publisher attribution."""
    source = manifest['source']; documents = source['documents']
    snapshots = {}
    for name in ('README.md', 'CC-BY-4.0.txt'):
        claim = documents[name]; path = root / claim['path']
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('REVIEW_SOURCE_DOCUMENT_SCOPE')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != claim['sha256']:
            raise ValueError('REVIEW_SOURCE_DOCUMENT_CHANGED')
        snapshots[name] = raw
    readme = snapshots['README.md'].decode()
    citations = re.findall(r'```(?:bibtex)?\s*\n(@inproceedings\{.*?\n\})\s*\n```', readme, flags=re.DOTALL)
    if (len(citations) != 2 or 'vanhoorick2026anyview' not in citations[0]
            or 'greff2022kubric' not in citations[1]
            or 'CC BY 4.0' not in readme
            or source['license'] != 'CC-BY-4.0'):
        raise ValueError('REVIEW_UPSTREAM_ATTRIBUTION_UNAVAILABLE')
    authors = re.search(r'author=\{([^}]+)\}', citations[0])
    if not authors: raise ValueError('REVIEW_UPSTREAM_ATTRIBUTION_UNAVAILABLE')
    notice = '''# Attribution, license and changes

The source clips and camera arrays in this packet come from **Kubric-5D**,
published by the AnyView authors through Toyota Research Institute (TRI-ML).
The publisher identifies the published dataset archives as **Creative Commons
Attribution 4.0 International (CC BY 4.0)**.

- Dataset source: https://github.com/TRI-ML/Kubric-5D
- AnyView project: https://tri-ml.github.io/AnyView/
- License: https://creativecommons.org/licenses/by/4.0/
- Full unchanged license text: [Licenses/CC-BY-4.0.txt](Licenses/CC-BY-4.0.txt)

The exact dataset citation and author attribution below are preserved from the
verified publisher README. Dataset authors, in the publisher's BibTeX form:

''' + authors.group(1) + '''

## Changes made by Tulshe

Tulshe selected twelve validation examples, prepared geometry-only captions and
camera labels, and organized this review packet. Files named source-container.mp4
and source-camera.npz are unchanged byte copies, checked against the imported
source hashes. The 17/49-frame derivatives select the first ordered source
frames, reinterpret their presentation timestamps on the explicitly declared
24Hz metadata timeline and encode lossy H264 CRF18 review copies. They do not use
an fps duplication filter. The source containers actually play at 10fps; the
publisher metadata declares 24Hz. These timing interpretations and new captions
are Tulshe changes, not statements supplied or endorsed by the dataset authors.

Captions and camera labels remain subject to independent review. Human review
forms are blank. No author endorsement, model improvement, camera metric
qualification or adapter release approval is implied by this packet.

Keep the source attribution, license link/text and change notices with copies or
adaptations. The original dataset license remains applicable to the supplied
data. The publisher's generation code has separate CC BY-NC 4.0/component terms;
that generation code is not included or executed by this packet.

## Publisher-requested citations

''' + '\n\n'.join('```bibtex\n' + citation + '\n```' for citation in citations) + '\n'
    licenses = output / 'Licenses'; licenses.mkdir(mode=0o700)
    _private(licenses / 'CC-BY-4.0.txt', snapshots['CC-BY-4.0.txt'])
    _private(output / 'NOTICE.md', notice.encode())
    provenance = {'schema_version': 'kubric-review-source-notices-v1',
        'dataset_url': 'https://github.com/TRI-ML/Kubric-5D',
        'repository_revision': source['repository_revision'],
        'archive_url': source['url'], 'archive_sha256': source['sha256'],
        'data_license': source['license'],
        'source_documents': {name: {key: documents[name][key] for key in ('url', 'sha256')}
                             for name in ('README.md', 'CC-BY-4.0.txt')}}
    _private(output / 'source-provenance.json', packed(provenance))
    return {'attribution_path': 'NOTICE.md', 'attribution_sha256': file_sha(output / 'NOTICE.md'),
        'license_path': 'Licenses/CC-BY-4.0.txt',
        'license_sha256': file_sha(licenses / 'CC-BY-4.0.txt'),
        'provenance_path': 'source-provenance.json',
        'provenance_sha256': file_sha(output / 'source-provenance.json')}


def _select(records):
    grouped = {}
    for row in records:
        grouped.setdefault(row['camera_windows']['17']['motion_class'], []).append(row)
    for rows in grouped.values():
        rows.sort(key=lambda row: digest({'sample': row['sample_id'], 'selection_seed': 1729}))
    selected = []; used = set(); scene_counts = Counter()
    categories = sorted(grouped)
    # Include rare classes before common ones, then round-robin; max two views
    # per scene so twelve examples are not twelve correlated views of one scene.
    categories.sort(key=lambda name: (len(grouped[name]), name))
    while len(selected) < 12:
        added = False
        for category in categories:
            candidates = [r for r in grouped[category]
                if r['sample_id'] not in used and scene_counts[r['group_id']] < 2]
            if candidates:
                row = candidates[0]; selected.append(row); used.add(row['sample_id'])
                scene_counts[row['group_id']] += 1; added = True
            if len(selected) == 12: break
        if not added: break
    if len(selected) != 12: raise ValueError('REVIEW_PACKET_DIVERSITY_UNAVAILABLE')
    return selected


def _probe(ffprobe, path, expected_count, expected_rate):
    value = json.loads(subprocess.run([str(ffprobe), '-v', 'error', '-count_frames',
        '-show_entries', 'stream=width,height,nb_read_frames,avg_frame_rate',
        '-of', 'json', str(path)], check=True, capture_output=True, timeout=30).stdout)
    streams = value['streams']
    if len(streams) != 1 or streams[0]['nb_read_frames'] != str(expected_count) or streams[0]['avg_frame_rate'] != expected_rate:
        raise ValueError('REVIEW_PACKET_DERIVATIVE_TIMING')
    return streams[0]


def build(root, import_id, output, ffmpeg, ffprobe):
    root, output = Path(root), Path(output)
    manifest = verify_import(root, import_id)
    rows = [json.loads(line) for line in (root / manifest['splits']['validation']['records_file']).read_bytes().splitlines()]
    if any(row['split'] != 'validation' for row in rows): raise ValueError('REVIEW_VALIDATION_ONLY')
    selected = _select(rows)
    if output.exists(): raise ValueError('REVIEW_PACKET_EXISTS')
    output.mkdir(mode=0o700, parents=True)
    notices = _notices(root, manifest, output)
    entries = []; cards = []; review_rows = []
    for row in selected:
        ident = row['sample_id']; folder = output / ident; folder.mkdir(mode=0o700)
        original = folder / 'source-container.mp4'
        shutil.copyfile(root / row['video'], original); original.chmod(0o600)
        if file_sha(original) != row['provenance']['video_sha256']:
            raise ValueError('REVIEW_SOURCE_CHANGED')
        shutil.copyfile(root / row['pose'], folder / 'source-camera.npz')
        (folder / 'source-camera.npz').chmod(0o600)
        paths = {'source': f'{ident}/source-container.mp4', 'pose': f'{ident}/source-camera.npz'}
        captions = {}
        for count in [17, 49]:
            derivative = folder / f'metadata-24hz-{count}frames.mp4'
            command = [str(ffmpeg), '-nostdin', '-v', 'error', '-xerror', '-threads', '1',
                '-i', str(root / row['video']), '-an', '-vf', 'settb=expr=1/24,setpts=N',
                '-frames:v', str(count), '-r', '24', '-fps_mode', 'cfr',
                '-c:v', 'libx264', '-preset', 'fast', '-crf', '18', '-threads', '1',
                '-movflags', '+faststart', str(derivative)]
            subprocess.run(command, capture_output=True, check=True, timeout=60)
            derivative.chmod(0o600); _probe(ffprobe, derivative, count, '24/1')
            camera = row['camera_windows'][str(count)]
            caption = row['caption_minimal'] + ' ' + camera['caption']
            captions[str(count)] = {'caption': caption, 'camera_label': camera,
                'path': f'{ident}/{derivative.name}', 'sha256': file_sha(derivative),
                'transformation': 'ordered-first-N-frames;settb=1/24,setpts=N;24Hz-H264-CRF18;no-fps-filter'}
            review_rows.append({'sample_id': ident, 'frames': count, 'reviewer_id': '',
                'source_accessible': '', 'caption_supported': '', 'camera_label_supported': '',
                'timing_policy_understood': '', 'object_motion_confounded': '',
                'factual_corrections': '', 'notes': '', 'decision': ''})
        item = {'sample_id': ident, 'group_id': row['group_id'], 'split': 'validation',
            'source_container_frame_rate': row['container_frame_rate'],
            'source_frame_count': 60, 'metadata_frame_rate': row['frame_rate'],
            'source': paths, 'windows': captions, 'source_provenance': row['provenance']}
        _private(folder / 'captions-and-provenance.json', packed(item))
        entries.append(item)
        cards.append('<article><h2>' + html.escape(ident) + '</h2><p>Unmodified source container: '
            + html.escape(row['container_frame_rate']) + ' fps; metadata timeline: 24 Hz.</p>'
            + '<video controls preload="none" src="' + paths['source'] + '"></video>'
            + ''.join('<h3>' + str(n) + ' ordered frames at metadata 24 Hz</h3><video controls preload="none" src="'
                + captions[str(n)]['path'] + '"></video><p>' + html.escape(captions[str(n)]['caption'])
                + '</p><p>Geometry label: ' + html.escape(captions[str(n)]['camera_label']['motion_class']) + '</p>'
                for n in [17, 49]) + '</article>')
    with (output / 'review-blank.csv').open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(review_rows[0])); writer.writeheader(); writer.writerows(review_rows)
    (output / 'review-blank.csv').chmod(0o600)
    _private(output / 'review-blank.json', packed({'schema_version': 'kubric-camera-caption-review-v1',
        'reviewer_id': None, 'reviewer_attestation': None, 'reviewed_at': None,
        'dataset_manifest_digest': manifest['manifest_digest'], 'items': [
            {**row, 'decision': None} for row in review_rows], 'overall_decision': None}))
    rubric = '''# Kubric source camera/caption review

This is a source-data review packet, not proof that a fine-tuned model is better.
Read NOTICE.md for publisher attribution, original/derivative changes and the
CC BY 4.0 terms. The unchanged license is in Licenses/CC-BY-4.0.txt and source
document URLs/hashes are in source-provenance.json. Keep these notices with copies.
All twelve examples come from validation, across independent scene groups; no
sealed test clips were used. No reviewer decisions have been supplied.

For each example, inspect the original source and both normalized windows.
The source MP4 container plays 60 frames at 10fps, whereas its published metadata
declares 24Hz. Derivatives retain the first 17 or 49 ordered frames and change
presentation timestamps explicitly to 24Hz; there is no fps duplication filter.
The original file is unmodified; H264 derivatives are lossy review copies.

Fill one row per window in review-blank.csv or review-blank.json. Record your
reviewer/account ID, whether the media opened, and yes/no/uncertain for caption
support, camera-label support, timing-policy understanding, and object-motion
confounding. Correct unsupported words and document uncertainty. Use decision
approve/reject/needs-correction; do not approve a caption from its numeric label
alone. Leave unavailable assessments blank and explain why. The final identity
attestation must be made by the human reviewer, never by an agent.

Distinguish movement of foreground objects from the camera/background. Check
clockwise/counterclockwise conventions (viewed from above), radial movement,
elevation and orientation. World units are not metric meters. Original generator
trajectory names and object asset identities are unavailable in published data.
Specific object descriptions were intentionally omitted; propose accurate
visible captions if needed. Also flag cuts, blur, missing content and misleading
or overly vague descriptions.

The CPU ORB/essential-matrix diagnostic is unqualified: it has low type/direction
accuracy, depends on known or assumed intrinsics, cannot guarantee background
versus moving-object separation, and uses ground-truth initial world alignment
only during calibration. This validation cohort has no focal-length-change
examples, so zoom behavior remains untested. These labels do not qualify a
generated-video release metric or numerical-trajectory conditioning.

This packet does not replace independent blinded baseline/candidate preference
review, powered held-out evaluation, complete technique runs or release rights.
'''
    _private(output / 'README.md', rubric.encode())
    document = '<!doctype html><html><head><meta charset="utf-8"><title>Kubric source review</title>'
    document += '<style>body{font:16px system-ui;margin:24px;max-width:1100px}article{border-top:1px solid #aaa;margin-top:32px}video{width:320px;max-width:100%}</style></head><body>'
    document += '<h1>Kubric source camera/caption review</h1><p>Read README.md; human verdicts are blank. This packet does not evaluate a trained adapter.</p><p><a href="NOTICE.md">Source attribution and derivative changes</a> · <a href="Licenses/CC-BY-4.0.txt">CC BY 4.0 license</a></p>'
    document += ''.join(cards) + '</body></html>'
    _private(output / 'index.html', document.encode())
    inventory = {str(p.relative_to(output)): {'sha256': file_sha(p), 'size_bytes': p.stat().st_size}
                 for p in sorted(output.rglob('*')) if p.is_file()}
    packet = {'schema_version': 'kubric-camera-caption-review-packet-v1',
        'dataset_manifest_digest': manifest['manifest_digest'], 'source_split': 'validation_only',
        'test_examples': 0, 'examples': len(entries), 'scene_groups': len({r['group_id'] for r in selected}),
        'review_windows': len(review_rows), 'human_verdicts_supplied': 0,
        'notices': notices,
        'selected_sample_ids': [r['sample_id'] for r in selected],
        'selection_policy': 'deterministic-class-balanced-roundrobin;max2-per-scene;seed1729',
        'source_script_sha256': file_sha(Path(__file__)), 'ffmpeg_sha256': file_sha(Path(ffmpeg)),
        'ffprobe_sha256': file_sha(Path(ffprobe)), 'files': inventory}
    packet['packet_digest'] = digest(packet)
    _private(output / 'packet.json', packed(packet))
    zip_path = output.with_suffix('.zip')
    with zipfile.ZipFile(zip_path, 'x', compression=zipfile.ZIP_STORED) as zipped:
        for p in sorted(output.rglob('*')):
            if p.is_file(): zipped.write(p, str(p.relative_to(output)))
    zip_path.chmod(0o600)
    return {'directory': str(output), 'archive': str(zip_path), 'archive_sha256': file_sha(zip_path),
        'packet_digest': packet['packet_digest'], 'examples': len(entries),
        'scene_groups': packet['scene_groups'], 'review_windows': len(review_rows),
        'human_verdicts_supplied': 0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True); parser.add_argument('--import-id', required=True)
    parser.add_argument('--output', required=True); parser.add_argument('--ffmpeg', required=True)
    parser.add_argument('--ffprobe', required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.root, args.import_id, args.output, args.ffmpeg, args.ffprobe), indent=2))
