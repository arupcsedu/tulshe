"""Strict optional editorial framing; no database or media runtime is needed."""
from unittest.mock import patch
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from services.api import editing


def timeline(framing=...):
    clip={'asset_id':'original','duration_ms':500}
    if framing is not ...:clip['framing']=framing
    return {'clips':[clip],'width':256,'height':256}


@pytest.mark.parametrize('value',[
    None,{},True,False,0,'center',[],{'x':0},{'y':500},
    {'x':True,'y':500},{'x':500,'y':False},{'x':'0','y':500},
    {'x':500,'y':'1000'},{'x':0.0,'y':500},{'x':500,'y':500.0},
    {'x':-1,'y':500},{'x':500,'y':1001},{'x':1001,'y':500},
    {'x':0,'y':0,'zoom':1},
])
def test_strict_closed_framing_rejects_invalid_shapes_without_source_lookup(value):
    with patch.object(editing,'source') as source,pytest.raises(HTTPException) as failure:
        editing.validate_timeline(None,'workspace','project',timeline(value))
    assert failure.value.status_code==422
    assert failure.value.detail['code']=='invalid_timeline'
    source.assert_not_called()


@pytest.mark.parametrize('mime',['image/png','video/mp4'])
@pytest.mark.parametrize('anchor',[0,500,1000])
def test_valid_framing_survives_public_request_double_serialization(mime,anchor):
    update=editing.TimelineUpdate.model_validate({'base_revision':2,'timeline':timeline({'x':anchor,'y':1000-anchor})})
    serialized=update.model_dump()['timeline']
    with patch.object(editing,'source',return_value={'mime_type':mime,'metadata':{'manifest':{'duration_ms':1000}}}):
        result=editing.validate_timeline(None,'workspace','project',serialized)
    assert result['clips'][0]['framing']=={'x':anchor,'y':1000-anchor}
    assert result['clips'][0]['offset_ms']==0


def test_legacy_omission_is_preserved_through_both_model_dumps():
    update=editing.TimelineUpdate.model_validate({'base_revision':2,'timeline':timeline()})
    with patch.object(editing,'source',return_value={'mime_type':'image/png','metadata':{}}):
        result=editing.validate_timeline(None,'workspace','project',update.model_dump()['timeline'])
    assert result=={'clips':[{'asset_id':'original','offset_ms':0,'duration_ms':500,'fade_in_ms':0,'fade_out_ms':0}],
        'captions':[],'master_asset_id':None,'master_offset_ms':0,'width':256,'height':256}


def test_audio_framing_rejected_only_after_existing_source_authority():
    with patch.object(editing,'source',return_value={'mime_type':'audio/wav','metadata':{'manifest':{'duration_ms':1000}}}) as source,pytest.raises(HTTPException) as failure:
        editing.validate_timeline(None,'workspace','project',timeline({'x':0,'y':1000}))
    source.assert_called_once_with(None,'workspace','project','original')
    assert failure.value.status_code==422 and failure.value.detail['code']=='invalid_framing'


def test_foreign_or_expired_source_denial_remains_authoritative():
    error=HTTPException(status_code=422,detail={'code':'asset_not_ready'})
    with patch.object(editing,'source',side_effect=error),pytest.raises(HTTPException) as failure:
        editing.validate_timeline(None,'workspace','project',timeline({'x':0,'y':0}))
    assert failure.value is error


def test_public_request_rejects_explicit_null_framing():
    with pytest.raises(ValidationError):editing.TimelineUpdate.model_validate({'base_revision':2,'timeline':timeline(None)})
