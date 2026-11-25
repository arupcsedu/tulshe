"""Reuse fresh owned schemas, adding one exact API-phase decoder observer."""
import os
from pathlib import Path
import subprocess

import pytest

from tests.verification.workspace_documents.conftest import studio
from tests.verification.workspace_documents.support import child_custody


@pytest.fixture(scope='session', autouse=True)
def offline_decoder_custody():
    if os.environ.get('TULSHE_WORKSPACE_DOCUMENTS_EXECUTION_RELEASE') != '1':
        pytest.skip('Explicit owned upload-retention resource release required')
    folder = Path(os.environ['TULSHE_WORKSPACE_DOCUMENTS_RUN_FOLDER'])
    child_custody(folder)
    scratch = Path(os.environ['TULSHE_WORKSPACE_DOCUMENTS_SCRATCH'])
    from services.asset_processing.client import configuration
    from tests.verification.workspace_documents.decoder import install_observer
    before = subprocess.Popen
    rows, denied = install_observer(folder, scratch, configuration()['image_id'], maximum=16)
    try:
        yield rows
    finally:
        subprocess.Popen = before
        assert not denied, 'An API subprocess escaped the owned offline decoder scope'
