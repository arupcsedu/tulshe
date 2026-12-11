"""Compile-only tool-metadata option over the exact public diagnostic build."""
from __future__ import annotations
import hashlib,types
from pathlib import Path
HERE=Path(__file__).resolve().parent
BASE_PATH=HERE.parent/'diagnostic-option/build.py'
BASE_SHA='31b1aa61fe99f5cc6afc71ad8e389de45a1b0e813ba8a08baaea604534bf4085'
def digest(raw):return hashlib.sha256(raw).hexdigest()
def load(path,name,wanted=None):
 raw=path.read_bytes()
 if wanted is not None and digest(raw)!=wanted:raise ValueError('EXACT_PUBLISHED_DIAGNOSTIC_BUILD_REQUIRED')
 m=types.ModuleType(name);m.__file__=str(path);exec(compile(raw,str(path),'exec'),m.__dict__);m.__loaded_source_sha256__=digest(raw)
 if digest(path.read_bytes())!=m.__loaded_source_sha256__:raise ValueError('BUILD_SOURCE_CHANGED_DURING_IMPORT')
 return m
D=load(BASE_PATH,'pinned_published_diagnostic_build',BASE_SHA)
G=load(HERE/'prepare_toolmetadata_overlay.py','toolmetadata_overlay_generator')
BASE_STOCK_SOURCE=D.B.stock_source
BASE_NAMES=D.B.NAMES
OPTION_NAMES=('toolmetadata-option/build.py','toolmetadata-option/prepare_toolmetadata_overlay.py','toolmetadata-option/tool_version_facade.py','toolmetadata-option/authentic-tool-fact-v1.json','toolmetadata-option/probe.py')
def toolmetadata_stock_source(project,gpu_uuid):
 if digest(D.B.H.read_owned(HERE/'prepare_toolmetadata_overlay.py'))!=G.__loaded_source_sha256__:raise ValueError('LOADED_TOOL_METADATA_GENERATOR_CHANGED')
 _pins,_adapter,constants,payloads=BASE_STOCK_SOURCE(project,gpu_uuid);modified=dict(payloads);modified[G.ENGINE]=G.transform_engine(payloads[G.ENGINE],G.helper_bytes(),G.catalog());pins={name:digest(raw)for name,raw in modified.items()}
 return pins,digest(D.B.H.packed(pins)),constants,modified
D.B.stock_source=toolmetadata_stock_source
D.B.NAMES=(*BASE_NAMES,*OPTION_NAMES)
def main():
 if digest(D.B.H.read_owned(BASE_PATH))!=BASE_SHA:raise ValueError('PUBLISHED_DIAGNOSTIC_BUILD_CHANGED')
 D.main()
 if digest(D.B.H.read_owned(BASE_PATH))!=BASE_SHA or digest(D.B.H.read_owned(HERE/'prepare_toolmetadata_overlay.py'))!=G.__loaded_source_sha256__:raise ValueError('TOOL_METADATA_BUILD_SOURCE_CHANGED')
if __name__=='__main__':main()
