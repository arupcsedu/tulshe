"""Integer-credit double-entry journals. Caller holds the workspace transaction lock."""
from decimal import Decimal, ROUND_CEILING
from .db import uid, jsonb, now
from .errors import fail
from .config import PRICE_VERSION

def premium_floor(delivered_cost, fixed_fee="0", value_per_credit="0.01", channel_fee="0.30", margin="0.25"):
    cost, fixed, value, fee, target = map(lambda n: Decimal(str(n)), (delivered_cost, fixed_fee, value_per_credit, channel_fee, margin))
    if cost < 0 or fixed < 0 or value <= 0 or not 0 <= fee < 1 or not 0 <= target < 1:
        raise ValueError("Invalid pricing inputs")
    return int(((cost + fixed) / (value * (1-fee) * (1-target))).to_integral_value(rounding=ROUND_CEILING))

def journal(conn, workspace, operation, kind, entries, job_id=None, metadata=None):
    from .operations import assert_writer
    assert_writer(conn)
    if sum(e[2] for e in entries) != 0 or len(entries) < 2:
        raise ValueError("Journal must balance")
    existing = conn.execute("SELECT id FROM journals WHERE operation_id=%s", (operation,)).fetchone()
    if existing:
        return existing["id"]
    ident = uid("journal")
    conn.execute("INSERT INTO journals(id,workspace_id,operation_id,kind,job_id,metadata) VALUES(%s,%s,%s,%s,%s,%s)",
                 (ident, workspace, operation, kind, job_id, jsonb(metadata or {})))
    for lot, account, units in entries:
        if units:
            conn.execute("INSERT INTO postings(journal_id,lot_id,account,credits) VALUES(%s,%s,%s,%s)", (ident, lot, account, units))
    return ident

def grant(conn, workspace, source, credits, origin, expires_at=None):
    existing = conn.execute("SELECT id FROM credit_lots WHERE origin=%s", (origin,)).fetchone()
    if existing:
        return existing["id"]
    ident = uid("lot")
    conn.execute("INSERT INTO credit_lots(id,workspace_id,source,available,origin,expires_at) VALUES(%s,%s,%s,%s,%s,%s)", (ident, workspace, source, credits, origin, expires_at))
    journal(conn, workspace, f"grant:{origin}", "grant", [(ident,"available",credits),(ident,"issuance",-credits)])
    return ident

def reserve(conn, workspace, job_id, maximum, paid_only=False):
    lots = conn.execute("SELECT * FROM credit_lots WHERE workspace_id=%s AND available>0 AND frozen=false AND (expires_at IS NULL OR expires_at>now()) AND (%s=false OR source='paid') ORDER BY CASE source WHEN 'allowance' THEN 0 ELSE 1 END,expires_at NULLS LAST,id FOR UPDATE", (workspace,paid_only)).fetchall()
    if sum(l["available"] for l in lots) < maximum:
        fail(402,"insufficient_credits","Your eligible balance cannot fund this quote.",required_credits=maximum)
    remaining = maximum
    entries=[]
    for lot in lots:
        amount=min(remaining,lot["available"])
        if not amount:
            break
        conn.execute("UPDATE credit_lots SET available=available-%s,held=held+%s WHERE id=%s",(amount,amount,lot["id"]))
        conn.execute("INSERT INTO reservations(job_id,lot_id,credits) VALUES(%s,%s,%s)",(job_id,lot["id"],amount))
        entries.extend([(lot["id"],"available",-amount),(lot["id"],"held",amount)])
        remaining-=amount
    journal(conn,workspace,f"reserve:{job_id}","reserve",entries,job_id)

def settle(conn, job, charged):
    if job["charge_state"] != "reserved":
        return
    if not 0<=charged<=job["max_credits"]:
        raise ValueError("Settlement exceeds immutable customer cap")
    rows=conn.execute("SELECT r.*,l.expires_at FROM reservations r JOIN credit_lots l ON l.id=r.lot_id WHERE r.job_id=%s ORDER BY CASE l.source WHEN 'allowance' THEN 0 ELSE 1 END,l.expires_at NULLS LAST,l.id FOR UPDATE OF l",(job["id"],)).fetchall()
    remaining=charged
    entries=[]
    for row in rows:
        spent=min(remaining,row["credits"])
        released=row["credits"]-spent
        # A released allowance never acquires a new lifetime. Expired lots are unavailable.
        conn.execute("UPDATE credit_lots SET held=held-%s,available=available+%s WHERE id=%s",(row["credits"],released,row["lot_id"]))
        entries.append((row["lot_id"],"held",-row["credits"]))
        if spent: entries.append((row["lot_id"],"spent",spent))
        if released: entries.append((row["lot_id"],"available",released))
        remaining-=spent
    journal(conn,job["workspace_id"],f"settle:{job['id']}","settle" if charged else "release",entries,job["id"])
    conn.execute("UPDATE jobs SET charge_state=%s,charged_credits=%s,released_credits=max_credits-%s WHERE id=%s",("settled" if charged else "released",charged,charged,job["id"]))

def credits(conn, workspace, plan):
    lots=conn.execute("SELECT * FROM credit_lots WHERE workspace_id=%s ORDER BY created_at,id",(workspace,)).fetchall()
    valid=[l for l in lots if not l.get("frozen",False) and (l["expires_at"] is None or l["expires_at"]>now())]
    transactions=conn.execute("SELECT j.*,COALESCE(jsonb_agg(jsonb_build_object('account',p.account,'credits',p.credits,'lot_id',p.lot_id)) FILTER (WHERE p.id IS NOT NULL),'[]') AS postings FROM journals j LEFT JOIN postings p ON p.journal_id=j.id WHERE j.workspace_id=%s GROUP BY j.id ORDER BY j.created_at DESC,j.id LIMIT 100",(workspace,)).fetchall()
    for lot in lots:
        lot["available_credits"]=lot["available"]
        lot["held_credits"]=lot["held"]
    for entry in transactions:
        entry["credits"]=sum(p["credits"] for p in entry["postings"] if p["account"]=="available")
        entry["reference"]=entry["operation_id"]
    return {"workspace_id":workspace,"plan":plan,"price_version":PRICE_VERSION,"available_credits":sum(l["available"] for l in valid),"held_credits":sum(l["held"] for l in lots),"allowance_credits":sum(l["available"] for l in valid if l["source"]=="allowance"),"paid_credits":sum(l["available"] for l in valid if l["source"]=="paid"),"lots":lots,"transactions":transactions}
