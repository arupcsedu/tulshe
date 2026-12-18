import json
import pytest

from . import kubric_review_packet as packet


def test_packet_selection_retains_rare_motion_and_limits_correlated_views():
    rows = [{'sample_id': f'scene{i:02}-view{j}', 'group_id': f'scene{i:02}',
             'camera_windows': {'17': {'motion_class': 'orbit' if i == j == 0 else
                 'static' if i % 3 == 0 else 'radial' if i % 3 == 1 else 'mixed'}}}
            for i in range(12) for j in range(4)]
    selected = packet._select(rows)
    assert selected == packet._select(list(reversed(rows)))
    assert len({row['sample_id'] for row in selected}) == 12
    assert rows[0] in selected
    groups = [row['group_id'] for row in selected]
    assert all(groups.count(group) <= 2 for group in set(groups))


def test_review_packet_rejects_training_or_test_records(tmp_path, monkeypatch):
    records = tmp_path / 'validation.jsonl'
    records.write_text(json.dumps({'split': 'test'}) + '\n')
    monkeypatch.setattr(packet, 'verify_import', lambda *_: {
        'splits': {'validation': {'records_file': 'validation.jsonl'}}})
    output = tmp_path / 'packet'
    with pytest.raises(ValueError, match='VALIDATION_ONLY'):
        packet.build(tmp_path, 'unused', output, 'ffmpeg', 'ffprobe')
    assert not output.exists()


def test_review_files_cannot_overwrite_existing_human_inputs(tmp_path):
    target = tmp_path / 'review.json'
    packet._private(target, b'{"human":"original"}')
    with pytest.raises(FileExistsError): packet._private(target, b'{}')
    assert target.read_bytes() == b'{"human":"original"}'
    assert target.stat().st_mode & 0o777 == 0o600
