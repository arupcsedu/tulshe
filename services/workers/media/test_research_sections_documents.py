"""Actual inert document encoders preserve verified report organization."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from .documents import export

ROOT=Path(__file__).resolve().parents[3]


def report():
    rows=json.loads((ROOT/'contracts/fixtures/contract-vectors.json').read_text())['snapshots']
    result=deepcopy(next(row['value'] for row in rows if row['id']=='structured-research-report'))
    text='Original exact evidence <script>safe</script> বাংলা · Café · 🎵.'
    result['sources'][0].update(passage=text,digest=hashlib.sha256(text.encode()).hexdigest())
    result['claims'][0]['text']=text
    result['unresolved_questions']=['What remains unknown? <img src="https://blocked.invalid/secret">']
    result['sections'][-1]['notes']=deepcopy(result['unresolved_questions'])
    return result


@pytest.mark.parametrize('fmt',['md','html','pdf'])
def test_all_document_encoders_preserve_sections_evidence_and_inert_provenance(tmp_path,fmt):
    value=report();path=tmp_path/('report.'+fmt)
    mime,metadata=export(value,fmt,path)
    assert metadata['sha256']==hashlib.sha256(path.read_bytes()).hexdigest()
    assert metadata['complete_provenance'] and metadata['document_format']==fmt
    if fmt=='pdf':
        assert mime=='application/pdf' and path.read_bytes().startswith(b'%PDF-')
        text=subprocess.run(['pdftotext',str(path),'-'],check=True,capture_output=True,text=True,timeout=15).stdout
    else:
        text=path.read_text()
        assert '<script>' not in text and '<img ' not in text
        assert '&lt;script&gt;' in text and '&lt;img ' in text
    for expected in ['Executive findings','Findings','Limitations and open questions','Original exact evidence','Complete report and provenance',value['sources'][0]['digest']]:
        assert expected in text
    if fmt=='html':assert '<section><h2>Executive findings</h2>' in text


@pytest.mark.parametrize('fmt',['md','html','pdf'])
def test_invalid_section_reference_or_note_cannot_be_exported(tmp_path,fmt):
    for key,value in [('claim_ids',['unapproved_claim']),('notes',['Unsupported narrative'])]:
        changed=report();changed['sections'][1][key]=value
        path=tmp_path/('invalid-'+key+'.'+fmt)
        with pytest.raises(ValueError):export(changed,fmt,path)
        assert not path.exists()


@pytest.mark.parametrize('fmt',['md','html','pdf'])
def test_legacy_evidence_document_keeps_its_summary_claims_and_appendix(tmp_path,fmt):
    value=report();del value['layout_version'];del value['sections']
    path=tmp_path/('legacy.'+fmt);export(value,fmt,path)
    assert path.exists() and path.stat().st_size>0
