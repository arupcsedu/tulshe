from unittest.mock import patch
import unittest
from fastapi import HTTPException
from .catalog import capabilities
from . import routing
from services.workers.image.registry import MODELS
class ImageRoutingTests(unittest.TestCase):
 def test_images_are_declared_with_compatible_blocked_model_candidates(self):
  with patch('services.workers.image.registry.runtime_status',return_value={}):catalog=capabilities('creator')
  images=[cap for cap in catalog['capabilities'] if cap['mode']=='image']
  self.assertEqual({cap['id'] for cap in images},{'image-flux-klein','image-z-turbo','image-flux-klein-edit','image-flux-klein-pair-edit'})
  self.assertTrue(all(not cap['available'] and not cap['qualified'] for cap in images))
  self.assertTrue(all(cap['environment_profile']=='gpu-staging' for cap in images))
  self.assertEqual(catalog['uploads']['max_size_bytes'],20971520)
 def test_healthy_exact_image_route_and_automatic_difficulty_remain_honest(self):
  model=MODELS['image-flux-klein'];health={'ready':True,'model_id':model['model_id'],'release_id':model['release_id'],'upstream_revision':model['revision'],'checkpoint_digest':model['checkpoint_digest']}
  with patch('services.workers.image.registry.runtime_status',return_value=health):caps=capabilities('free')['capabilities']
  for level in ['simple','standard','advanced']:
   cap,meta=routing.resolve(caps,{'capability_id':'auto','mode_group':'image','difficulty':level})
   self.assertEqual(cap['id'],'image-flux-klein');self.assertEqual(cap['price_credits'],20)
   self.assertIn('does not change models',meta['limitation'])
   self.assertEqual(cap['output_mime_types'],['image/png']);self.assertFalse(cap['supports_reference_images'])
 def test_missing_image_worker_fails_closed_without_fixture_substitution(self):
  with patch('services.workers.image.registry.runtime_status',return_value={}):caps=capabilities('creator')['capabilities']
  for request in [{'capability_id':'auto','mode_group':'image'},{'capability_id':'image-flux-klein'}]:
   with self.assertRaises(HTTPException) as error:routing.resolve(caps,request)
   self.assertEqual(error.exception.status_code,503)
 def test_reference_parameters_are_absent_and_image_controls_are_bounded(self):
  with patch('services.workers.image.registry.runtime_status',return_value={}):caps=capabilities('creator')['capabilities']
  cap=next(cap for cap in caps if cap['id']=='image-flux-klein')
  self.assertEqual(cap['inputs'],['text']);self.assertEqual(cap['parameters']['width']['multipleOf'],32)
  self.assertEqual(cap['parameters']['num_inference_steps']['enum'],[4]);self.assertEqual(cap['limits']['max_images'],1)
if __name__=='__main__':unittest.main()

class SingleReferenceAutoTests(unittest.TestCase):
 def caps(self):
  from services.workers.image import reference
  model=MODELS['image-flux-klein']
  health={'ready':True,'qualified':False,'capability_id':'image-flux-klein','model_id':model['model_id'],
          'release_id':model['release_id'],'upstream_revision':model['revision'],
          'checkpoint_digest':model['checkpoint_digest'],'runtime_image_digest':'sha256:'+'a'*64}
  health['reference_edit_profile']=reference.profile(health)
  with patch('services.workers.image.registry.runtime_status',return_value=health):return capabilities('creator')['capabilities']
 def request(self,**extra):
  return {'capability_id':'auto','mode_group':'image','input':{'prompt':'Turn the reference into a watercolor','reference_asset_id':'source'},**extra}
 def test_one_reference_auto_uses_edit_route_at_each_difficulty_and_plain_auto_stays_plain(self):
  caps=self.caps()
  for difficulty in ['simple','standard','advanced']:
   cap,meta=routing.resolve(caps,self.request(difficulty=difficulty))
   self.assertEqual(cap['id'],'image-flux-klein-edit');self.assertEqual(meta['selection'],'auto')
   preview=next(row for row in routing.preview(caps)['image_reference_auto_routes']if row['difficulty']==difficulty)
   self.assertEqual({k:v for k,v in preview.items()if k!='available'},{k:v for k,v in meta.items()if k not in {'version','selection'}})
   cap,_=routing.resolve(caps,self.request(input={'prompt':'A landscape'},difficulty=difficulty))
   self.assertEqual(cap['id'],'image-flux-klein')
 def test_missing_or_wrong_reference_model_never_discards_the_source_or_uses_pair(self):
  for change in [{'available':False},{'route':'native-diffusers-pair-image'},{'external':True},{'inputs':['text']},{'conditioning':None}]:
   caps=self.caps();next(cap for cap in caps if cap['id']=='image-flux-klein-edit').update(change)
   with self.assertRaises(HTTPException)as error:routing.resolve(caps,self.request())
   self.assertEqual(error.exception.status_code,503)
 def test_reference_preview_advertises_only_the_exact_cold_profile_and_never_admits_it(self):
  caps=self.caps();cap=next(cap for cap in caps if cap['id']=='image-flux-klein-edit')
  cap.update(available=False,readiness='blocked',preparation={'available':True,'profile_id':'flux-klein-reference-v1'})
  rows=routing.preview(caps)['image_reference_auto_routes']
  self.assertTrue(all(row['capability_id']==cap['id']and row['available']is False for row in rows))
  with self.assertRaises(HTTPException)as error:routing.resolve(caps,self.request())
  self.assertEqual(error.exception.status_code,503)
