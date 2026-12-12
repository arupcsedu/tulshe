"""Mocked build controls only; never calls Docker, CUDA or a remote service."""
import copy,json
from pathlib import Path
from types import SimpleNamespace
import pytest
from infra.gpu import story_video_build as build

SOURCE='a'*64
IMAGE='sha256:'+'b'*64

@pytest.fixture
def world(tmp_path,monkeypatch):
    project=tmp_path/'project';(project/'services').mkdir(parents=True)
    (project/'services/code.py').write_text('public code\n')
    (project/'.data').mkdir();(project/'.data/secret').write_text('never copy')
    (project/'services/__pycache__').mkdir();(project/'services/__pycache__/ignored.pyc').write_bytes(b'ignored')
    monkeypatch.setattr(build,'PROJECT',project);monkeypatch.setattr(build.spec,'source_digest',lambda:SOURCE)
    monkeypatch.setattr(build.spec,'profile',lambda cap:{'native_source_revision':'c'*40,'checkpoint_digest':'d'*64})
    state={'commands':[],'images':{},'mutation':None}
    for cap in build.BASE_IDS:
        base={'Id':build.BASE_IDS[cap],'RootFS':{'Layers':['base-layer1','base-layer2']}}
        state['images'][build.BASE_TAGS[cap]]=base
    def metadata(name):
        if name in state['images']:return copy.deepcopy(state['images'][name])
        cap=next(cap for cap,image in build.IMAGES.items()if image==name)
        image={'Id':IMAGE,'RootFS':{'Layers':['base-layer1','base-layer2','new-source-layer']},
            'Config':{'WorkingDir':build.WORKDIR,'Entrypoint':[],'Cmd':build.CPU_COMMAND[cap],
            'Labels':{'com.tulshe.story.source_digest':SOURCE,'com.tulshe.story.base_image':build.BASE_IDS[cap],'com.tulshe.story.capability_id':cap}}}
        if state['mutation']:state['mutation'](image)
        return copy.deepcopy(image)
    def run(command,*,area,name,timeout=600):
        state['commands'].append([str(x)for x in command]);(area/name).write_text('mocked command; no Docker calls')
        return b'CPU_CHECK_PASSED'
    monkeypatch.setattr(build,'metadata',metadata);monkeypatch.setattr(build,'run',run)
    return SimpleNamespace(tmp=tmp_path,project=project,state=state)

@pytest.mark.parametrize('capability',list(build.BASE_IDS))
def test_fresh_source_only_build_and_exact_readiness(world,capability):
    area=world.tmp/'build';args=SimpleNamespace(capability=capability,area=str(area),models=None,image=None)
    result=build.build(args)
    assert set(result)=={'schema_version','capability_id','image_id','base_image_id','source_digest','upstream_git','checkpoint_digest','cpu_package_ready'}
    assert result['schema_version']=='story-video-image-readiness-v1'and result['cpu_package_ready']is True
    assert result['base_image_id']==build.BASE_IDS[capability]and result['source_digest']==SOURCE
    context=area/'build-context';assert sorted(p.name for p in context.iterdir())==['Dockerfile','services']
    assert (context/'services/code.py').read_text()=='public code\n'
    assert not(context/'services/__pycache__').exists()and not(context/'.data').exists()
    dockerfile=(context/'Dockerfile').read_text()
    assert 'COPY services/ /app/services/'in dockerfile and 'chmod -R a+rX /app/services'in dockerfile
    assert 'ENTRYPOINT []'in dockerfile and 'WORKDIR /app'in dockerfile
    assert json.loads(next(line[4:]for line in dockerfile.splitlines()if line.startswith('CMD ')))==build.CPU_COMMAND[capability]
    assert json.loads((area/'image-readiness.json').read_text())==result
    assert len(world.state['commands'])==3
    for command in world.state['commands']:
        assert '--gpus'not in command and '--device'not in command and '--privileged'not in command
        if command[1]=='run':
            assert command[command.index('--network')+1]=='none'
            assert '--read-only'in command and 'CUDA_VISIBLE_DEVICES='in command and 'NVIDIA_VISIBLE_DEVICES=void'in command
            assert '--mount'not in command and '-v'not in command
        else:assert '--network=none'in command and '--pull=false'in command

def test_optional_models_mount_is_readonly_and_executes_only_exact_cpu_gate(world):
    models=world.tmp/'models';models.mkdir();area=world.tmp/'build'
    result=build.build(SimpleNamespace(capability='video-wan22',area=str(area),models=str(models),image=None))
    command=world.state['commands'][-1]
    assert str(models)+':/models:ro'in command
    assert command[command.index('--entrypoint')+1]=='/opt/wan/bin/python'
    code=command[-1]
    assert "verify_snapshot(s.launch_profile('video-wan22'))"in code
    assert 'generate'not in code and result['cpu_package_ready']is True

def test_wrong_base_refuses_build_or_readiness(world):
    world.state['images'][build.BASE_TAGS['video-wan22']]['Id']='sha256:'+'e'*64
    area=world.tmp/'build'
    with pytest.raises(ValueError,match='Exact restored'):
        build.build(SimpleNamespace(capability='video-wan22',area=str(area),models=None,image=None))
    assert not world.state['commands']and not(area/'image-readiness.json').exists()

@pytest.mark.parametrize('change',['layer','cmd','entrypoint','workdir','source-label','base-label','cap-label'])
def test_built_image_mismatch_never_receives_cpu_readiness(world,change):
    def mutation(image):
        cfg=image['Config']
        if change=='layer':image['RootFS']['Layers'][0]='foreign-layer'
        elif change=='cmd':cfg['Cmd']=['python','alternate.py']
        elif change=='entrypoint':cfg['Entrypoint']=['/bin/sh']
        elif change=='workdir':cfg['WorkingDir']='/foreign'
        else:cfg['Labels'][{'source-label':'com.tulshe.story.source_digest','base-label':'com.tulshe.story.base_image','cap-label':'com.tulshe.story.capability_id'}[change]]='changed'
    world.state['mutation']=mutation;area=world.tmp/'build'
    with pytest.raises(ValueError,match='exact base'):
        build.build(SimpleNamespace(capability='video-wan22',area=str(area),models=None,image=None))
    assert len(world.state['commands'])==1 and not(area/'image-readiness.json').exists()

def test_existing_area_cannot_adopt_or_overwrite_original_build(world):
    area=world.tmp/'build';area.mkdir();marker=area/'original.log';marker.write_text('preserve')
    with pytest.raises(ValueError,match='fresh canonical'):
        build.build(SimpleNamespace(capability='video-wan22',area=str(area),models=None,image=None))
    assert marker.read_text()=='preserve'and not world.state['commands']

def test_source_change_after_build_preserves_logs_and_refuses_readiness(world,monkeypatch):
    calls=iter([SOURCE,'f'*64]);monkeypatch.setattr(build.spec,'source_digest',lambda:next(calls));area=world.tmp/'build'
    with pytest.raises(ValueError,match='source changed'):
        build.build(SimpleNamespace(capability='video-wan22',area=str(area),models=None,image=None))
    assert(area/'image-build.log').exists()and(area/'cpu-app-source-check.log').exists()
    assert not(area/'image-readiness.json').exists()

def test_incapable_profile_cannot_issue_docker_calls(world):
    with pytest.raises(ValueError,match='exact supported'):
        build.build(SimpleNamespace(capability='foreign',area=str(world.tmp/'build'),models=None,image=None))
    assert not world.state['commands']
