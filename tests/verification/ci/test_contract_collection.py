"""Prevent contract guards from silently falling outside local or hosted CI."""
import os
import subprocess
import sys

from tools.ci import run as ci


def test_every_discovered_contract_guard_runs_in_default_and_hosted_pytest():
    def collect(command):
        result=subprocess.run([*command,'--collect-only','-p','no:cacheprovider'],cwd=ci.ROOT,
            env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=120)
        assert result.returncode==0,result.stdout+result.stderr
        return {line.strip() for line in result.stdout.splitlines()
            if line.startswith('contracts/checks/test_') and '::' in line}
    guards=collect([sys.executable,'-m','pytest','-q','contracts/checks'])
    modules={path.relative_to(ci.ROOT).as_posix() for path in (ci.ROOT/'contracts/checks').glob('test_*.py')}
    assert modules and {node.split('::')[0] for node in guards}==modules
    assert guards<=collect([sys.executable,'-m','pytest','-q'])
    assert guards<=collect(ci.python_command(junit=None))
