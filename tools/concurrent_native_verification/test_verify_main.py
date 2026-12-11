"""Focused synthetic tests; never connects to DB/HTTP/Docker or invokes codecs."""
import ast
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import types
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('concurrent_readonly_contract_under_test', HERE / 'verify_main.py')
V = importlib.util.module_from_spec(spec)
spec.loader.exec_module(V)
V.HERE = HERE


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


class Rows:
    def __init__(self, values):
        self.values = values

    def __iter__(self):
        return iter(self.values)


class Contract(unittest.TestCase):
    def ledger_fixture(self, charges=(225, 20, 225, 20)):
        jobs = [{'id': 'job' + str(i), 'max_credits': n, 'charged_credits': n} for i, n in enumerate(charges)]
        reserves = {}
        journals = {}
        postings = {}
        for job in jobs:
            ident, credits = job['id'], job['max_credits']
            reserves[ident] = [{'job_id': ident, 'lot_id': 'alpha', 'credits': credits}]
            journals[ident] = [{'id': kind + ident, 'workspace_id': 'workspace_alpha', 'operation_id': kind + ':' + ident,
                                'kind': kind} for kind in ('reserve', 'settle')]
            postings['reserve' + ident] = [{'lot_id': 'alpha', 'account': name, 'credits': amount}
                                           for name, amount in [('available', -credits), ('held', credits)]]
            postings['settle' + ident] = [{'lot_id': 'alpha', 'account': name, 'credits': amount}
                                          for name, amount in [('held', -credits), ('spent', credits)]]
        def execute(query, values):
            table = 'reserves' if 'FROM reservations' in query else 'journals' if 'FROM journals' in query else 'postings' if 'FROM postings' in query else None
            if table is None:
                raise AssertionError('No extra SQL query permitted in fake fixture')
            return Rows({'reserves': reserves, 'journals': journals, 'postings': postings}[table][values[0]])
        conn = types.SimpleNamespace(execute=execute)
        current = [{'id': 'alpha', 'workspace_id': 'workspace_alpha', 'available': 655 - sum(charges), 'held': 0},
                   {'id': 'foreign', 'workspace_id': 'workspace_foreign', 'available': 17, 'held': 0}]
        before = {'lot_balances': [{'id': 'alpha', 'workspace_id': 'workspace_alpha', 'available': 655, 'held': 0},
                                  {'id': 'foreign', 'workspace_id': 'workspace_foreign', 'available': 17, 'held': 0}],
                  'wallet': {'available': 655, 'held': 0}}
        h = types.SimpleNamespace(lot_balances=lambda _: current, wallet=lambda _: {'available': current[0]['available'], 'held': current[0]['held']})
        return conn, h, jobs, before, postings, current

    def test_four_real_prices_arithmetic_spends490_leaves165(self):
        conn, h, jobs, before, _, _ = self.ledger_fixture()
        proof = V.ledger(conn, h, jobs, before)
        self.assertEqual((proof['charged_credits'], proof['available_after'], proof['new_postings']), (490, 165, 16))
        self.assertEqual(proof['funding_lots_created'], 0)

    def test_new_funding_lot_is_refused(self):
        conn, h, jobs, before, _, current = self.ledger_fixture()
        current.append({'id': 'grant', 'workspace_id': 'workspace_alpha', 'available': 100, 'held': 0})
        with self.assertRaisesRegex(V.Refused, 'NO_NEW_FUNDING_LOTS_OR_GRANTS'):
            V.ledger(conn, h, jobs, before)

    def test_duplicate_posting_is_refused(self):
        conn, h, jobs, before, postings, _ = self.ledger_fixture()
        postings['reservejob0'].append(dict(postings['reservejob0'][0]))
        with self.assertRaisesRegex(V.Refused, 'EXACT_BALANCED_POSTINGS'):
            V.ledger(conn, h, jobs, before)

    def test_foreign_wallet_drift_is_refused(self):
        conn, h, jobs, before, _, current = self.ledger_fixture()
        current[1]['available'] += 1
        with self.assertRaisesRegex(V.Refused, 'ONLY_ORIGINAL_JOB_WALLET_DELTAS'):
            V.ledger(conn, h, jobs, before)

    def test_over500_is_refused_even_with_balanced_bookkeeping(self):
        conn, h, jobs, before, _, _ = self.ledger_fixture((225, 25, 225, 26))
        with self.assertRaisesRegex(V.Refused, 'FINITE_ACTUAL_CHARGES_NO_TOPUP'):
            V.ledger(conn, h, jobs, before)

    def test_measured_token_total_is_optional(self):
        value = {'authoritative': True, 'input_tokens': 4001, 'output_tokens': 512, 'cached_tokens': 0}
        self.assertEqual(V.check_usage(value, 512)['derived_total_tokens'], 4513)
        self.assertEqual(V.check_usage({**value, 'total_tokens': 4513}, 512)['derived_total_tokens'], 4513)

    def test_invalid_token_accounting_is_refused(self):
        good = {'authoritative': True, 'input_tokens': 4001, 'output_tokens': 512}
        for changed in ({'authoritative': False}, {'input_tokens': True}, {'output_tokens': 513}, {'total_tokens': 999}, {'cached_tokens': 4002}):
            with self.subTest(changed=changed), self.assertRaises(V.Refused):
                V.check_usage({**good, **changed}, 512)

    def browser_fixture(self, mutate=None):
        definitions = [{'id': name, 'user': 'alice', 'group': name.split('-')[1]} for name in V.CASES]
        plan = {'max_total_credits': 500, 'waves': [definitions[:2], definitions[2:]]}
        rows = []
        summaries = []
        intents = {}
        journal = []
        head = '0' * 40
        for definition in definitions:
            name = definition['id']
            quote_id, job_id = 'quote-' + name, 'job-' + name
            rows.append({'id': name, 'definition': definition, 'phase': 'finished', 'errors': [],
                         'quote_status': 201, 'quote': {'id': quote_id}, 'admission_status': 202, 'admission': {'id': job_id}})
            summaries.append({'case_id': name, 'job_id': job_id, 'quote_posts': 1, 'job_posts': 1,
                              'admission': 'accepted', 'outcome': 'completed', 'mechanical_valid': True})
            intents[name] = {'case_id': name, 'source_head': head, 'plan_sha256': digest(plan), 'workspace_id': 'workspace_alpha',
                             'quote_posts_maximum': 1, 'job_posts_maximum': 1, 'automatic_replay_allowed': False}
            for phase, identity in [('quote', quote_id), ('job', job_id)]:
                for event in ('before_send', 'classified_response'):
                    row = {'sequence': len(journal) + 1, 'observed_at': len(journal) + 1, 'case_id': name,
                           'phase': phase, 'event': event, 'request_sha256': 'a' * 64}
                    if event == 'classified_response':
                        row.update(classification='accepted', identity_sha256=digest(identity))
                    journal.append(row)
        raw = {'plan': plan, 'plan_sha256': digest(plan), 'source_context': {'local_head': head, 'expected_head': head,
               'tracked_source_clean': True, 'harness_sha256': hashlib.sha256(b'fake-driver').hexdigest()},
               'cases': rows, 'errors': [], 'blocked_mutations': [], 'unexpected_origins': []}
        report = {'source_head': head, 'cases': summaries}
        if mutate:
            mutate(raw, report, journal)
        journal_raw = b''.join((json.dumps(row, sort_keys=True) + '\n').encode() for row in journal)
        raw['dispatch_journal'] = {'records': len(journal), 'sha256': hashlib.sha256(journal_raw).hexdigest()}
        def document(path, expected=None):
            path = Path(path)
            value = raw if path.name == 'raw.json' else report if path.name == 'input.json' else plan if path.name == 'plan.json' else intents[path.name.removesuffix('.intent.json')]
            return copy.deepcopy(value), 'b' * 64
        def file_bytes(path):
            return journal_raw if Path(path).name == 'dispatch-journal.ndjson' else b'fake-driver'
        h = types.SimpleNamespace(document=document, digest=digest, file_bytes=file_bytes, strict=json.loads)
        args = types.SimpleNamespace(browser_output=V.HERE / 'synthetic-not-created', plan=V.HERE / 'plan.json',
            plan_sha256='b' * 64, expected_head=head, harness_sha256=hashlib.sha256(b'fake-driver').hexdigest(), harness=V.HERE / 'fake.mjs')
        return h, args

    def test_sixteen_acknowledged_records_prove_eight_original_posts(self):
        h, args = self.browser_fixture()
        self.assertEqual(V.browser(h, args)[4]['acknowledged_original_posts'], 8)

    def test_unknown_acceptance_is_never_promoted(self):
        def mutate(raw, report, journal):
            journal[3]['classification'] = 'unknown'
        h, args = self.browser_fixture(mutate)
        with self.assertRaisesRegex(V.Refused, 'ORIGINAL_POST_ACK_IDENTITY'):
            V.browser(h, args)

    def test_duplicate_dispatch_record_is_refused(self):
        def mutate(raw, report, journal):
            journal[3]['event'] = 'before_send'
        h, args = self.browser_fixture(mutate)
        with self.assertRaisesRegex(V.Refused, 'NO_POST_REPLAY'):
            V.browser(h, args)

    def test_schema_uses_no_database_write_statements(self):
        tree = ast.parse((HERE / 'verify_main.py').read_bytes())
        statements = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'execute' and node.args:
                value = node.args[0]
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    statements.append(value.value)
        self.assertGreater(len(statements), 5)
        self.assertTrue(all(value.startswith('SELECT ') or value == 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY' for value in statements))


if __name__ == '__main__':
    unittest.main()
