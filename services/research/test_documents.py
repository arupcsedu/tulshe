"""Real local byte/excerpt mechanics, with no service/model/database runtime."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import hashlib

import pytest

from . import documents
from .engine import ResearchError,verify_report

NOW=datetime(2026,11,25,tzinfo=timezone.utc)


def document(raw=b'Solar output is 40 megawatts.\r\n',ident='asset_one',filename='private-note.txt'):
    return {'id':ident,'checksum':hashlib.sha256(raw).hexdigest(),'size_bytes':len(raw),
            'mime_type':'text/plain','expires_at':(NOW+timedelta(days=1)).isoformat(),
            'filename':filename,'content':raw}


def run(docs=None,question='solar',mode='research_brief',**kwargs):
    return documents.run_document_research(question,mode,[document()] if docs is None else docs,now=lambda:NOW,**kwargs)


def test_original_bom_unicode_crlf_and_exact_byte_source_identity():
    raw='\ufeffSolar বাংলা · Café · 🎵 evidence.\r\nSecond line.\n'.encode()
    item=document(raw);report=run([item]);source=report['sources'][0]
    assert source['passage'].encode()==raw[source['start_byte']:source['end_byte']]==raw
    assert source['start_byte']==0 and source['end_byte']==len(raw)
    assert source['full_asset_sha256']==item['checksum'] and source['filename']==item['filename']
    assert source['url']==f"workspace-text:{item['id']}#bytes=0-{len(raw)}"
    assert source['digest']==hashlib.sha256(raw).hexdigest()
    verify_report(report,allow_workspace_sources=True)
    with pytest.raises(ResearchError):verify_report(report)
    with pytest.raises(ResearchError):verify_report(report,allowed_hosts={'en.wikipedia.org'})


def test_budget_is_honest_document_bytes_and_characters_only():
    item=document();report=run([item]);budget=report['budget']
    assert budget=={'kind':'workspace_text','documents_used':1,'documents_limit':8,
        'input_bytes_used':len(item['content']),'input_bytes_limit':1048576,
        'captured_passages_used':1,'captured_passages_limit':12,
        'captured_chars_used':len(report['sources'][0]['passage']),'captured_chars_limit':19200}
    assert not any(name in budget for name in ('searches_used','pages_used','tokens_used'))
    assert report['coverage']=='partial' and report['qualification']['llm_synthesis'] is False
    assert report['audit']['model_calls']==report['audit']['search_calls']==report['audit']['provider_calls']==0


@pytest.mark.parametrize('question',['','  ','\x00','solar\ud800','x'*7873])
def test_invalid_question_rejects_without_any_external_work(question):
    with pytest.raises(ResearchError):run(question=question)


def test_question_utf8_byte_limit_is_inclusive():
    assert run(question='x'*7872)['coverage']=='none'
    assert run(question='ক'*2624)['coverage']=='none'
    with pytest.raises(ResearchError):run(question='ক'*2625)


@pytest.mark.parametrize('raw',[b'\xff',b'solar\x00evidence'])
def test_non_utf8_and_nul_documents_are_not_text(raw):
    with pytest.raises(ResearchError):run([document(raw)])


@pytest.mark.parametrize('fault',['empty-list','nine','oversized','aggregate','checksum','size','mime','expired','duplicate','filename'])
def test_original_input_authority_and_hard_bounds(fault):
    docs=[document()]
    if fault=='empty-list':docs=[]
    elif fault=='nine':docs=[document(ident='asset_'+str(i)) for i in range(9)]
    elif fault=='oversized':docs=[document(b'x'*262145)]
    elif fault=='aggregate':docs=[document(b'x'*262144,ident='asset_'+str(i)) for i in range(5)]
    elif fault=='checksum':docs[0]['checksum']='0'*64
    elif fault=='size':docs[0]['size_bytes']=True
    elif fault=='mime':docs[0]['mime_type']='application/pdf'
    elif fault=='expired':docs[0]['expires_at']=NOW.isoformat()
    elif fault=='duplicate':docs*=2
    else:docs[0]['filename']='\ud800'
    with pytest.raises(ResearchError):run(docs)


def test_file_and_aggregate_byte_boundaries_are_inclusive():
    raw=b'solar '+b'x'*(262144-6)
    docs=[document(raw,ident='asset_'+str(i)) for i in range(4)]
    report=run(docs)
    assert report['budget']['input_bytes_used']==1048576 and report['budget']['documents_used']==4
    # Copied identical content is evidence once, never independent support.
    assert len(report['sources'])==1


@pytest.mark.parametrize('mode,maximum',[('research_brief',12),('deep_research',24)])
def test_captured_passage_limits_and_every_original_offset(mode,maximum):
    raw=''.join(f'Solar marker {i:03d} '+('α'*900)+'\r\n' for i in range(40)).encode()
    item=document(raw);report=run([item],mode=mode)
    assert len(report['sources'])==maximum
    assert report['budget']['captured_passages_limit']==maximum
    for source in report['sources']:
        assert len(source['passage'])<=1600
        assert source['passage'].encode()==raw[source['start_byte']:source['end_byte']]
    verify_report(report,allow_workspace_sources=True)


def test_matching_documents_are_represented_before_extra_passages():
    docs=[document(('Solar '+('x '*800)+'Solar next').encode(),ident='asset_one'),
          document(b'Solar evidence in a second document.',ident='asset_two')]
    report=run(docs)
    assert [source['asset_id'] for source in report['sources'][:2]]==['asset_one','asset_two']


def test_no_match_empty_document_and_precancel_deliver_no_usable_finding():
    assert run(question='unfindable neutronium')['coverage']=='none'
    with pytest.raises(ResearchError):run([document(b'')])
    assert run([document(b' \r\n')])['claims']==[]
    report=run(cancelled=lambda:True)
    assert report['claims']==[] and report['completion_reason']=='cancelled'
    assert report['sections'][-1]['kind']=='limitations'


def test_local_actual_date_patterns_reuse_bounded_discrepancy_flags():
    report=run([document(b'Example Observatory was founded in 1901.',ident='asset_one'),
                document(b'Example Observatory was founded in 1902.',ident='asset_two')],question='Observatory')
    assert all(source['conflict'] for source in report['sources'])
    assert any(section['kind']=='discrepancies' for section in report['sections'])
    assert report['qualification']['independent_corroboration'] is False


@pytest.mark.parametrize('fault',['range','uri','full-sha','passage','digest','id','filename','expiry','extra'])
def test_local_metadata_tamper_fails_without_fetch(fault):
    report=run();source=report['sources'][0]
    if fault=='range':source['start_byte']=True
    elif fault=='uri':source['url']='https://evidence.example.test/fake'
    elif fault=='full-sha':source['full_asset_sha256']='not-a-hash'
    elif fault=='passage':source['passage']='Invented text'
    elif fault=='digest':source['digest']='0'*64
    elif fault=='id':source['id']='unbound'
    elif fault=='filename':source['filename']='different.txt'
    elif fault=='expiry':source['expires_at']=source['retrieved_at']
    else:source['extra']='not-public-policy'
    with pytest.raises(ResearchError):verify_report(report,allow_workspace_sources=True)


def test_component_pins_bind_loaded_source_and_detach_return_value(monkeypatch):
    pins=documents.component_pins()
    assert set(pins)=={'version','pipeline_release_id','pipeline_digest','verifier','source_scope'}
    monkeypatch.setattr(documents,'Path',lambda *_a,**_k:pytest.fail('Loaded source must not be re-advertised'))
    pins['pipeline_digest']='0'*64
    assert documents.component_pins()['pipeline_digest']!='0'*64
