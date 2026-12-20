#!/usr/bin/env python3
"""Export an authenticated read-only intake; optionally observe only GPUs 0/4.

No native action, evidence registration, service control or fault recovery is
performed. The output is a private unsigned handoff, not an authorization.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import urllib.error
import urllib.parse
import urllib.request


def private_session(filename):
    fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > 1024*1024:
            raise ValueError('Session profile must be an owned private regular file.')
        with os.fdopen(fd, encoding='utf-8') as stream:
            fd = -1
            value = json.load(stream)
        token = value.get('token')
        if type(token) is not str or not 16 <= len(token) <= 4096 or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise ValueError('Session profile has no usable token.')
        return token
    finally:
        if fd >= 0:
            os.close(fd)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward session credentials to another destination.


def fetch(token, campaign, workspace, protocol, port):
    url = ('http://127.0.0.1:'+str(port)+'/v1/model-lab/curriculum/campaigns/'
           +urllib.parse.quote(campaign, safe='')+'/dependencies?method_protocol='+protocol)
    request = urllib.request.Request(url, headers={'Authorization':'Bearer '+token, 'X-Workspace-ID':workspace})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=30) as response:
            raw = response.read(2*1024*1024+1)
        if len(raw) > 2*1024*1024:
            raise ValueError('Dependency response exceeded its bounded size.')
        result = json.loads(raw)
    except urllib.error.HTTPError as error:
        raise ValueError('Dependency endpoint returned HTTP '+str(error.code)+'. Use a current authentic session; no renewal was attempted.') from None
    if (type(result) is not dict or result.get('schema_version') != 'ltx-campaign-dependency-intake-v1'
        or result.get('scope', {}).get('campaign_id') != campaign
        or result['scope'].get('workspace_id') != workspace
        or result['scope'].get('proposed_method_protocol') != protocol
        or any(result.get(k) is not False for k in ['admission_granted','providers_probed','dataset_media_read','resources_observed'])):
        raise ValueError('Dependency response has invalid scope or authority claims.')
    return result


def observe_resources(project):
    result = {'schema_version':'ltx-readonly-resource-observation-v1', 'gpus':None,
              'gpu_query_state':'unavailable', 'fault_fences':[], 'recovery_attempted':False,
              'ownership_verified':False, 'native_admission_granted':False}
    try:
        query = subprocess.run(['nvidia-smi', '--id=0,4',
            '--query-gpu=index,memory.used,memory.total,utilization.gpu', '--format=csv,noheader,nounits'],
            check=True, capture_output=True, text=True, timeout=15)
        rows = [[int(v.strip()) for v in line.split(',')] for line in query.stdout.splitlines()]
        if len(rows) != 2 or {r[0] for r in rows} != {0,4} or any(len(r) != 4 or any(v < 0 for v in r) for r in rows):
            raise ValueError('Invalid resource metadata.')
        result['gpus'] = [{'physical_index':i, 'used_mib':used, 'total_mib':total, 'utilization_percent':util}
                          for i,used,total,util in rows]
        result['gpu_query_state'] = 'observed'
    except (OSError, ValueError, subprocess.SubprocessError):
        pass  # Unavailable is never translated into zero utilization or free GPUs.
    for i in (0,4):
        path = Path(project)/'.data/two-a100/devices'/str(i)/'controller.poison'
        record = {'physical_index':i, 'state':'unavailable', 'sha256':None}
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > 1024*1024:
                    raise ValueError('Invalid fault fence.')
                raw = os.read(fd, 1024*1024+1)
                if len(raw) > 1024*1024:
                    raise ValueError('Invalid fault fence.')
                record.update(state='present', sha256=hashlib.sha256(raw).hexdigest())
            finally:
                os.close(fd)
        except FileNotFoundError:
            record['state'] = 'absent'
        except (OSError, ValueError):
            pass
        result['fault_fences'].append(record)
    return result


def write_new(filename, result):
    raw = (json.dumps(result, sort_keys=True, indent=2, allow_nan=False)+'\n').encode()
    fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session-profile', required=True)
    parser.add_argument('--campaign-id', required=True)
    parser.add_argument('--workspace-id', required=True)
    parser.add_argument('--method-protocol', choices=['physical_v1','perceived_camera_v1'], default='physical_v1')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--output', required=True)
    parser.add_argument('--observe-resources', action='store_true')
    parser.add_argument('--project-home', default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    if any(not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', x) for x in [args.campaign_id,args.workspace_id]) or not 1 <= args.port <= 65535:
        parser.error('Invalid campaign, workspace or loopback port.')
    try:
        result = fetch(private_session(args.session_profile), args.campaign_id, args.workspace_id, args.method_protocol, args.port)
        if args.observe_resources:
            result['resource_observation'] = observe_resources(args.project_home)
        write_new(args.output, result)
    except (OSError, ValueError, urllib.error.URLError):
        parser.exit(1, 'Dependency export failed. Check the local endpoint, authentic session and private output path; no work was admitted.\n')
    print('Saved private unsigned dependency handoff. No native action or evidence registration was performed.')


if __name__ == '__main__':
    main()
