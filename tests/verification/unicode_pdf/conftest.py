"""Component checks require the root's explicit isolated execution release."""
import os

import pytest


@pytest.fixture(autouse=True)
def explicit_component_release(monkeypatch):
    if os.environ.get('TULSHE_UNICODE_PDF_EXECUTION_RELEASE') != '1':
        pytest.skip('Explicit reviewed Unicode PDF component release required')
    assert os.environ.get('CUDA_VISIBLE_DEVICES') == ''
    assert os.environ.get('NVIDIA_VISIBLE_DEVICES') == 'void'
    assert os.environ.get('HF_HUB_OFFLINE') == '1'
    assert os.environ.get('DATABASE_URL') == 'postgresql://unicode_pdf:disabled@127.0.0.1:1/never_connect'
    import socket
    import subprocess
    def forbidden(*args, **kwargs):
        raise AssertionError('The PDF component cannot invoke network, database, codec or model processes')
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket, 'create_connection', forbidden)
    monkeypatch.setattr(subprocess, 'Popen', forbidden)
