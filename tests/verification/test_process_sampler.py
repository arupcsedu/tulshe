"""A reused PID cannot grant cleanup authority over an unrelated process tree."""
from types import SimpleNamespace

from tests.verification.account_export_envelope.support import ProcessSampler


class OneSample:
    def __init__(self):self.done=False
    def is_set(self):return self.done
    def wait(self,_seconds):self.done=True


def row(parent,start):
    return {'parent':parent,'start_ticks':start,'ticks':1,'rss':4096,'command':'owned-fixture'}


def test_reused_root_pid_and_its_unrelated_children_are_never_adopted(monkeypatch):
    sampler=ProcessSampler();current={10:row(1,100)}
    monkeypatch.setattr(sampler,'_processes',lambda:current)
    sampler.add('campaign',SimpleNamespace(pid=10))
    current={10:row(1,200),11:row(10,201)}
    sampler.finished=OneSample();sampler.started=0;sampler._run()
    assert sampler.identities=={10:100}
    assert sampler.peaks['campaign']['maximum_live_processes']==0


def test_original_owned_root_can_authorize_only_its_actual_descendants(monkeypatch):
    sampler=ProcessSampler();current={10:row(1,100)}
    monkeypatch.setattr(sampler,'_processes',lambda:current)
    sampler.add('campaign',SimpleNamespace(pid=10))
    current={10:row(1,100),11:row(10,101),12:row(1,102)}
    sampler.finished=OneSample();sampler.started=0;sampler._run()
    assert sampler.identities=={10:100,11:101}
    assert sampler.peaks['campaign']['maximum_live_processes']==2


def test_already_exited_root_does_not_adopt_a_later_pid_occupant(monkeypatch):
    sampler=ProcessSampler();current={}
    monkeypatch.setattr(sampler,'_processes',lambda:current)
    sampler.add('campaign',SimpleNamespace(pid=10))
    current={10:row(1,200),11:row(10,201)}
    sampler.finished=OneSample();sampler.started=0;sampler._run()
    assert sampler.identities=={}
    assert sampler.peaks['campaign']['maximum_live_processes']==0
