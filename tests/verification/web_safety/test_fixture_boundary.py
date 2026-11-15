"""Fixture launch guards run before any SQL connection or application import."""
import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('isolated_safety_fixture',Path(__file__).with_name('fixture.py'))
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)

def test_existing_private_receipts_refuse_before_sql(tmp_path,monkeypatch):
    root=tmp_path/'fixture';root.mkdir();(root/'stopped.json').write_text('{}')
    monkeypatch.setattr(fixture.psycopg,'connect',lambda *a,**k:pytest.fail('Unexpected SQL connection'))
    with pytest.raises(ValueError,match='new empty fixture root'):fixture.main(['--root',str(root)])

def test_unallocated_port_refuses_before_sql_or_directory_creation(tmp_path,monkeypatch):
    monkeypatch.setattr(fixture.psycopg,'connect',lambda *a,**k:pytest.fail('Unexpected SQL connection'))
    root=tmp_path/'fixture'
    with pytest.raises(ValueError,match='port8022 only'):fixture.main(['--root',str(root),'--port','8000'])
    assert not root.exists()
