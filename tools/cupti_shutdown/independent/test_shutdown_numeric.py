"""Independent fake two-kernel corpus; never executes a CUDA library."""
import copy,importlib.util,unittest
from pathlib import Path
p=Path(__file__).with_name('shutdown_numeric.py');s=importlib.util.spec_from_file_location('shutdown_numeric_test',p);v=importlib.util.module_from_spec(s);s.loader.exec_module(v)
def fixture():
 stages=[{'stage':st,'sequence':seq,'timestamp_ns':t}for st,seq,t in [(10,2,120),(20,6,160),(30,7,170),(40,8,180),(50,12,220),(60,13,230),(70,15,240),(80,17,250),(90,18,270)]]
 values=[{'slot':1,'sequence':4,'timestamp_ns':150,'expected':1,'observed':1},{'slot':2,'sequence':10,'timestamp_ns':210,'expected':2,'observed':2}]
 launches=[{'kind':'kernel','correlation_id':corr,'context_id':9,'stream_id':1,'graph_id':0,'graph_exec_id':0,'expected_nodes':1,'capture_active':False,'result':0,
  'runtime_correlation_id':0,'driver_correlation_id':corr,'runtime_cbid':0,'driver_cbid':307,'runtime_entry_sequence':0,'runtime_exit_sequence':0,'driver_exit_sequence':seq}for corr,seq in ((100,3),(101,9))]
 kernels=[{'start_ns':start,'end_ns':end,'device_id':0,'context_id':9,'stream_id':1,'correlation_id':corr,'graph_id':0,'graph_node_id':0,'grid_id':1}for start,end,corr in ((130,140,100),(190,200,101))]
 return {'stages':stages,'values':values,'launches':launches,'kernels':kernels,'graph_nodes':[],'graph_instantiations':[],'closing':{'context_id':9},
  'lifecycle':{'collector_start_ns':100,'first_cuda_ns':110,'driver_shutdown_ns':260,'collector_finish_ns':280},'expected_kernel_executions':2,'observed_kernel_events':2,
  'index':{'qualified':True,'kernel_union_ns':20,'logical_launches':2,'probes':9,'memory_bytes':148242608,'error':None}}
class NumericTests(unittest.TestCase):
 def test_two_main_and_atexit_kernels_qualified_only_as_control(self):
  raw=fixture();before=copy.deepcopy(raw);result=v.verify_numeric(raw);self.assertEqual(raw,before);self.assertEqual(result['kernel_union_ns'],20);self.assertEqual(result['main_readback'],1);self.assertEqual(result['atexit_readback'],2);self.assertFalse(result['full_request_kernel_time_established'])
 def test_grid_reuse_across_distinct_correlations_is_valid(self):self.assertEqual(v.verify_numeric(fixture())['kernel_events'],2)
 def test_unsigned_integer_union_high_absolute_clock(self):
  total,duration=v.union([(10**18+10,10**18+20),(10**18+15,10**18+30)]);self.assertEqual((total,duration),(20,25))
 def test_union_overflow_is_not_silently_wrapped(self):
  with self.assertRaises(ValueError):v.union([(1,(1<<64)-1),(1,(1<<64)-1)])
def setrow(name,key,value,index=0):return lambda r:r[name][index].__setitem__(key,value)
CASES={
 'missing-stage':lambda r:r['stages'].pop(),'stage-clock-backwards':setrow('stages','timestamp_ns',119,1),
 'stage-seq-reuse':setrow('stages','sequence',2,1),'missing-value':lambda r:r['values'].pop(),
 'fake-second-counter':setrow('values','observed',1,1),'counter-bool':setrow('values','expected',True),
 'readback-outside-main':setrow('values','sequence',11),'driver-dead-before-observed-stage':lambda r:r['lifecycle'].__setitem__('driver_shutdown_ns',249),
 'fake-graph':lambda r:r['graph_nodes'].append({}),'runtime-alias':setrow('launches','runtime_correlation_id',100),
 'runtime-cbid':setrow('launches','runtime_cbid',211),'graph-enqueue':setrow('launches','kind','graph'),
 'captured-definition':setrow('launches','capture_active',True),'driver-cbid':setrow('launches','driver_cbid',514),
 'failed-enqueue':setrow('launches','result',1),'missing-enqueue':lambda r:r['launches'].pop(),
 'unjoined-driver-correlation':setrow('launches','driver_correlation_id',101),'duplicate-correlation':setrow('launches','correlation_id',100,1),
 'driver-exit-after-readback':setrow('launches','driver_exit_sequence',5),'stream-id-bool':setrow('launches','stream_id',True),
 'missing-kernel':lambda r:r['kernels'].pop(),'extra-kernel':lambda r:r['kernels'].append(copy.deepcopy(r['kernels'][0])),
 'wrong-logical-device':setrow('kernels','device_id',1),'wrong-context':setrow('kernels','context_id',10),
 'unjoined-correlation':setrow('kernels','correlation_id',999),'wrong-stream':setrow('kernels','stream_id',2),
 'zero-grid':setrow('kernels','grid_id',0),'nonkernel-graph':setrow('kernels','graph_id',1),
 'kernel-before-phase':setrow('kernels','start_ns',119),'kernel-after-readback':setrow('kernels','end_ns',151),
 'kernel-float':setrow('kernels','start_ns',130.0),'kernel-field-extra':setrow('kernels','name','UNSUPPORTED'),
 'declared-total-bool':lambda r:r.__setitem__('expected_kernel_executions',True),'index-union-wrong':lambda r:r['index'].__setitem__('kernel_union_ns',21),
 'index-logical-wrong':lambda r:r['index'].__setitem__('logical_launches',3),'index-memory-zero':lambda r:r['index'].__setitem__('memory_bytes',0),
 'index-error':lambda r:r['index'].__setitem__('error','FAILED'),'index-probes-bool':lambda r:r['index'].__setitem__('probes',True),
}
def mutation(change):
 def test(self):
  record=fixture();change(record)
  with self.assertRaises(ValueError):v.verify_numeric(record)
 return test
for name,change in CASES.items():setattr(NumericTests,'test_refuse_'+name.replace('-','_'),mutation(change))
if __name__=='__main__':unittest.main()
