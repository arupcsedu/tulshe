"""CPU-only WAN cold-discovery authority, health and preparation fence checks."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from . import capacity, model_preparation as prep, model_preparation_worker as worker, routing
from . import test_model_preparation as base
from .test_model_preparation_media import PendingRuntimePurges
from services.workers.media.native import conditioned_registry as registry
from services.workers.media.native.conditioned import TARGETS


class WanColdPreparation(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root / '.data/conditioned-runtime/runtime.json'
        self.token = self.root / '.data/conditioned-wan/service.token'
        self.launch_path = self.root / '.data/conditioned-wan/profile.json'
        spec = TARGETS[prep.WAN_TARGET]
        profile = registry.profile_for(prep.WAN_TARGET)
        self.target = {
            'enabled': True, 'base_url': 'http://127.0.0.1:18110',
            'token_file': str(self.token), 'model_id': spec['model_id'],
            'upstream_revision': spec['revision'], 'release_id': profile['release_id'],
            'checkpoint_digest': profile['checkpoint_digest'],
            'runtime_image_digest': 'sha256:' + base.SHA,
            'adapter_digest': registry.expected_adapter_digest(prep.WAN_TARGET),
            'resource_pool_id': 'gpu-image', 'max_execution_seconds': 3000,
        }
        self.launch = {
            'target': prep.WAN_TARGET, 'model_path': '/models', 'source_path': '/opt/wan-src',
            'checkpoint_digest': profile['checkpoint_digest'], 'enabled': True,
            'license_approved': True, 'execution_approved': True,
        }
        self.cell = {'assigned_device': 4, 'id': base.SHA, 'image': 'sha256:' + base.SHA, 'fingerprint': base.SHA}
        self.settings = {'TULSHE_WAN_PREPARATION_ENABLED': '1', 'TULSHE_CONDITIONED_RUNTIME_FILE': str(self.runtime)}
        self.write(self.token, 'unit-private-wan-token-' + 'x' * 48, raw=True)
        self.publish()
        for control in (
            patch.object(prep, 'ROOT', self.root),
            patch.object(prep, 'operator_settings', side_effect=lambda: deepcopy(self.settings)),
            patch.dict(os.environ, self.settings),
        ):
            control.start()
            self.addCleanup(control.stop)

    def write(self, path, value, raw=False):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(value if raw else json.dumps(value))
        path.chmod(0o600)

    def publish(self):
        self.write(self.runtime, {'schema_version': '1.0.0', 'targets': {prep.WAN_TARGET: self.target}})
        self.write(self.launch_path, self.launch)
        self.write(self.root / '.data/two-a100/applied.json', {'profile': 'two-a100', 'cells': {'wan': self.cell}})

    def descriptor(self):
        return prep.runtime_profile(prep.WAN_CAPABILITY)

    def health(self, descriptor):
        value = {('adapter_digest' if key == 'conditioning_adapter_digest' else key): pin
                 for key, pin in descriptor['pins'].items()}
        return {**value, 'ready': True, 'target': prep.WAN_TARGET, 'capability_id': prep.WAN_CAPABILITY,
                'qualified': False, 'synthetic': False, 'resource_pool_id': 'gpu-image',
                'max_execution_seconds': 3000, 'environment_profile': 'gpu-staging',
                'native_source_revision': TARGETS[prep.WAN_TARGET]['source_revision']}

    def test_exact_installed_descriptor_never_calls_network_or_loads_model(self):
        with patch.object(httpx, 'Client', side_effect=AssertionError('Cold discovery is offline')):
            descriptor = self.descriptor()
        self.assertEqual(descriptor['physical_device'], 4)
        self.assertEqual(descriptor['controller_key'], 'wan')
        self.assertEqual(descriptor['profile_id'], 'wan22-performer-v1')
        self.assertEqual(descriptor['route'], 'native-conditioned-video')
        self.assertEqual(descriptor['pins']['conditioning_adapter_digest'], self.target['adapter_digest'])
        self.assertNotIn('adapter_digest', descriptor['pins'])
        self.assertNotIn('ltx', prep.PROFILES)
        self.assertEqual(prep.PreparationCreate(capability_id=prep.WAN_CAPABILITY).capability_id, prep.WAN_CAPABILITY)

    def test_optional_flag_is_matched_and_does_not_enable_ltx(self):
        self.assertEqual(prep.configured_profiles(), prep.BASE_PROFILES | {prep.WAN_CAPABILITY})
        for operator, process in [('0', '1'), ('1', '0'), ('', '1'), ('1', '')]:
            with self.subTest(operator=operator, process=process):
                self.settings['TULSHE_WAN_PREPARATION_ENABLED'] = operator
                with patch.dict(os.environ, {'TULSHE_WAN_PREPARATION_ENABLED': process}), self.assertRaises(ValueError):
                    self.descriptor()
        self.settings = {'TULSHE_LTX_ENABLED': '1'}
        self.assertEqual(prep.configured_profiles(), prep.BASE_PROFILES)

    def test_configuration_withdrawal_wrong_pins_placement_or_origin_fail_closed(self):
        variants = [
            ('disabled', lambda: self.target.update(enabled=False)),
            ('wrong revision', lambda: self.target.update(upstream_revision='other')),
            ('wrong source', lambda: self.target.update(adapter_digest='e' * 64)),
            ('wrong checkpoint', lambda: self.target.update(checkpoint_digest='f' * 64)),
            ('wrong origin', lambda: self.target.update(base_url='http://127.0.0.1:9999')),
            ('wrong pool', lambda: self.target.update(resource_pool_id='gpu-media')),
            ('wrong execution', lambda: self.target.update(max_execution_seconds=600)),
            ('wrong cell', lambda: self.cell.update(assigned_device=0)),
            ('wrong installed image', lambda: self.cell.update(image='sha256:' + 'f' * 64)),
            ('license withdrawn', lambda: self.launch.update(license_approved=False)),
            ('execution withdrawn', lambda: self.launch.update(execution_approved=False)),
            ('launch disabled', lambda: self.launch.update(enabled=False)),
            ('launch checkpoint changed', lambda: self.launch.update(checkpoint_digest='f' * 64)),
            ('unapproved source path', lambda: self.launch.update(source_path='/tmp/other-source')),
        ]
        original = deepcopy((self.target, self.cell, self.launch))
        for label, change in variants:
            self.target, self.cell, self.launch = deepcopy(original)
            change()
            self.publish()
            with self.subTest(label=label), self.assertRaises(ValueError):
                self.descriptor()

    def test_private_config_identity_and_launch_custody_are_required(self):
        for path in (self.runtime, self.token, self.launch_path):
            with self.subTest(path=path.name):
                path.chmod(0o644)
                with self.assertRaises(ValueError):
                    self.descriptor()
                path.chmod(0o600)
        self.settings['TULSHE_CONDITIONED_RUNTIME_FILE'] = str(self.launch_path)
        with self.assertRaises(ValueError):
            self.descriptor()
        self.settings['TULSHE_CONDITIONED_RUNTIME_FILE'] = str(self.runtime)
        self.write(self.runtime, {'schema_version': '1.0.0', 'targets': []})
        with self.assertRaises(ValueError):
            self.descriptor()

    def test_health_is_authenticated_get_only_and_every_exact_pin_is_required(self):
        descriptor = self.descriptor()
        health = self.health(descriptor)
        calls = []
        def response(request):
            calls.append((request.method, str(request.url)))
            self.assertTrue(request.headers['Authorization'].startswith('Bearer '))
            return httpx.Response(200, json=health)
        transport = httpx.MockTransport(response)
        self.assertTrue(prep.live(descriptor, transport=transport))
        self.assertEqual(calls, [('GET', 'http://127.0.0.1:18110/healthz')])
        for field in self.health(descriptor):
            original = health[field]
            health[field] = 'wrong' if type(original) is not bool else not original
            with self.subTest(field=field):
                self.assertFalse(prep.live(descriptor, transport=transport))
            health[field] = original

    def test_healthy_ready_never_overrides_withdrawn_authority_or_quality(self):
        descriptor = self.descriptor()
        self.launch['license_approved'] = False
        self.publish()
        with patch.object(httpx, 'Client', side_effect=AssertionError('Do not probe withdrawn authority')):
            self.assertFalse(prep.live(descriptor))

    def test_free_plan_rejected_before_authority_or_hardware_access(self):
        with patch.object(prep, 'enabled', return_value=True), patch.object(prep, 'runtime_profile', side_effect=AssertionError('No access before entitlement')):
            with self.assertRaises(HTTPException) as raised:
                prep.resolve(None, {'plan': 'free'}, prep.WAN_CAPABILITY)
        self.assertEqual(raised.exception.status_code, 403)

    def test_cold_discoverability_preserves_real_availability_inputs_and_no_auto(self):
        descriptor = self.descriptor()
        cap = {'id': prep.WAN_CAPABILITY, 'mode': 'video', 'available': False, 'qualified': False,
               'auto_eligible': False, 'readiness': 'blocked', 'unavailable_code': 'route_unavailable',
               'conditioning': {'reference_image': 'required', 'master_audio': 'required', 'performer_consent_required': True},
               'inputs': ['text', 'reference_image', 'master_audio'],
               **prep.public_pins(descriptor['pins'])}
        with patch.object(prep, 'enabled', return_value=True), patch.object(prep, 'resolve', return_value=(descriptor, base.SHA)), patch.object(routing, 'preview', return_value={}):
            output = prep.decorate(None, base.W, {'capabilities': [cap]})['capabilities'][0]
        self.assertFalse(output['available'])
        self.assertFalse(output['qualified'])
        self.assertFalse(output['auto_eligible'])
        self.assertEqual(output['conditioning'], cap['conditioning'])
        self.assertEqual(output['inputs'], cap['inputs'])
        self.assertEqual(output['preparation']['profile_id'], 'wan22-performer-v1')
        self.assertTrue(output['preparation']['available'])

    def test_opt_in_and_runtime_path_changes_invalidate_operator_binding(self):
        original = prep.operator_binding()
        self.settings['TULSHE_WAN_PREPARATION_ENABLED'] = '0'
        self.assertNotEqual(prep.operator_binding(), original)
        self.settings['TULSHE_WAN_PREPARATION_ENABLED'] = '1'
        self.settings['TULSHE_CONDITIONED_RUNTIME_FILE'] += '.changed'
        self.assertNotEqual(prep.operator_binding(), original)


class WanDeviceFences(unittest.TestCase):
    setUp = base.Cases.setUp
    tearDown = base.Cases.tearDown
    accept = base.Cases.accept
    consumer = base.Cases.consumer

    def wan(self):
        profile = deepcopy(base.PROFILE)
        profile.update(profile_id='wan22-performer-v1', capability_id=prep.WAN_CAPABILITY,
                       controller_key='wan', physical_device=4, route='native-conditioned-video')
        prep.resolve.return_value = (profile, base.SHA)
        return profile

    def test_durable_wan_activation_intent_and_grace_use_physical4_only(self):
        profile = self.wan()
        self.accept(body={'capability_id': prep.WAN_CAPABILITY})
        obj, events, live, stack, controls = self.consumer()
        with stack:
            for control in controls:
                stack.enter_context(control)
            self.assertTrue(obj.locked_once())
        self.assertEqual(self.db.rows[0]['activation_intent']['physical_device'], 4)
        self.assertEqual(self.db.protects[4]['profile_id'], profile['profile_id'])
        self.assertIsNone(self.db.protect['profile_id'])
        self.assertEqual([row for row in events if type(row) is tuple], [('activate', 'wan')])

    def test_pending_peer_cleanup_blocks_wan_and_exact_original_recovery_requires_all_pins(self):
        helper = PendingRuntimePurges()
        profile = helper.profile(prep.WAN_CAPABILITY)
        profile['pins']['conditioning_adapter_digest'] = 'b' * 64
        original = helper.pending(prep.WAN_CAPABILITY)
        original['payload']['conditioning_adapter_digest'] = 'b' * 64
        self.assertFalse(worker.runtime_purge_busy(helper.Conn([original]), 4, profile))
        self.assertTrue(worker.runtime_purge_busy(helper.Conn([original]), 4))
        self.assertFalse(worker.runtime_purge_busy(helper.Conn([original]), 0))
        for key in ('capability_id', *prep.public_pins(profile['pins'])):
            stale = deepcopy(original)
            stale['payload'].pop(key)
            self.assertTrue(worker.runtime_purge_busy(helper.Conn([stale]), 4, profile), key)
        peer = helper.pending('song-acestep15')
        self.assertTrue(worker.runtime_purge_busy(helper.Conn([original, peer]), 4, profile))

    def test_wan_purge_committed_inside_maintenance_prevents_handoff(self):
        self.wan()
        self.accept(body={'capability_id': prep.WAN_CAPABILITY})
        obj, events, live, stack, controls = self.consumer()
        with stack:
            for control in controls:
                stack.enter_context(control)
            stack.enter_context(patch.object(worker, 'runtime_purge_busy', return_value=True))
            self.assertFalse(obj.locked_once())
        self.assertIn('authoritative-idle', events)
        self.assertIsNone(self.db.rows[0]['activation_token'])
        self.assertEqual(self.db.rows[0]['state'], 'queued')


def test_additive043_closes_capability_device_allowlist_without_lifecycle_or_billing():
    raw = (prep.ROOT / 'services/api/migrations/043_model_preparations_wan.sql').read_text()
    statements = ' '.join(line for line in raw.splitlines() if not line.startswith('--'))
    assert set(re.findall("'([^']+)'", statements)) == set(prep.PROFILES)-{'video-ltx25-audio','video-ltx25','video-wan22','image-flux-klein-edit'}
    assert statements.count('ALTER TABLE model_preparations') == 1
    assert statements.count(';') == 1
    assert "'video-wan22-performer') AND physical_device=4" in statements
    for forbidden in ('INSERT', 'UPDATE', 'DELETE', 'CREATE TABLE', 'activation_token', 'reservations', 'credit_lots'):
        assert forbidden not in statements


if __name__ == '__main__':
    unittest.main()
