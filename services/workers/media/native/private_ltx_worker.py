"""Isolated native child adding strict observation to the unchanged Story run."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

from . import private_ltx_profile as profile
from .private_ltx_adapter import FusionAudit, inspect_binding, validate_application
from . import story_ltx_worker as story


def argument(argv,flag):
    profile.require(argv.count(flag)==1,'PRIVATE_LTX_NATIVE_ARGUMENT')
    index=argv.index(flag)+1
    profile.require(index<len(argv),'PRIVATE_LTX_NATIVE_ARGUMENT')
    return argv[index]


def run():
    argv=list(sys.argv)
    timeline=None
    if any(item=='--tulshe-window-prompts'or item.startswith('--tulshe-window-prompts=')for item in argv):
        from . import ltx_timeline_conditioning
        argv,timeline=ltx_timeline_conditioning.parse_argv(argv)
        sys.argv[:]=argv
    profile.require(len(argv)>2 and argv[1]=='ti2vid'and argv.count('--lora')in{0,1},'PRIVATE_LTX_NATIVE_ARGUMENT')
    output=Path(argument(argv,'--output-path')).absolute()
    audit_path=Path(str(output)+'.adapter-audit.json')
    profile.require(output.resolve()==output and not output.exists()and not audit_path.exists(),
                    'PRIVATE_LTX_OUTPUT_SCOPE')
    adapter=None;audit=None
    if '--lora'in argv:
        index=argv.index('--lora')
        profile.require(index+2<len(argv)and argv[index+2]=='1.0','PRIVATE_LTX_ADAPTER_STRENGTH')
        adapter=Path(argv[index+1]).absolute()
        manifest_path=adapter.parent/'adapter.json'
        manifest=profile.load(manifest_path,4*1024**2)if manifest_path.exists()else None
        structural=inspect_binding(adapter,argument(argv,'--transformer-path'),
            expected_adapter_sha256=profile.file_sha(adapter),upstream_root='/opt/ltx-src',verify_upstream=True,manifest=manifest)
        audit=FusionAudit(adapter,argument(argv,'--distilled-lora'),structural).install()
    original_runpy=story.runpy
    try:
        if timeline is not None:
            def run_timed_module(module, **kwargs):
                profile.require(module=='ltx_pipelines.ti2vid_two_stages'
                                and kwargs=={'run_name':'__main__'},'PRIVATE_LTX_TIMELINE_ENTRYPOINT')
                with ltx_timeline_conditioning.condition_windows(timeline,argv=list(sys.argv)):
                    return original_runpy.run_module(module,**kwargs)
            # Replace only this worker module's reference, never stdlib runpy.
            # story.main still owns placement, CUDA checks, diagnostics and drain.
            story.runpy=SimpleNamespace(run_module=run_timed_module)
        result=story.main()
        if result!=0:return result
        if audit is None:
            value={'schema_version':'ltx-private-adapter-application-v1','variant':'baseline',
                   'adapter_sha256':None,'additional_lora_count':0,'private_adapter_applied':False,
                   'native_pipeline_completed':True,'quality_qualified':False}
        else:
            value={**audit.receipt(),'variant':'candidate','additional_lora_count':1,
                   'private_adapter_applied':True,'native_pipeline_completed':True}
        validate_application(value,variant='candidate'if audit else'baseline',
                             adapter_sha256=profile.file_sha(adapter)if adapter else None)
        profile.atomic(audit_path,value,exclusive=True)
        return 0
    finally:
        if timeline is not None:story.runpy=original_runpy
        if audit is not None:audit.restore()


def main():
    # The original worker suppresses private traceback text. Keep one inherited
    # diagnostic descriptor for failures in the additional closed audit layer.
    fd=os.dup(2)
    try:
        try:return run()
        except BaseException as error:
            os.write(fd,b'\n'+story.DIAGNOSTIC_PREFIX+json.dumps(story.safe_diagnostic(error),separators=(',',':')).encode()+b'\n')
            return 1
    finally:os.close(fd)


if __name__=='__main__':raise SystemExit(main())
