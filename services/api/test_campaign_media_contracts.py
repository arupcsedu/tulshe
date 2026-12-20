"""Scoped campaign controls stay distinct from legacy seed42 private pairs."""
from copy import deepcopy
import pytest
from fastapi import HTTPException
from . import model_lab_production_jobs as media
from .db import digest
from services.workers.media.native import story_video_spec as story


def row(seed=43,kind='adapter-pair'):
 scope={'schema_version':'ltx-scientific-pair-scope-v1','run_id':'synthetic-run','attempt_id':'synthetic-attempt',
  'campaign_pair_id':'synthetic-pair','comparison_id':'S02','sample_id':'scn09600-cam00','seed':seed,'matrix_digest':'a'*64,'control_kind':kind}
 pair={'prompt':'Original synthetic geometric character moves with a slow camera push.',
  'parameters':{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':seed},
  'campaign_scope':scope,'runtime':{'runtime_image_digest':'sha256:'+'b'*64,'executor_digest':'c'*64,'source_digest':'d'*64}}
 configuration={'operation':'production_evaluation','production':pair,'campaign_pair':{'id':'synthetic-pair'},'retention_days':14,'parameters':{'max_storage_bytes':128*1024**2}}
 return {'operation':'production_evaluation','config':configuration,'config_sha256':digest(configuration)}


def test_scoped_multiseed_pair_and_base_only_variant_are_real_child_controls():
 value=row();assert media._pair(None,value)['parameters']['seed']==43
 base=row(44,'base-only');assert media.expected_variants(media._pair(None,base))==('baseline',)
 assert media.estimated_pair_credits(base['config']['production'])==story.PRICE_CREDITS


def test_unscoped_legacy_still_rejects_seed43_and_wrong_scope():
 value=row();value['config']['production'].pop('campaign_scope');value['config_sha256']=digest(value['config'])
 with pytest.raises(HTTPException):media._pair(None,value)
 value=row();value['config']['production']['campaign_scope']['seed']=44;value['config_sha256']=digest(value['config'])
 with pytest.raises(ValueError):media._pair(None,value)


def test_campaign_child_retention_follows_frozen_parent_and_legacy_stays_one_day():
 value=row();pair=media._pair(None,value)
 assert media._cap(value,pair,'baseline')['retention_days']==14
 legacy=deepcopy(value);legacy['config'].pop('campaign_pair')
 assert media._cap(legacy,pair,'baseline')['retention_days']==1
