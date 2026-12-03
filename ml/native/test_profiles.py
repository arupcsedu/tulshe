"""Closed source packaging tests: no model, native process or live broker."""
import ast,importlib,importlib.util,json,shutil,sys
from pathlib import Path
import pytest
from . import profiles


def module_name(path):
    parts=Path(path).with_suffix('').parts
    return'.'.join(parts[:-1]if parts[-1]=='__init__'else parts)


def local_module_files(name,root):
    """Resolve only actual repository modules, never site-packages imports."""
    parts=name.split('.');candidate=root.joinpath(*parts)
    target=candidate.with_suffix('.py')if candidate.with_suffix('.py').is_file()else candidate/'__init__.py'
    if not target.is_file():return set()
    result={str(target.relative_to(root))}
    for end in range(1,len(parts)+1):
        init=root.joinpath(*parts[:end])/'__init__.py'
        if init.is_file():result.add(str(init.relative_to(root)))
    return result


def local_imports(path,root):
    path=Path(path);name=module_name(path);package=name if path.name=='__init__.py'else name.rpartition('.')[0]
    result=set()
    for node in ast.walk(ast.parse((root/path).read_text())):
        if isinstance(node,ast.Import):
            for alias in node.names:result.update(local_module_files(alias.name,root))
        elif isinstance(node,ast.ImportFrom):
            target=importlib.util.resolve_name('.'*node.level+(node.module or''),package)if node.level else(node.module or'')
            result.update(local_module_files(target,root))
            for alias in node.names:result.update(local_module_files(target+'.'+alias.name,root))
    return result


@pytest.mark.parametrize('ident',list(profiles.PROFILES))
def test_source_closure_contains_every_local_import_and_package_initializer(ident):
    files=profiles.source_files(ident);declared=set(files)
    assert files==sorted(declared)
    assert 'ml/native/'+profiles.profile(ident)['module']+'.py'in declared
    missing={}
    for path in files:
        dependencies=local_imports(path,profiles.ROOT)-declared
        if dependencies:missing[path]=sorted(dependencies)
    assert missing=={},'Native runtime would depend on unclosed image-resident or missing modules'


@pytest.mark.parametrize('ident',['ace15-turbo-lora','flux2-klein4b-lora'])
def test_remote_probe_runs_using_only_declared_source_without_live_transport(ident,tmp_path,monkeypatch):
    """Exercise _execute_remote's unconditional recipe import after copying closure."""
    files=profiles.source_files(ident)
    for name in files:
        target=tmp_path/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(profiles.ROOT/name,target)
    package_name='native_source_probe_'+ident.replace('-','_')
    folder=tmp_path/'services/asset_processing'
    spec=importlib.util.spec_from_file_location(package_name,folder/'__init__.py',submodule_search_locations=[str(folder)])
    module=importlib.util.module_from_spec(spec);monkeypatch.setitem(sys.modules,package_name,module);spec.loader.exec_module(module)
    client=importlib.import_module(package_name+'.client');monkeypatch.setitem(sys.modules,client.__name__,client)
    operations=[]
    class Response:
        status_code=200
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def iter_bytes(self,*_):
            yield json.dumps({'version':1,'status':'ok','output_bytes':0,'metadata':{'full_decode':True}}).encode()+b'\n'
    class Broker:
        def stream(self,method,path,**kwargs):
            operations.append((method,path));assert kwargs['headers']['Content-Type']=='application/octet-stream'
            request=b''.join(kwargs['content']);assert json.loads(request.split(b'\n',1)[0])['operation']['action']=='probe'
            return Response()
        def close(self):operations.append(('closed',None))
    monkeypatch.setattr(client,'_broker_client',lambda *_:Broker())
    monkeypatch.setenv('TULSHE_DECODE_MODE','broker')
    source=tmp_path/'original.wav';source.write_bytes(b'explicit-synthetic-transport-fixture-not-audio')
    result=client.probe(source,timeout=1)
    assert result['full_decode']is True and operations==[('POST','/v1/process'),('closed',None)]
    recipe=sys.modules[package_name+'.recipes'];assert Path(recipe.__file__).resolve().is_relative_to(tmp_path.resolve())
    monkeypatch.delitem(sys.modules,package_name+'.recipes')


def test_recipe_changes_invalidate_both_media_executor_digests_without_changing_text_closure(tmp_path,monkeypatch):
    for name in set().union(*(set(profiles.source_files(ident))for ident in profiles.PROFILES)):
        target=tmp_path/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(profiles.ROOT/name,target)
    monkeypatch.setattr(profiles,'ROOT',tmp_path)
    before={ident:profiles.source_digest(ident)for ident in profiles.PROFILES}
    recipe=tmp_path/'services/asset_processing/recipes.py';recipe.write_text(recipe.read_text()+'\n# Synthetic source pin change\n')
    after={ident:profiles.source_digest(ident)for ident in profiles.PROFILES}
    assert before['qwen35-9b-lora']==after['qwen35-9b-lora']
    assert before['ace15-turbo-lora']!=after['ace15-turbo-lora']
    assert before['flux2-klein4b-lora']!=after['flux2-klein4b-lora']
