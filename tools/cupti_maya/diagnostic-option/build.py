"""Compile-only additive diagnostic option over the pinned public Maya build."""
from __future__ import annotations
import hashlib,types
from pathlib import Path
HERE=Path(__file__).resolve().parent
BASE_PATH=HERE.parent/'build.py'
BASE_SHA='b70e0d5bc1f80b44cb91ec889c975d3523aedc3391b1b3a7a43ed6c287a926fa'
def digest(raw):return hashlib.sha256(raw).hexdigest()
def load(path,name,wanted=None):
 raw=path.read_bytes()
 if wanted is not None and digest(raw)!=wanted:raise ValueError('EXACT_PUBLISHED_BASE_BUILD_REQUIRED')
 m=types.ModuleType(name);m.__file__=str(path);exec(compile(raw,str(path),'exec'),m.__dict__);m.__loaded_source_sha256__=digest(raw)
 if digest(path.read_bytes())!=m.__loaded_source_sha256__:raise ValueError('BUILD_SOURCE_CHANGED_DURING_IMPORT')
 return m
B=load(BASE_PATH,'pinned_published_maya_build',BASE_SHA)
G=load(HERE/'prepare_diagnostic_overlay.py','diagnostic_overlay_generator')
BASE_STOCK_SOURCE=B.stock_source
def diagnostic_stock_source(project,gpu_uuid):
 if digest(B.H.read_owned(HERE/'prepare_diagnostic_overlay.py'))!=G.__loaded_source_sha256__:raise ValueError('LOADED_DIAGNOSTIC_GENERATOR_CHANGED')
 pins,adapter,constants,payloads=BASE_STOCK_SOURCE(project,gpu_uuid);modified=dict(payloads);modified[G.ENGINE]=G.add_diagnostic(payloads[G.ENGINE]);newpins={name:digest(raw)for name,raw in modified.items()}
 return newpins,digest(B.H.packed(newpins)),constants,modified
B.stock_source=diagnostic_stock_source
B.NAMES=(*B.NAMES,'diagnostic-option/build.py','diagnostic-option/prepare_diagnostic_overlay.py','diagnostic-option/failure_diagnostic.py')
def main():
 if digest(B.H.read_owned(BASE_PATH))!=BASE_SHA:raise ValueError('PUBLISHED_BASE_BUILD_CHANGED')
 B.main()
 if digest(B.H.read_owned(BASE_PATH))!=BASE_SHA or digest(B.H.read_owned(HERE/'prepare_diagnostic_overlay.py'))!=G.__loaded_source_sha256__:raise ValueError('DIAGNOSTIC_BUILD_SOURCE_CHANGED')
if __name__=='__main__':main()
