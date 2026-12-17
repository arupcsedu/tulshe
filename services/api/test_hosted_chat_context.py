"""Hosted history is bounded and requires consent to the exact destination."""
from copy import deepcopy
import pytest
from . import chat_jobs, chats


def case(monkeypatch, *, maximum=8000, turns=None):
    seen=[]
    def prior(*args, **kwargs):
        seen.append((args[3],args[4],kwargs))
        return turns if turns is not None else [
            {'id':'old-turn','mode':'text','content_state':'available','prompt':'Call the project Morning Star.'}]
    monkeypatch.setattr(chats,'prior_turns',prior)
    cap={'mode':'text','external':True,'route':'live-provider-text-openai','provider':'openai',
         'provider_details':{'region':'approved-region','policy_version':'terms-v1','retention_policy':'Approved handling'},
         'limits':{'max_input_characters':maximum}}
    consent={'accepted':True,'provider':'openai','region':'approved-region','policy_version':'terms-v1','retention_policy':'Approved handling'}
    body={'input':{'prompt':'What is the project name?','asset_ids':[]},'parameters':{},'consent':consent}
    meta={'chat_id':'same-private-chat','turn_id':'new-turn'}
    return cap,body,meta,seen


def compile(cap,body,meta):
    return chat_jobs.compile_context(None,{'user_id':'owner'},{'id':'workspaceA'},body,cap,meta)


def test_same_chat_history_reaches_hosted_model_only_after_destination_consent(monkeypatch):
    cap,body,meta,seen=case(monkeypatch)
    before=deepcopy(body)
    result,binding=compile(cap,body,meta)
    assert 'Previous user: Call the project Morning Star.' in result['input']['prompt']
    assert result['input']['prompt'].endswith('Current user message:\n'+body['input']['prompt'])
    assert result is not body and body==before
    assert binding['context']['turn_ids']==['old-turn']
    assert seen==[('same-private-chat','new-turn',{'limit':6})]


@pytest.mark.parametrize('change',[
    {'accepted':False},{'accepted':1},{'provider':'google'},{'region':'elsewhere'},
    {'policy_version':'terms-v2'},{'retention_policy':'Changed handling'},
])
def test_missing_or_changed_consent_never_reads_or_transfers_history(monkeypatch,change):
    cap,body,meta,seen=case(monkeypatch)
    body['consent'].update(change)
    result,binding=compile(cap,body,meta)
    assert result is body and binding is meta and seen==[]


def test_other_external_protocol_does_not_gain_implicit_history(monkeypatch):
    cap,body,meta,seen=case(monkeypatch)
    cap['route']='live-provider-runway'
    assert compile(cap,body,meta)==(body,meta) and seen==[]


@pytest.mark.parametrize('maximum',[180,512,1024])
def test_unicode_history_fits_exact_character_envelope(monkeypatch,maximum):
    turns=[{'id':f'turn-{i}','mode':'text','content_state':'available','prompt':'বাংলা 🌅 '*8}for i in range(6)]
    cap,body,meta,_=case(monkeypatch,maximum=maximum,turns=turns)
    result,_=compile(cap,body,meta)
    assert len(result['input']['prompt'])<=maximum
    assert result['input']['prompt'].endswith(body['input']['prompt'])


def test_existing_local_history_is_unchanged(monkeypatch):
    cap,body,meta,seen=case(monkeypatch)
    cap.update(external=False,route='native-sglang-text')
    body.pop('consent')
    result,binding=compile(cap,body,meta)
    assert 'Morning Star' in result['input']['prompt'] and binding['context'] and seen


def test_expired_and_non_text_turns_are_not_transferred(monkeypatch):
    turns=[{'id':'gone','mode':'text','content_state':'expired','prompt':'Private old text'},
           {'id':'media','mode':'video','content_state':'available','prompt':'Media prompt'}]
    cap,body,meta,_=case(monkeypatch,turns=turns)
    assert compile(cap,body,meta)==(body,meta)
