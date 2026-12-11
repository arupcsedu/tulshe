"""Synthetic custody/retention/accounting checks; no live resource execution."""
import ast
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import types
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value
V = module('combined_source', 'verify_combined.py')
V.HERE = HERE
OLD = module('frozen_synthetic_fixtures', 'test_verify_main.py')


class Combined(unittest.TestCase):
    ledger_fixture = OLD.Contract.ledger_fixture
    test_new_funding_lot_is_refused = OLD.Contract.test_new_funding_lot_is_refused
    test_duplicate_posting_is_refused = OLD.Contract.test_duplicate_posting_is_refused
    test_foreign_wallet_drift_is_refused = OLD.Contract.test_foreign_wallet_drift_is_refused
    test_over500_is_refused_even_with_balanced_bookkeeping = OLD.Contract.test_over500_is_refused_even_with_balanced_bookkeeping
    test_measured_token_total_is_optional = OLD.Contract.test_measured_token_total_is_optional
    test_invalid_token_accounting_is_refused = OLD.Contract.test_invalid_token_accounting_is_refused

    def test_three_prices_spend470_and_leave185_with_six_journals(self):
        conn, h, jobs, before, _, _ = self.ledger_fixture((225, 225, 20))
        proof = V.ledger(conn, h, jobs, before)
        self.assertEqual((proof['charged_credits'], proof['available_after'], proof['new_journals'], proof['new_postings']),
                         (470, 185, 6, 12))

    def fixture(self):
        definitions = {key: {'id': key, 'user': 'alice', 'group': key.split('-')[1]} for key in V.CASES}
        rows, items, intents = {}, {}, {}
        for key in V.CASES:
            definition = definitions[key]
            journal = {}
            for phase, ident in [('quote', 'q-' + key), ('job', 'j-' + key)]:
                journal[phase, 'before_send'] = {'request_sha256': 'a' * 64, 'observed_at': 1}
                journal[phase, 'classified_response'] = {'request_sha256': 'a' * 64, 'observed_at': 2,
                    'classification': 'accepted', 'identity_sha256': OLD.digest(ident)}
            rows[key] = {'id': key, 'definition': definition, 'phase': 'finished', 'errors': [],
                'quote_status': 201, 'quote': {'id': 'q-' + key}, 'admission_status': 202,
                'admission': {'id': 'j-' + key}, '_journal': journal}
            items[key] = {'case_id': key, 'job_id': 'j-' + key, 'quote_posts': 1, 'job_posts': 1,
                'admission': 'accepted', 'outcome': 'completed', 'mechanical_valid': True}
            intents[key] = {'case_id': key, 'source_head': '0' * 40, 'plan_sha256': 'plan',
                'workspace_id': 'workspace_alpha', 'quote_posts_maximum': 1, 'job_posts_maximum': 1,
                'automatic_replay_allowed': False}
        next_rows = {key: copy.deepcopy(rows[key]) for key in ('wave2-video', 'wave2-text')}
        next_items = {key: copy.deepcopy(items[key]) for key in next_rows}
        errors = [{'stage': 'request_guard', 'code': 'GPU4_NOT_RECENTLY_ACTIVE'},
                  {'stage': 'execution', 'code': 'ADMISSION_UNKNOWN'}]
        refused = rows['wave1-text']
        refused.update(phase='offered', errors=errors, timing={'job': {'before_send_journal': {}}})
        refused.pop('admission'); refused.pop('admission_status')
        refused['_journal'].pop(('job', 'classified_response'))
        items['wave1-text'].update(job_id=None, submitted_at=None, admission='unknown', outcome='unknown')
        for key in ('wave2-video', 'wave2-text'):
            rows[key].update(phase='not_prepared', _journal={})
            items[key].update(job_id=None, offered_at=None, submitted_at=None, quote_posts=0, job_posts=0,
                              admission='not_offered', outcome='not_started')
        raw = {'plan': {'max_total_credits': 500}, 'plan_sha256': 'plan',
            'main_scope': {'explicit_opt_in': True, 'maximum_jobs': 4, 'maximum_credits': 500},
            'credit_maximum_committed': 245, 'errors': [{'id': 'wave1-text', **error} for error in errors]}
        next_raw = {'plan': {'max_total_credits': 245}, 'plan_sha256': 'plan', 'errors': [],
            'main_scope': {'explicit_opt_in': True, 'maximum_jobs': 2, 'maximum_credits': 245},
            'credit_maximum_committed': 245}
        evidence = {'journal_records': 7,
            'raw_sha256': 'a5a811affdfe9bc886197a608e2695d45d65d537c0042edf1db22fd934d7cbaf',
            'report_sha256': '018fc9b6dc4cb00f1c894f4321615c3b3b5b28f2beb2eaa667add373de2de740',
            'journal_sha256': 'f02f6e8f3a0ba1a9070affb0bcce88133f1a61c7402c666b6f92bc2332672f14'}
        first = (HERE / 'synthetic-original-uncreated', raw, {}, rows, items, evidence)
        second = (HERE / 'synthetic-next-uncreated', next_raw, {}, next_rows, next_items, {'journal_records': 8})
        args = types.SimpleNamespace(baseline_sha256='a' * 64,
            original_plan_sha256='b' * 64, original_harness_sha256='c' * 64,
            original_output='unused', original_plan='unused', original_harness='unused', expected_head='0' * 40,
            browser_output='unused', plan='unused', plan_sha256='d' * 64,
            harness='unused', harness_sha256='e' * 64,
            original_guard_code='GPU4_NOT_RECENTLY_ACTIVE', original_raw_sha256=evidence['raw_sha256'],
            original_report_sha256=evidence['report_sha256'],original_journal_sha256=evidence['journal_sha256'])
        h = types.SimpleNamespace(document=lambda path: (intents[Path(path).name.removesuffix('.intent.json')], 'unused'),
                                  digest=OLD.digest)
        return h, args, first, second

    def run_fixture(self, fixture):
        h, args, first, second = fixture
        with patch.object(V, 'original_run', side_effect=[first, second]):
            return V.browser(h, args)

    def test_partial_original_and_only_two_new_cases_join(self):
        result = self.run_fixture(self.fixture())
        self.assertEqual(set(result[3]), set(V.COMPLETED))
        self.assertEqual(result[4]['accepted_job_posts'], 3)
        self.assertEqual(result[4]['accepted_quote_posts'], 4)
        self.assertEqual(result[4]['original_browser_outcome'], 'partial_harness_refusal_preserved')

    def test_original_unknown_is_not_promoted_or_replayed(self):
        fixture = self.fixture()
        fixture[2][3]['wave1-text']['timing']['job']['request_started_at'] = 2
        with self.assertRaisesRegex(V.Refused, 'ORIGINAL_TEXT_FENCED_BEFORE_JOB_FETCH'):
            self.run_fixture(fixture)

    def test_unused_quote_only_exact_expired_erasure_is_accepted(self):
        original = {'input': {'prompt': 'retained original'}, 'consent': None, 'max_credits': 20, 'input_digest': 'a' * 64}
        erased = {'input': {'prompt': '', 'asset_ids': []}, 'content_removed': True,
                  'max_credits': 20, 'input_digest': 'a' * 64}
        self.assertTrue(V.unused_payload_matches({'payload': original, 'expires_at': 20}, original, 10))
        self.assertTrue(V.unused_payload_matches({'payload': erased, 'expires_at': 5}, original, 10))
        self.assertFalse(V.unused_payload_matches({'payload': erased, 'expires_at': 20}, original, 10))
        for changed in ({'max_credits': 21}, {'input_digest': 'b' * 64}, {'additional': True}):
            self.assertFalse(V.unused_payload_matches({'payload': {**erased, **changed}, 'expires_at': 5}, original, 10))

    def test_extra_original_job_ack_is_refused(self):
        fixture = self.fixture()
        fixture[2][3]['wave1-text']['_journal']['job', 'classified_response'] = {'classification': 'unknown'}
        with self.assertRaisesRegex(V.Refused, 'ORIGINAL_TEXT_FENCED_BEFORE_JOB_FETCH'):
            self.run_fixture(fixture)

    def test_unknown_continuation_ack_is_refused(self):
        fixture = self.fixture()
        fixture[3][3]['wave2-text']['_journal']['job', 'classified_response']['classification'] = 'unknown'
        with self.assertRaisesRegex(V.Refused, 'ORIGINAL_POST_ACK_IDENTITY'):
            self.run_fixture(fixture)

    def test_refusal_diagnosis_and_unoffered_definitions_are_preserved(self):
        fixture = self.fixture()
        fixture[2][3]['wave1-text']['errors'][0]['code'] = 'OTHER_FAILURE'
        with self.assertRaisesRegex(V.Refused, 'EXACT_ORIGINAL_HARNESS_REFUSAL_PRESERVED'):
            self.run_fixture(fixture)

    def test_mount_order_only_recovers_exact_original_full_configuration(self):
        h = types.SimpleNamespace(digest=OLD.digest)
        before = {'Config': {'Env': ['ONE=1','TWO=2']}, 'HostConfig': {'CapDrop': ['ALL']},
                  'Mounts': [{'Source': '/a','Destination':'/one','RW':False},
                             {'Source': '/b','Destination':'/two','RW':True}]}
        target = OLD.digest(before)
        current = {**before,'Mounts': list(reversed(before['Mounts']))}
        proof = V.configuration_equivalence(h,current,target)
        self.assertNotEqual(proof['actual_current_raw_configuration_sha256'],target)
        self.assertEqual(proof['baseline_equivalent_configuration_sha256'],target)
        self.assertEqual(proof['matching_mount_order_indices'],[1,0])
        for changed in ({**current,'Config':{'Env':['TWO=2','ONE=1']}},
                        {**current,'HostConfig':{'CapDrop':['ALL','SYS_ADMIN']}},
                        {**current,'Mounts':[{**current['Mounts'][0],'RW':False},current['Mounts'][1]]}):
            with self.assertRaisesRegex(V.Refused,'EXACTLY_ONE_ORIGINAL_FULL_CONFIG_HASH'):
                V.configuration_equivalence(h,changed,target)
        duplicate = {**before,'Mounts':[before['Mounts'][0],before['Mounts'][0]]}
        with self.assertRaisesRegex(V.Refused,'EXACTLY_ONE_ORIGINAL_FULL_CONFIG_HASH'):
            V.configuration_equivalence(h,duplicate,OLD.digest(duplicate))

    def test_source_sql_is_select_or_readonly_set(self):
        tree = ast.parse((HERE / 'verify_combined.py').read_bytes())
        statements = [n.args[0].value for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'execute'
            and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)]
        self.assertGreater(len(statements), 5)
        self.assertTrue(all(x.startswith('SELECT ') or x == 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'
                            for x in statements))


if __name__ == '__main__':
    unittest.main()
