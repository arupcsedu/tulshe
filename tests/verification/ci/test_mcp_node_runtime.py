"""The MCP browser must work with setup-node and keep its exact local pin."""
import os
from pathlib import Path
import subprocess

import pytest

from tests.verification.mcp_sessions import browser


def executable(path,version='v22.23.5'):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text('#!/bin/sh\n[ "$#" = 1 ] && [ "$1" = --version ] || exit 7\nprintf "%s\\n" "'+version+'"\n')
    path.chmod(0o755)
    return path


def test_setup_node_path_only_needs_no_checkout_node(tmp_path,monkeypatch):
    checkout=tmp_path/'clean-checkout';checkout.mkdir()
    node=executable(tmp_path/'setup node/bin/node')
    monkeypatch.setattr(browser,'ROOT',checkout)
    monkeypatch.setenv('PATH',str(node.parent))
    assert not (checkout/'.tools').exists()
    assert browser.resolve_node()==node
    assert os.environ['PATH']==str(node.parent)
    assert not (checkout/'.tools').exists()


def test_checkout_local_pin_is_fallback_when_path_has_no_node(tmp_path,monkeypatch):
    node=executable(tmp_path/'.tools/node-v22.23.5-linux-x64/bin/node')
    monkeypatch.setattr(browser,'ROOT',tmp_path)
    monkeypatch.setenv('PATH','')
    assert browser.resolve_node()==node
    assert os.environ['PATH']==''


def test_relative_path_entry_resolves_before_browser_changes_working_directory(tmp_path,monkeypatch):
    node=executable(tmp_path/'relative/bin/node')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PATH','relative/bin')
    monkeypatch.setattr(browser,'ROOT',tmp_path/'unneeded')
    assert browser.resolve_node()==node
    assert browser.resolve_node().is_absolute()


@pytest.mark.parametrize('version',['v18.20.0','v22.23.4','v22.23.6','22.23.5','v22.23.5 extra'])
def test_wrong_path_version_fails_without_masking_it_with_local_cache(tmp_path,monkeypatch,version):
    node=executable(tmp_path/'path/bin/node',version)
    executable(tmp_path/'.tools/node-v22.23.5-linux-x64/bin/node')
    monkeypatch.setattr(browser,'ROOT',tmp_path)
    monkeypatch.setenv('PATH',str(node.parent))
    with pytest.raises(RuntimeError,match='exact Node v22.23.5'):
        browser.resolve_node()


@pytest.mark.parametrize('condition',['missing','directory','nonexecutable'])
def test_missing_or_unusable_local_node_fails_before_command(tmp_path,monkeypatch,condition):
    node=tmp_path/'.tools/node-v22.23.5-linux-x64/bin/node'
    if condition=='directory':node.mkdir(parents=True)
    elif condition=='nonexecutable':executable(node).chmod(0o644)
    monkeypatch.setattr(browser,'ROOT',tmp_path)
    monkeypatch.setenv('PATH','')
    def forbidden(*args,**kwargs):raise AssertionError('No process is allowed for an absent executable')
    monkeypatch.setattr(browser.subprocess,'run',forbidden)
    with pytest.raises(RuntimeError,match='executable Node v22.23.5'):
        browser.resolve_node()


@pytest.mark.parametrize('error',[subprocess.TimeoutExpired('node',5),subprocess.CalledProcessError(1,'node'),FileNotFoundError('removed after lookup')])
def test_version_probe_failure_is_bounded_and_explicit(tmp_path,monkeypatch,error):
    node=executable(tmp_path/'node')
    monkeypatch.setattr(browser.shutil,'which',lambda name:str(node))
    calls=[]
    def fail(args,**kwargs):
        calls.append((args,kwargs));raise error
    monkeypatch.setattr(browser.subprocess,'run',fail)
    with pytest.raises(RuntimeError,match='could not verify'):
        browser.resolve_node()
    assert calls==[([str(node),'--version'],{'check':True,'capture_output':True,'text':True,'timeout':5})]
