"""Optional full-campaign consumer never starts through an unrelated flag."""
import importlib.util
from pathlib import Path

path=Path(__file__).with_name('dev-services.py')
spec=importlib.util.spec_from_file_location('campaign_dev_services',path)
services=importlib.util.module_from_spec(spec)
spec.loader.exec_module(services)


def test_existing_model_lab_flag_does_not_start_scientific_consumer():
    enabled=services.enabled_services({'TULSHE_MODEL_LAB_ENABLED':'1'})
    assert 'model-lab'in enabled and 'model-lab-campaign'not in enabled


def test_scientific_consumer_requires_its_exact_flag():
    for value in ['','0','true','yes']:
        assert 'model-lab-campaign'not in services.enabled_services({'TULSHE_MODEL_LAB_CAMPAIGN_ENABLED':value})
    assert 'model-lab-campaign'in services.enabled_services({'TULSHE_MODEL_LAB_CAMPAIGN_ENABLED':'1'})
    command,root,environment=services.SERVICES['model-lab-campaign']
    assert command==[str(services.PY),'-m','services.model_lab.campaign_worker']
    assert root==services.ROOT and environment=={}


def test_purge_only_consumer_is_supervised_without_model_or_campaign_flags():
    command,root,environment=services.SERVICES['runtime-purge']
    assert command==[str(services.PY),'-m','services.api.runtime_cleanup_worker','--watch']
    assert root==services.ROOT and environment=={}
    assert 'runtime-purge'in services.enabled_services({})
    # The default start list is also wired, without executing the CLI or
    # reading the real runtime settings/process ownership files.
    import ast
    module=ast.parse(path.read_text())
    defaults=next(node for node in ast.walk(module)if isinstance(node,ast.Assign)
        and any(isinstance(target,ast.Name)and target.id=='names'for target in node.targets)
        and isinstance(node.value,ast.BoolOp))
    assert 'runtime-purge'in ast.literal_eval(defaults.value.values[1])
