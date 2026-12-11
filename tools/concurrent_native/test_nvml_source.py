"""Pure fake-row/config tests. No sampler, native worker or hardware is started."""
import copy,importlib.util,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
s=importlib.util.spec_from_file_location('private_concurrent_nvml_source',HERE/'nvml_activity.py');M=importlib.util.module_from_spec(s);s.loader.exec_module(M)
CFG={'schema_version':'tulshe-concurrent-device-config-v1','owner':'a'*32,'clock_id':'00000000-0000-0000-0000-000000000000','expected_devices':{'0':'GPU-00000000-0000-0000-0000-000000000000','4':'GPU-00000000-0000-0000-0000-000000000004'},'maximum_seconds':1800,'interval_seconds':.25,'gate_ttl_seconds':2}
def rows():return[{'physical_device':n,'uuid':CFG['expected_devices'][str(n)],'clock_id':CFG['clock_id'],'read_started_monotonic':1,'monotonic':1.1,'gpu_utilization_percent':10,'memory_utilization_percent':0,'utilization_code':0,'memory_used_bytes':1,'memory_total_bytes':2,'memory_code':0,'power_mw':3,'power_code':0,'total_energy_mj':4,'energy_code':0}for n in(0,4)]
class Source(unittest.TestCase):
 def test_exact_config_and_bounds(self):
  self.assertIs(M.config(CFG),CFG)
  for key,value in [('maximum_seconds',1801),('interval_seconds',.5),('gate_ttl_seconds',3)]:
   bad=copy.deepcopy(CFG);bad[key]=value
   with self.assertRaises(M.Refused):M.config(bad)
 def test_expected_two_physical_rows_and_clocks(self):
  value=rows();self.assertIs(M.validate_rows(value,CFG,1,1.2),value)
  for change in(lambda r:r[1].update(uuid=CFG['expected_devices']['0']),lambda r:r[1].update(physical_device=1),lambda r:r[1].update(clock_id='wrong'),lambda r:r[1].update(monotonic=.9)):
   bad=rows();change(bad)
   with self.assertRaises(M.Refused):M.validate_rows(bad,CFG,1,1.2)
 def test_missing_values_are_not_zero_and_status_range(self):
  bad=rows();bad[1].update(utilization_code=3,gpu_utilization_percent=None,memory_utilization_percent=None);M.validate_rows(bad,CFG,1,1.2)
  for change in(lambda r:r[1].update(gpu_utilization_percent=0),lambda r:r[1].update(utilization_code=-1)):
   value=copy.deepcopy(bad);change(value)
   with self.assertRaises(M.Refused):M.validate_rows(value,CFG,1,1.2)
 def test_memory_and_utilization_ranges(self):
  for change in(lambda r:r[0].update(memory_used_bytes=3),lambda r:r[0].update(gpu_utilization_percent=101),lambda r:r[0].update(power_mw=True)):
   bad=rows();change(bad)
   with self.assertRaises(M.Refused):M.validate_rows(bad,CFG,1,1.2)
 def test_owned_close_is_the_pinned_energy_helper_implementation(self):
  class FakeBase:
   def close(self):return'own-only-close'
  class FakeHelper:BoundedNVMLProbe=FakeBase
  cls=M.probe_class(FakeHelper);self.assertIs(cls.close,FakeBase.close);self.assertEqual(cls().close(),'own-only-close')
if __name__=='__main__':unittest.main()
