"""Separate callback/gettid and Activity/pthread namespaces, synthetic CPU only."""
import importlib.util
from pathlib import Path
from unittest.mock import patch
import unittest
HERE=Path(__file__).resolve().parent

def load(path,name):
    s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
old=load(HERE/'test_calibration_verification_v4.py','original_v4_controls_under_v4b')
c=load(HERE/'calibration_verification_v4b.py','captured_runtime_v4b_controls')

class CapturedRuntimeNamespaceControls(old.CapturedRuntimeControls):
    def setUp(self):
        p=patch.object(old,'c',c);p.start();self.addCleanup(p.stop)

    def test_distinct_positive_callback_and_activity_namespaces_are_admitted(self):
        r,e,o=old.fixture()
        for row in r['api_activities']:row['host_thread_id']=2061717504
        proof=old.verify(r,e,o)
        self.assertTrue(proof['passed'])
        self.assertEqual({row['host_thread_id']for row in r['callbacks']},{11})
        self.assertFalse(proof['cryptographic_origin_authenticated'])

    def test_activity_namespace_consistency_does_not_borrow_callback_equality(self):
        r,e,o=old.fixture()
        for row in r['api_activities']:row['host_thread_id']=2061717504
        next(row for row in r['api_activities']if row['cbid']==514)['host_thread_id']=11
        with self.assertRaisesRegex(ValueError,'HAVE_ONE_ACTIVITY_THREAD'):old.verify(r,e,o)

    def test_graph_callback_still_matches_capture_callback_os_thread(self):
        r,e,o=old.fixture()
        for row in r['callbacks']:
            if row['cbid']==514:row['host_thread_id']=99
        with self.assertRaisesRegex(ValueError,'HAVE_ONE_OS_THREAD'):old.verify(r,e,o)

    def test_zero_api_thread_cannot_be_a_namespace_identifier(self):
        r,e,o=old.fixture()
        for row in r['api_activities']:row['host_thread_id']=0
        with self.assertRaises(ValueError):old.verify(r,e,o)

if __name__=='__main__':unittest.main()
