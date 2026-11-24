"""Host-side GPU launch fence for legacy controllers; no model/CUDA imports.

The active two-A100 controller owns placement and cold switching. Historical
launchers still pass every Docker run/create/start through this allowlist so a
stopped GPU1/2 rollback cannot be revived by an old recovery command.
"""
from collections.abc import Mapping, Sequence
import json
from pathlib import Path
import re
import subprocess

from services.workers.gpu_policy import GPUProfileError, allowed_devices
from services.workers.gpu_policy import require_device as _require_device


def require_device(device):
    try:
        return _require_device(device)
    except GPUProfileError:
        raise GPUProfileError(
            f'GPU {device!r} is outside the active physical allowlist {allowed_devices()}. '
            'Use python -m infra.gpu.two_a100 for the two-A100 deployment; '
            'the legacy-four-a100 profile is reserved for explicit historical verification.'
        ) from None


def _indices(value):
    if not isinstance(value, str) or not re.fullmatch(r'device=[0-9]+(?:,[0-9]+)*', value):
        raise GPUProfileError('GPU launches require explicit physical device indices; use the two-A100 controller.')
    result = [int(item) for item in value.removeprefix('device=').split(',')]
    if len(set(result)) != len(result):
        raise GPUProfileError('Duplicate physical GPU requests are not permitted.')
    return tuple(require_device(item) for item in result)


def require_container_devices(row):
    """Validate an inspected existing cell before Docker START; never starts it."""
    if not isinstance(row, Mapping) or not isinstance(row.get('HostConfig'), Mapping):
        raise GPUProfileError('An inspected Docker device assignment is required before starting a container.')
    host = row['HostConfig']
    if host.get('Privileged'):
        raise GPUProfileError('Privileged containers bypass physical GPU isolation.')
    devices = host.get('Devices') or []
    if not isinstance(devices, list) or any(
        not isinstance(item, Mapping) or 'nvidia' in str(item.get('PathOnHost', '')).lower()
        or 'nvidia' in str(item.get('PathInContainer', '')).lower() for item in devices
    ):
        raise GPUProfileError('Direct NVIDIA device mounts bypass the physical GPU allowlist.')
    requests = host.get('DeviceRequests') or []
    if not isinstance(requests, list):
        raise GPUProfileError('The existing Docker GPU assignment is malformed.')
    for request in requests:
        if (not isinstance(request, Mapping) or not isinstance(request.get('DeviceIDs'), list)
                or not request['DeviceIDs'] or request.get('Count', 0) != 0):
            raise GPUProfileError('An existing GPU cell requires explicit physical device indices.')
        for ident in request['DeviceIDs']:
            if not isinstance(ident, str) or not re.fullmatch(r'[0-9]+', ident):
                raise GPUProfileError('An existing GPU cell requires physical index assignments.')
            require_device(int(ident))
    config = row.get('Config') or {}
    if not isinstance(config, Mapping):
        raise GPUProfileError('The existing Docker environment assignment is malformed.')
    environment = config.get('Env') or []
    visible = next((item.partition('=')[2] for item in environment
                    if isinstance(item, str) and item.startswith('NVIDIA_VISIBLE_DEVICES=')), None)
    if host.get('Runtime') == 'nvidia' and not requests and visible not in {'none', 'void', ''}:
        raise GPUProfileError('Implicit NVIDIA runtime access has no reviewed physical assignment.')
    return True


def _inspect(ident):
    response = subprocess.run(['docker', 'container', 'inspect', ident], capture_output=True,
                              text=True, timeout=10, check=True)
    try:
        rows = json.loads(response.stdout)
        if not isinstance(rows, list) or len(rows) != 1:
            raise ValueError()
        return rows[0]
    except (ValueError, TypeError, IndexError):
        raise GPUProfileError('The existing Docker GPU assignment could not be inspected.') from None


def guard_docker(arguments, *, inspect_container=None):
    """Fence actual Docker launch argv; CPU build/import and cleanup stay usable.

    IDs supplied to START are inspected with the Docker daemon before the caller
    executes that start. Tests can inject an inspection callable without Docker.
    """
    if not isinstance(arguments, Sequence) or isinstance(arguments, (str, bytes)):
        raise GPUProfileError('A structured command argument list is required.')
    args = [str(value) for value in arguments]
    if not args or Path(args[0]).name != 'docker':
        return
    position = 1
    valued = {'--config', '--context', '--host', '-H', '-c', '--log-level',
              '--tlscacert', '--tlscert', '--tlskey'}
    while position < len(args) and args[position].startswith('-'):
        flag = args[position]
        if flag in valued:
            position += 2
        elif any(flag.startswith(name + '=') for name in valued) or flag in {'--debug', '-D', '--tls', '--tlsverify'}:
            position += 1
        else:
            raise GPUProfileError('Unrecognized Docker global option; physical GPU launch cannot be verified.')
    if position >= len(args):
        return
    if args[position] == 'container':
        position += 1
    if position >= len(args):
        return
    action = args[position]
    values = args[position + 1:]
    if action == 'start':
        identities = []
        index = 0
        while index < len(values):
            value = values[index]
            if value in {'--detach-keys', '--checkpoint', '--checkpoint-dir'}:
                index += 2
            elif value.startswith(('--detach-keys=', '--checkpoint=', '--checkpoint-dir=')) or value in {'--attach', '-a', '--interactive', '-i'}:
                index += 1
            elif value == '--':
                identities.extend(values[index + 1:]); break
            elif value.startswith('-'):
                raise GPUProfileError('Unrecognized Docker start option; physical assignment cannot be verified.')
            else:
                identities.append(value); index += 1
        if not identities:
            raise GPUProfileError('An exact Docker container identity is required for start.')
        inspect = inspect_container or _inspect
        for ident in identities:
            require_container_devices(inspect(ident))
    elif action in {'run', 'create'}:
        gpu_values = []; runtime = None; visible = None
        for index, value in enumerate(values):
            if value == '--gpus':
                if index + 1 >= len(values):
                    raise GPUProfileError('An explicit GPU device assignment is required.')
                gpu_values.append(values[index + 1])
            elif value.startswith('--gpus='):
                gpu_values.append(value.removeprefix('--gpus='))
            elif value == '--runtime' and index + 1 < len(values):
                runtime = values[index + 1]
            elif value.startswith('--runtime='):
                runtime = value.removeprefix('--runtime=')
            elif value == '--privileged' or value.startswith('--privileged=') and value != '--privileged=false':
                raise GPUProfileError('Privileged Docker launches bypass physical GPU isolation.')
            elif value.startswith('--device=') and 'nvidia' in value.lower():
                raise GPUProfileError('Direct NVIDIA device mounts bypass physical GPU isolation.')
            elif value == '--device' and index + 1 < len(values) and 'nvidia' in values[index + 1].lower():
                raise GPUProfileError('Direct NVIDIA device mounts bypass physical GPU isolation.')
            elif value.startswith('NVIDIA_VISIBLE_DEVICES='):
                visible = value.partition('=')[2]
        for value in gpu_values:
            _indices(value)
        if runtime == 'nvidia' and not gpu_values and visible not in {'none', 'void', ''}:
            raise GPUProfileError('NVIDIA runtime launches require explicit allowlisted --gpus device indices.')
