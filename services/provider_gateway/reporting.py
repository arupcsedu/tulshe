"""Read-only supplier evidence projection for a private ledger reconciliation join."""
import json,sqlite3
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import quote
from .gateway import ProviderError

def operation_report(database_path,*,cursor=None,limit=500):
 if type(limit) is not int or not 1<=limit<=1000 or cursor is not None and not isinstance(cursor,str):raise ProviderError('REPORT_LIMIT','A bounded report page is required')
 path=Path(database_path).resolve()
 if not path.is_file():raise ProviderError('REPORT_UNAVAILABLE','The configured supplier evidence store is unavailable')
 db=sqlite3.connect('file:'+quote(str(path))+'?mode=ro',uri=True,timeout=5);db.row_factory=sqlite3.Row
 try:
  db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
  rows=db.execute('SELECT * FROM live_attempts WHERE request_id>? ORDER BY request_id LIMIT ?',(cursor or '',limit+1)).fetchall();operations=[]
  for row in rows[:limit]:
   scope=json.loads(row['scope_json']);usage=json.loads(row['provider_usage_json']) if row['provider_usage_json'] else None
   operations.append({'workspace_id':row['workspace_id'],'job_id':scope['job_id'],'request_id':row['request_id'],'attempt_id':scope['attempt_id'],'reservation_id':scope['reservation_id'],'provider_id':scope['provider_id'],'model_id':scope['model_id'],'status':row['state'],'remote_id':row['remote_id'],'accepted_units':scope['max_units'],'accepted_unit':scope['unit'],'actual_units':usage['units'] if usage else None,'actual_unit':usage['unit'] if usage else None,'usage_authoritative':usage.get('authoritative') is True if usage else False,'delivered_duration_ms':row['delivered_duration_ms'],'fiat_amount_minor':row['amount_minor'],'currency':scope['currency'],'max_spend_minor':scope['max_spend_minor'],'invoice_state':row['invoice_state'],'invoice_allocation_reconciling':row['amount_minor'] is None,'acceptance_reconciling':row['state'] in {'submitting','external_unknown'},'execution_environment':scope.get('execution_environment','provider-boundary-test'),'updated_at':datetime.fromtimestamp(row['updated_at'],timezone.utc).isoformat().replace('+00:00','Z')})
  return {'schema_version':'1.0.0','operations':operations,'next_cursor':rows[limit-1]['request_id'] if len(rows)>limit else None}
 except (sqlite3.Error,ValueError,KeyError,TypeError):raise ProviderError('REPORT_INTEGRITY','Supplier operational evidence could not be projected safely')
 finally:db.close()
