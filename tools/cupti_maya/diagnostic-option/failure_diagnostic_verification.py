"""Pure CPU validation of the closed, technical-only Python failure DTO.

No model, traceback, filesystem, subprocess, application or CUDA API runs here.
The DTO cannot establish successful inference or the origin of a failure.
"""
import re

HASH=re.compile(r'[a-f0-9]{64}')
def need(value,code):
 if not value:raise ValueError(code)
def exact(value,keys,code):need(type(value)is dict and set(value)==set(keys),code)
def digest(value,nullable=False):
 need((nullable and value is None)or(type(value)is str and HASH.fullmatch(value)is not None),'EXACT_DIAGNOSTIC_SHA256')
def integer(value,minimum,maximum):need(type(value)is int and minimum<=value<=maximum,'BOUNDED_DIAGNOSTIC_INTEGER')
def verify_diagnostic(record):
 exact(record,('schema_version','errno','filename_sha256','exception_class_sha256','trace_frames','trace_truncated'),'CLOSED_TECHNICAL_DIAGNOSTIC_SCHEMA')
 need(record['schema_version']=='tulshe-python-failure-diagnostic-v1','TECHNICAL_DIAGNOSTIC_VERSION')
 if record['errno']is not None:integer(record['errno'],-2**31,2**31-1)
 digest(record['filename_sha256'],True);digest(record['exception_class_sha256'])
 frames=record['trace_frames'];need(type(frames)is list and len(frames)<=24,'BOUNDED_RETAINED_DIAGNOSTIC_FRAMES')
 for frame in frames:
  exact(frame,('filename_sha256','function_sha256','line_number'),'CLOSED_HASH_ONLY_DIAGNOSTIC_FRAME');digest(frame['filename_sha256']);digest(frame['function_sha256']);integer(frame['line_number'],0,2**31-1)
 need(type(record['trace_truncated'])is bool,'EXACT_DIAGNOSTIC_TRUNCATION_BOOLEAN')
 return {'schema_version':'independent-python-failure-diagnostic-verification-v1','passed':True,'diagnostic_only':True,'errno':record['errno'],'filename_sha256':record['filename_sha256'],'exception_class_sha256':record['exception_class_sha256'],'retained_frames':len(frames),'trace_frames':[dict(frame)for frame in frames],'trace_truncated':record['trace_truncated'],'maximum_traversal_inferred_from_dto':False,'failure_origin_established':False,'native_model_success':False,'model_request_qualified':False,'full_request_kernel_time_established':False,'total_physical_gpu_work_established':False}
def verify_failed_result(record,input_sha256,adapter_sha256):
 digest(input_sha256);digest(adapter_sha256)
 exact(record,('scope_sha256','adapter_digest','state','cuda_synchronized_before_exit','error_class','error_code','failure_diagnostic'),'CLOSED_FAILED_CHILD_DIAGNOSTIC_RESULT')
 need(record['scope_sha256']==input_sha256 and record['adapter_digest']==adapter_sha256,'EXTERNAL_FAILED_INPUT_AND_ADAPTER_PINS')
 need(record['state']in('failed','cancelled')and type(record['cuda_synchronized_before_exit'])is bool,'FAILED_RESULT_NEVER_SUCCESS')
 need(type(record['error_class'])is str and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}',record['error_class'])is not None,'STATIC_BOUNDED_EXCEPTION_CLASS')
 need(type(record['error_code'])is str and re.fullmatch(r'[A-Z][A-Z0-9_]{0,127}',record['error_code'])is not None,'STATIC_BOUNDED_FAILURE_CODE')
 result=verify_diagnostic(record['failure_diagnostic']);result.update(stock_state=record['state'],stock_error_class=record['error_class'],stock_error_code=record['error_code'],externally_pinned_input=True,cuda_synchronized_before_exit=record['cuda_synchronized_before_exit']);return result
