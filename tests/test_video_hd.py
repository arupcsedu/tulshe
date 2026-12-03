"""Pure contract tests. They never initialize Torch, CUDA, a worker or a decoder."""
import sys
import tempfile
import unittest
from types import ModuleType, SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch
import httpx

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from services.workers.media.native import video_hd as hd
from services.workers.media.native import video_hd_engine as engine
from services.workers.media.native import video_hd_client as client
from services.workers.media.native.validation import MediaError


class HDContractTests(unittest.TestCase):
    def test_two_profiles_express_actual_native_and_cropped_geometry(self):
        a, b = hd.geometry(hd.CAPABILITY_720), hd.geometry(hd.CAPABILITY_1080)
        self.assertEqual(a['raw_generated_geometry'], [1280, 720])
        self.assertEqual(a['final_geometry'], [1280, 720])
        self.assertEqual(b['raw_generated_geometry'], [1920, 1088])
        self.assertEqual(b['final_geometry'], [1920, 1080])
        self.assertEqual(b['crop_pixels'], {'top': 4, 'bottom': 4, 'left': 0, 'right': 0})
        self.assertFalse(b['native_1080_generation'])
        self.assertFalse(b['spatial_resampling'])
        self.assertEqual(b['sr_evaluations'], 0)

    def test_fixed_settings_reject_six_seconds_sr_and_wrong_geometry(self):
        for value in [{'duration_seconds': 6}, {'sr_steps': 2}, {'width': 1920}, {'seed': True}, {'height': 720.0}]:
            with self.subTest(value=value), self.assertRaises(MediaError):
                hd.settings('A mountain lake.', value)
        self.assertEqual(hd.settings('A mountain lake.', capability_id=hd.CAPABILITY_1080)['height'], 1080)

    def test_control_non_ascii_and_invalid_prompt_rejected(self):
        for value in ['', ' ', 'x' * 385, 'hello\nworld', 'café', '\ud800', None, {}]:
            with self.subTest(value=repr(value)), self.assertRaises(MediaError):
                hd.settings(value)

    def test_unknown_profile_and_wrong_parameter_types_rejected(self):
        for value in ['unknown', [], None, {}]:
            with self.subTest(value=value), self.assertRaises(MediaError):
                hd.profile(value)
        for value in [False, [], '5']:
            with self.assertRaises(MediaError):
                hd.settings('A lake.', value)

    def test_profile_is_not_mutable_through_return_value(self):
        p = hd.profile(); p['width'] = 1
        self.assertEqual(hd.profile()['width'], 1280)

    def test_exact_crop_removes_only_four_rows_each_side(self):
        class Frame:
            shape = (1088, 1920, 3)
            def __getitem__(self, value): return value
        crop = engine.crop_frame(Frame(), hd.CAPABILITY_1080)
        self.assertEqual(crop, (slice(4, 1084), slice(None), slice(None)))
        with self.assertRaises(MediaError):
            engine.crop_frame(Frame(), hd.CAPABILITY_720)

    def test_real_generate_entry_reaches_cuda_guard_for_both_profiles(self):
        class CudaBoundaryReached(Exception):
            pass
        class NoNumericalWork(ModuleType):
            def __getattr__(self, name):
                raise AssertionError('NumPy must not be used before the CUDA boundary: ' + name)
        # This is a pre-numerical entry test. The host has no NumPy installed;
        # the inert import placeholder fails on every attribute access.
        numpy = NoNumericalWork('numpy')
        for capability in (hd.CAPABILITY_720, hd.CAPABILITY_1080):
            with self.subTest(capability=capability):
                count = Mock(side_effect=CudaBoundaryReached)
                torch = ModuleType('torch'); torch.cuda = SimpleNamespace(device_count=count)
                diffusers = ModuleType('diffusers'); diffusers.Kandinsky6TI2VAPipeline = object
                with patch.dict(sys.modules, {'numpy': numpy, 'torch': torch, 'diffusers': diffusers}):
                    with self.assertRaises(CudaBoundaryReached):
                        engine._generate('A mountain lake.', '/unused.mp4', 'GPU-' + '0' * 36,
                                         lambda: False, capability)
                count.assert_called_once_with()
                self.assertEqual(engine.GPU_PROGRESS['sr_evaluations'], 0)
                self.assertEqual(engine.GPU_PROGRESS['base_evaluations'], 0)
                self.assertEqual(engine.GPU_PROGRESS['generation_chains_started'], 0)
                self.assertEqual(engine.GPU_PROGRESS['raw_generated_geometry'], hd.geometry(capability)['raw_generated_geometry'])

    def test_health_performs_no_cuda_or_model_load(self):
        obj = engine.NativeVideoHDGenerator.__new__(engine.NativeVideoHDGenerator)
        obj.capability_id = hd.CAPABILITY_1080; obj.profile = hd.profile(hd.CAPABILITY_1080)
        obj.runtime_digest = 'sha256:' + 'b' * 64; obj.active = False
        with patch.object(engine, 'source_digest', return_value='a' * 64), patch('services.workers.gpu_device.fenced', return_value=False):
            info = obj.health()
        self.assertTrue(info['ready']); self.assertEqual(info['resident_model_loads'], 0)
        self.assertEqual(info['max_execution_seconds'], 1800)
        self.assertEqual(info['raw_generated_geometry'], [1920, 1088])
        self.assertNotIn('torch', sys.modules)


class ClientRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.ident = hd.CAPABILITY_720
        self.p = hd.profile(self.ident); self.calls = []
        self.pins = {'model_id': hd.MODEL, 'release_id': self.p['release_id'], 'checkpoint_digest': hd.CHECKPOINT,
            'runtime_image_digest': 'sha256:' + 'b' * 64, 'adapter_digest': 'a' * 64}
        self.config = {**self.pins, 'base_url': 'http://127.0.0.1:18115'}
        self.health = {**self.pins, 'ready': True, 'capability_id': self.ident, 'max_duration_seconds': 5,
            'max_execution_seconds': 900, 'resource_pool_id': 'gpu-media', **hd.geometry(self.ident)}

    def run_client(self, handler, **kwargs):
        with patch.object(client, 'configuration', return_value=(self.config, 't' * 32)), patch.object(client, 'source_digest', return_value='a' * 64):
            return client.generate_video_hd('A lake.', {}, '/unused-output.mp4', job_id='job-1', workspace_id='workspace-1',
                _transport=httpx.MockTransport(handler), _sleep=lambda _: None, **kwargs)

    def test_lost_submit_and_absent_receipt_never_resubmit(self):
        def handler(request):
            self.calls.append((request.method, request.url.path))
            if request.url.path == '/healthz': return httpx.Response(200, json=self.health)
            if request.method == 'POST': raise httpx.ReadTimeout('Response lost')
            return httpx.Response(404, json={})
        with self.assertRaises(MediaError) as caught:
            self.run_client(handler)
        self.assertEqual(caught.exception.code, 'ATTEMPT_UNKNOWN')
        self.assertEqual(sum(method == 'POST' for method, _ in self.calls), 1)

    def test_wrong_worker_geometry_prevents_dispatch(self):
        health = {**self.health, 'raw_generated_geometry': [768, 432]}
        def handler(request):
            self.calls.append(request.method); return httpx.Response(200, json=health)
        with self.assertRaises(MediaError) as caught:
            self.run_client(handler)
        self.assertEqual(caught.exception.code, 'RELEASE_MISMATCH')
        self.assertEqual(self.calls, ['GET'])

    def test_completed_upscaled_receipt_rejected_before_quarantine(self):
        meta = {**self.pins, **hd.geometry(self.ident), 'capability_id': self.ident, 'duration_limit_seconds': 5,
            'num_inference_steps': 10, 'generation_chains': 1, 'base_transformer_evaluations': 10,
            'sr_transformer_evaluations': 0, 'input_training_included': False,
            'raw_generated_frames': {'shape': [121, 432, 768, 3], 'sha256': 'c' * 64},
            'final_frames': {'shape': [121, 720, 1280, 3], 'sha256': 'd' * 64, 'dtype': 'uint8'}, 'final_resize': 'none'}
        def handler(request):
            if request.url.path == '/healthz': return httpx.Response(200, json=self.health)
            return httpx.Response(202, json={'state': 'completed', 'request_id': 'job-1', 'job_id': 'job-1',
                'workspace_id': 'workspace-1', 'metadata': meta, 'video_base64': ''})
        with self.assertRaises(MediaError) as caught:
            self.run_client(handler)
        self.assertEqual(caught.exception.code, 'MANIFEST_MISMATCH')

    def test_cancelled_before_dispatch_does_not_contact_worker(self):
        def handler(request):
            self.calls.append(request.method); raise AssertionError('Unexpected dispatch')
        with self.assertRaises(InterruptedError): self.run_client(handler, cancelled=lambda: True)
        self.assertEqual(self.calls, [])


class DecodeAdmissionTests(unittest.TestCase):
    def proof(self, *, width=1920, height=1080, frames=121):
        return {'_sandbox': {'full_decode': True}, 'streams': [
            {'codec_type': 'video', 'width': width, 'height': height, 'codec_name': 'h264', 'nb_read_frames': str(frames),
             'r_frame_rate': '24/1', 'duration': '5.041667'},
            {'codec_type': 'audio', 'codec_name': 'aac', 'sample_rate': '44100', 'channels': 2, 'duration': '5.04'}]}

    def validate(self, proof):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'video.mp4'; path.write_bytes(b'x' * 2048)
            with patch('services.asset_processing.client.probe', return_value=proof):
                return hd.validate_video(path, capability_id=hd.CAPABILITY_1080)

    def test_full_decode_proof_accepts_exact_1080_output(self):
        meta = self.validate(self.proof())
        self.assertEqual((meta['width'], meta['height'], meta['frame_count']), (1920, 1080, 121))

    def test_raw1088_or_frame_loss_never_published(self):
        for proof in [self.proof(height=1088), self.proof(frames=120), self.proof(width=1280, height=720)]:
            with self.assertRaises(MediaError): self.validate(proof)

    def test_incomplete_decode_or_missing_generated_audio_never_published(self):
        for mutate in [lambda p: p['_sandbox'].update(full_decode=False), lambda p: p['streams'].pop(),
                       lambda p: p['streams'][1].update(duration='4.8')]:
            proof = self.proof(); mutate(proof)
            with self.assertRaises(MediaError): self.validate(proof)


if __name__ == '__main__': unittest.main()
