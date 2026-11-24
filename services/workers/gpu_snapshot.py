"""Bounded, read-only GPU deployment observations for durable staff actions.

Imports do not inspect Docker, files or devices. Public results contain only
fixed profile names, booleans, bounded counts and observation timestamps.
"""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import stat
import time

from .gpu_policy import DEFAULT_PROFILE

GROUPS = {0: ('text', 'research', 'image'),
          4: ('speech', 'music', 'music120', 'video', 'video720', 'effects',
              'conditioned-image', 'conditioned-audio', 'wan')}
REASONS = {'maintenance', 'fault', 'foreign_allocation', 'unconfigured', 'observation_failed'}
FAILURES = {'not_applied', 'profile_mismatch', 'configuration_invalid', 'observation_failed'}


def sanitize_snapshot(value):
    """Validate and copy the complete public shape; never expose extra fields."""
    if not isinstance(value, dict) or set(value) != {
        'schema_version', 'observed_at', 'profile', 'allowed_devices', 'maximum_a100_devices',
        'runtime_mode', 'controller_state', 'reason_code', 'devices',
        'model_health_checked', 'live_model_qualification'}:
        raise ValueError('Invalid GPU observation fields.')
    if (value['schema_version'] != '1.0.0' or value['profile'] != DEFAULT_PROFILE
            or value['allowed_devices'] != [0, 4] or any(type(device) is not int for device in value['allowed_devices'])
            or type(value['maximum_a100_devices']) is not int or value['maximum_a100_devices'] != 2
            or value['runtime_mode'] != 'exclusive-cold-profiles'
            or value['model_health_checked'] is not False or value['live_model_qualification'] is not False
            or not isinstance(value['controller_state'],str)
            or value['controller_state'] not in {'observed', 'unconfigured', 'unavailable'}):
        raise ValueError('Invalid GPU observation policy.')
    stamp = value['observed_at']
    if not isinstance(stamp, str) or not 1 <= len(stamp) <= 64:
        raise ValueError('Invalid GPU observation time.')
    observed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    if observed.utcoffset() is None:
        raise ValueError('Invalid GPU observation time.')
    if ((value['controller_state'] == 'observed' and value['reason_code'] is not None)
            or (value['controller_state'] != 'observed' and
                (not isinstance(value['reason_code'],str) or value['reason_code'] not in FAILURES))):
        raise ValueError('Invalid GPU observation reason.')
    if not isinstance(value['devices'], list) or len(value['devices']) != 2:
        raise ValueError('Invalid GPU observation device count.')
    devices = []
    for device, row in zip(GROUPS, value['devices']):
        if not isinstance(row, dict) or set(row) != {'device', 'cold_profiles', 'running_profiles',
                'maintenance', 'fault', 'foreign_allocation_count', 'blocked_reasons'}:
            raise ValueError('Invalid GPU device observation fields.')
        running = row['running_profiles']; count = row['foreign_allocation_count']; reasons = row['blocked_reasons']
        if (type(row['device']) is not int or row['device'] != device or row['cold_profiles'] != list(GROUPS[device])
                or any(item is not None and type(item) is not bool for item in [row['maintenance'], row['fault']])
                or count is not None and (type(count) is not int or not 0 <= count <= 256)
                or not isinstance(reasons, list) or len(reasons) > len(REASONS)
                or any(not isinstance(reason, str) or reason not in REASONS for reason in reasons)
                or len(set(reasons)) != len(reasons)):
            raise ValueError('Invalid GPU device observation values.')
        if running is not None and (not isinstance(running, list) or len(running) > 1
                or any(not isinstance(name, str) or name not in GROUPS[device] for name in running)):
            raise ValueError('Invalid GPU running profile observation.')
        if value['controller_state'] != 'observed' and (running is not None or count is not None):
            raise ValueError('Unavailable GPU observations cannot report known running state.')
        if value['controller_state'] == 'observed' and (running is None or count is None):
            raise ValueError('Observed GPU state must include running and allocation observations.')
        expected = []
        if row['maintenance'] is True: expected.append('maintenance')
        if row['fault'] is True: expected.append('fault')
        if count: expected.append('foreign_allocation')
        if value['controller_state'] == 'unconfigured': expected.append('unconfigured')
        if (value['controller_state'] == 'unavailable'
                or row['maintenance'] is None or row['fault'] is None): expected.append('observation_failed')
        if reasons != expected:
            raise ValueError('GPU blocking reasons do not agree with observations.')
        devices.append({**row, 'cold_profiles': list(row['cold_profiles']),
                        'running_profiles': list(running) if running is not None else None,
                        'blocked_reasons': list(reasons)})
    return {**value, 'allowed_devices': [0, 4], 'devices': devices}


def _maintenance(path):
    try: path.lstat(); return True
    except FileNotFoundError: return False
    except OSError: return None


def _fault(folder):
    try:
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode): return None
        with os.scandir(folder) as entries:
            for index, entry in enumerate(entries):
                if entry.name.endswith('.poison'): return True
                if index >= 255: return None
        return False
    except FileNotFoundError: return False
    except OSError: return None


def _device_fault(root,device):
    # The controller deliberately retains all historical fences on either GPU.
    states=[_fault(folder) for folder in (root/'two-a100/devices'/str(device),
        root/'media-gpu4',root/'gpu1-shared',root/'resident-hardening/devices')]
    return True if any(value is True for value in states) else None if any(value is None for value in states) else False


def _docker(controller):
    """Use only GET, a 30-second total bound and at most256 running records."""
    import httpx
    class GetOnlyTransport(httpx.BaseTransport):
        def __init__(self):self.inner=httpx.HTTPTransport(uds='/var/run/docker.sock')
        def handle_request(self,request):
            if request.method!='GET':raise ValueError('GPU observation permits Docker GET only.')
            return self.inner.handle_request(request)
        def close(self):self.inner.close()
    class ReadOnlyDocker(controller.Docker):
        def __init__(self):
            self.deadline = time.monotonic() + 30
            self.client = httpx.Client(transport=GetOnlyTransport(),
                base_url='http://docker', timeout=3, trust_env=False)
            try:
                response = self.client.get('/version'); response.raise_for_status()
                version = response.json()['ApiVersion']
                if not isinstance(version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+', version):
                    raise ValueError('Invalid Docker API version.')
                self.prefix = '/v' + version
            except BaseException:
                self.client.close(); raise

        def call(self, method, path, **kwargs):
            if method != 'GET': raise ValueError('GPU observation permits Docker GET only.')
            remaining = self.deadline - time.monotonic()
            if remaining <= 0: raise TimeoutError('GPU observation deadline elapsed.')
            kwargs['timeout'] = min(3, remaining)
            value = super().call(method, path, **kwargs)
            if path == '/containers/json' and (not isinstance(value, list) or len(value) > 256):
                raise ValueError('GPU observation container inventory is not bounded.')
            return value
    return ReadOnlyDocker()


def collect_snapshot(*, data_root=None, controller=None, docker_factory=None, observed_at=None):
    """Collect deployment configuration and fences, never model health/inference."""
    root = Path(data_root or os.getenv('TULSHE_DATA_ROOT') or Path(__file__).resolve().parents[2] / '.data')
    result = {'schema_version': '1.0.0', 'observed_at': (observed_at or datetime.now(timezone.utc)).isoformat(),
              'profile': DEFAULT_PROFILE, 'allowed_devices': [0, 4], 'maximum_a100_devices': 2,
              'runtime_mode': 'exclusive-cold-profiles', 'controller_state': 'unavailable',
              'reason_code': 'observation_failed', 'model_health_checked': False,
              'live_model_qualification': False, 'devices': []}
    for device in GROUPS:
        result['devices'].append({'device': device, 'cold_profiles': list(GROUPS[device]),
            'running_profiles': None, 'maintenance': _maintenance(root / 'two-a100/maintenance' / (str(device) + '.json')),
            'fault': _device_fault(root,device), 'foreign_allocation_count': None,
            'blocked_reasons': []})
    docker = None
    try:
        if os.getenv('TULSHE_GPU_PROFILE',DEFAULT_PROFILE) != DEFAULT_PROFILE:
            result['reason_code'] = 'profile_mismatch'
        else:
            if controller is None:
                from infra.gpu import two_a100 as controller
            if (root / 'two-a100').resolve() != controller.STATE.resolve():
                result['reason_code'] = 'configuration_invalid'
            else:
                path = controller.STATE / 'applied.json'
                try: info = path.lstat()
                except FileNotFoundError:
                    result.update(controller_state='unconfigured', reason_code='not_applied')
                else:
                    if not stat.S_ISREG(info.st_mode): raise ValueError('Invalid applied GPU state file.')
                    controller.layout()
                    docker = (docker_factory or _docker)(controller)
                    current = controller.status(docker)
                    cells = current['cells']
                    if (current['profile'] != DEFAULT_PROFILE or current['allowed_devices'] != [0, 4]
                            or set(cells) != {name for names in GROUPS.values() for name in names}):
                        raise ValueError('Invalid GPU profile registry.')
                    owned = {cell['container_id'] for cell in cells.values()}
                    observations = []
                    for device in GROUPS:
                        running = current['running_profiles'].get(device, current['running_profiles'].get(str(device)))
                        expected_running = [name for name in GROUPS[device] if cells[name]['running']]
                        if running != expected_running or any(cells[name]['device'] != device or type(cells[name]['running']) is not bool for name in GROUPS[device]):
                            raise ValueError('Invalid GPU running profile registry.')
                        foreign = controller.foreign_allocations(docker, device, owned)
                        if not isinstance(foreign, list) or len(foreign) > 256:
                            raise ValueError('Invalid foreign GPU observation count.')
                        observations.append((running, len(foreign)))
                    for row, (running, count) in zip(result['devices'], observations):
                        row.update(running_profiles=running, foreign_allocation_count=count)
                    result.update(controller_state='observed', reason_code=None)
    except Exception:
        # Never return exception text, Docker bodies, paths or service credentials.
        result.update(controller_state='unavailable', reason_code='observation_failed')
        for row in result['devices']:
            row.update(running_profiles=None, foreign_allocation_count=None)
    finally:
        if docker is not None:
            client = getattr(docker, 'client', None)
            if client is not None:
                try:client.close()
                except Exception:
                    result.update(controller_state='unavailable',reason_code='observation_failed')
                    for row in result['devices']:row.update(running_profiles=None,foreign_allocation_count=None)
    for row in result['devices']:
        reasons = []
        if row['maintenance'] is True: reasons.append('maintenance')
        if row['fault'] is True: reasons.append('fault')
        if row['foreign_allocation_count']: reasons.append('foreign_allocation')
        if result['controller_state'] == 'unconfigured': reasons.append('unconfigured')
        if result['controller_state'] == 'unavailable' or row['maintenance'] is None or row['fault'] is None:
            reasons.append('observation_failed')
        row['blocked_reasons'] = reasons
    return sanitize_snapshot(result)
