"""Supplier projection stays separate from PG wallet truth and contains no payload."""
import tempfile,unittest
from pathlib import Path
from .reporting import operation_report
from .gateway import ProviderError
from . import test_live as fixtures
class ReportingTests(unittest.TestCase):
 setUp=fixtures.LiveTests.setUp
 tearDown=fixtures.LiveTests.tearDown
 gateway=fixtures.LiveTests.gateway
 proof=fixtures.LiveTests.proof
 invoice=fixtures.LiveTests.invoice
 def test_projection_joins_scoped_job_reservation_and_keeps_fiat_unknown(self):
  gateway=self.gateway();gateway.submit(fixtures.envelope());result=gateway.operation_report();row=result['operations'][0]
  self.assertEqual(row['job_id'],'job_test');self.assertEqual(row['reservation_id'],'reservation_test');self.assertEqual(row['workspace_id'],'workspace_alpha');self.assertIsNone(row['actual_units']);self.assertIsNone(row['fiat_amount_minor']);self.assertTrue(row['invoice_allocation_reconciling'])
  import json,jsonschema
  schema=json.loads((Path(__file__).resolve().parents[2]/'contracts/internal/provider-operation-report.schema.json').read_text());jsonschema.validate(result,schema)
  self.assertFalse({'prompt','input','consent','outputs','token','account_id'}&set(row));self.assertNotIn('Original',str(result));self.assertEqual(gateway.audit()['attempts'],1)
 def test_authenticated_allocated_fiat_is_reported_without_rewriting_wallet(self):
  gateway=self.gateway();gateway.submit(fixtures.envelope());self.proof(gateway,self.invoice());row=gateway.operation_report()['operations'][0];self.assertEqual(row['fiat_amount_minor'],40);self.assertFalse(row['invoice_allocation_reconciling']);self.assertEqual(row['invoice_state'],'verified');self.assertEqual(row['currency'],'USD');self.assertNotIn('charged_credits',row)
 def test_pagination_is_bounded_and_missing_store_never_created(self):
  gateway=self.gateway()
  for ident in ['request_a','request_b','request_c']:gateway.submit(fixtures.envelope(ident=ident))
  first=gateway.operation_report(limit=2);self.assertEqual([r['request_id'] for r in first['operations']],['request_a','request_b']);self.assertEqual(first['next_cursor'],'request_b');second=gateway.operation_report(cursor=first['next_cursor'],limit=2);self.assertEqual([r['request_id'] for r in second['operations']],['request_c']);self.assertIsNone(second['next_cursor'])
  missing=Path(self.temp.name)/'missing.sqlite'
  with self.assertRaises(ProviderError):operation_report(missing)
  self.assertFalse(missing.exists())
if __name__=='__main__':unittest.main()
