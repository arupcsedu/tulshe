"""Durable intent/reconciliation fixture for approved asynchronous providers.

The SQLite store is scoped to the local provider simulator, never wallet truth.
Live provider dispatch is deliberately fail-closed until a qualified adapter exists.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

TERMINAL={"completed","failed","cancelled"}
MODELS={"external-video-fixture":{"units":5,"unit":"seconds","max_minor":65},"external-audio-fixture":{"units":120,"unit":"seconds","max_minor":11}}
class ProviderError(ValueError):
    def __init__(self,code:str,message:str):self.code=code;super().__init__(message)

def canonical(value):return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def epoch(value):
    try:return datetime.fromisoformat(value.replace("Z","+00:00")).timestamp()
    except (ValueError,AttributeError):raise ProviderError("INVALID_ENVELOPE","Invalid timestamp")

class ProviderGateway:
    def __init__(self,database_path:str|Path,*,clock:Callable[[],float]=time.time,callback_secret:bytes|None=None):
        self.database_path=str(database_path);self.clock=clock;self.callback_secret=callback_secret
        Path(self.database_path).parent.mkdir(parents=True,exist_ok=True)
        with self._db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS attempts(request_id TEXT PRIMARY KEY, body_hash TEXT NOT NULL,envelope TEXT NOT NULL,state TEXT NOT NULL,remote_id TEXT,cancel_requested INTEGER NOT NULL DEFAULT 0,usage_units INTEGER NOT NULL DEFAULT 0,amount_minor INTEGER NOT NULL DEFAULT 0,currency TEXT NOT NULL,updated_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS remote_operations(request_id TEXT PRIMARY KEY,remote_id TEXT UNIQUE NOT NULL,state TEXT NOT NULL,submit_count INTEGER NOT NULL DEFAULT 1,usage_units INTEGER NOT NULL DEFAULT 0,amount_minor INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS callbacks(event_id TEXT PRIMARY KEY,request_id TEXT NOT NULL,body_hash TEXT NOT NULL,received_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS circuits(provider_id TEXT PRIMARY KEY,open_until REAL NOT NULL,reason TEXT NOT NULL);
            """)
    @contextmanager
    def _db(self):
        db=sqlite3.connect(self.database_path,timeout=30,isolation_level=None);db.row_factory=sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL");db.execute("BEGIN IMMEDIATE")
        try:yield db;db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()

    def _validate(self,envelope):
        required=["schema_version","request_id","attempt_id","job_id","reservation_id","provider_id","model_id","region","rate_revision","max_spend_minor","currency","max_units","unit","consent","asset_refs","input","deadline"]
        if not isinstance(envelope,dict) or any(key not in envelope for key in required):raise ProviderError("INVALID_ENVELOPE","Missing scoped provider envelope fields")
        if envelope["schema_version"]!="1.0.0":raise ProviderError("SCHEMA_VERSION","Provider envelope version is unsupported")
        if envelope["provider_id"]!="fixture-provider":raise ProviderError("PROVIDER_DISABLED","No qualified live provider adapter is enabled")
        if envelope["model_id"] not in MODELS:raise ProviderError("UNSUPPORTED_MODEL","Provider model is outside the approved registry")
        config=MODELS[envelope["model_id"]]
        if envelope["region"]!="us":raise ProviderError("REGION_DENIED","Provider region is not approved")
        if envelope["rate_revision"]!="fixture-rate-v1":raise ProviderError("STALE_RATE","Provider rate revision must be requoted")
        if envelope["currency"]!="USD" or envelope["unit"]!=config["unit"]:raise ProviderError("INVALID_UNITS","Currency or delivered units mismatch")
        for key,maximum in [("max_spend_minor",config["max_minor"]),("max_units",config["units"])]:
            if isinstance(envelope[key],bool) or not isinstance(envelope[key],int) or not 0<envelope[key]<=maximum:raise ProviderError("SPEND_CAP","Invalid admitted provider budget")
        consent=envelope["consent"]
        if not isinstance(consent,dict) or consent.get("accepted") is not True or consent.get("provider")!="fixture-provider" or consent.get("region")!="us" or consent.get("policy_version")!="fixture-consent-v1":raise ProviderError("CONSENT_REQUIRED","Scoped current provider transfer consent is required")
        if epoch(envelope["deadline"])<=self.clock():raise ProviderError("DEADLINE_EXCEEDED","Provider deadline has expired")
        if not isinstance(envelope["input"],dict) or not isinstance(envelope["input"].get("prompt"),str) or len(envelope["input"]["prompt"])>32000:raise ProviderError("INVALID_INPUT","Bounded authorized input is required")
        if not isinstance(envelope["asset_refs"],list):raise ProviderError("ASSET_SCOPE","Scoped assets must be a list")
        for asset in envelope["asset_refs"]:
            if not isinstance(asset,dict) or not all(key in asset for key in ["asset_id","url","expires_at"]):raise ProviderError("ASSET_SCOPE","Invalid asset reference")
            url=urlsplit(asset["url"])
            if url.scheme!="https" or url.hostname!="assets.example.test" or url.username or url.password or url.port not in [None,443] or epoch(asset["expires_at"])<=self.clock():raise ProviderError("URL_POLICY","Only current approved scoped staging URLs are allowed")
        # Payment/session credentials and full account objects never cross this boundary.
        if set(envelope)-set(required):raise ProviderError("INVALID_ENVELOPE","Unexpected fields are not authorized for provider transfer")
        for key in ["request_id","attempt_id","job_id","reservation_id"]:
            if not isinstance(envelope[key],str) or not envelope[key] or len(envelope[key])>128:raise ProviderError("INVALID_ENVELOPE","Invalid operation identity")

    @staticmethod
    def _snapshot(row):
        if row is None:raise ProviderError("NOT_FOUND","Provider operation is unavailable")
        return {"request_id":row["request_id"],"state":row["state"],"remote_id":row["remote_id"],"reconciling":row["state"]=="external_unknown","cancel_requested":bool(row["cancel_requested"]),"usage_units":row["usage_units"],"amount_minor":row["amount_minor"],"currency":row["currency"],"environment_profile":"cpu-dev","synthetic":True}

    def submit(self,envelope:dict,*,simulate_lost_ack:bool=False):
        self._validate(envelope)
        request_id=envelope["request_id"];body_hash=hashlib.sha256(canonical(envelope).encode()).hexdigest()
        with self._db() as db:
            existing=db.execute("SELECT * FROM attempts WHERE request_id=?",(request_id,)).fetchone()
            if existing:
                if existing["body_hash"]!=body_hash:raise ProviderError("IDEMPOTENCY_CONFLICT","Provider request ID has different immutable input")
                return self._snapshot(existing) # Never repeat an ambiguous upstream submit.
            circuit=db.execute("SELECT * FROM circuits WHERE provider_id=?",(envelope["provider_id"],)).fetchone()
            if circuit and circuit["open_until"]>self.clock():raise ProviderError("CIRCUIT_OPEN","Provider is temporarily suspended")
            db.execute("INSERT INTO attempts(request_id,body_hash,envelope,state,currency,updated_at) VALUES(?,?,?,'submitting',?,?)",(request_id,body_hash,canonical(envelope),envelope["currency"],self.clock()))
        # Intent is durable before the simulated remote system accepts work.
        with self._db() as db:
            remote_id="remote_"+hashlib.sha256(request_id.encode()).hexdigest()[:24]
            db.execute("INSERT OR IGNORE INTO remote_operations(request_id,remote_id,state) VALUES(?,?,'processing')",(request_id,remote_id))
        with self._db() as db:
            if simulate_lost_ack:db.execute("UPDATE attempts SET state='external_unknown',updated_at=? WHERE request_id=?",(self.clock(),request_id))
            else:db.execute("UPDATE attempts SET state='processing',remote_id=?,updated_at=? WHERE request_id=?",(remote_id,self.clock(),request_id))
            return self._snapshot(db.execute("SELECT * FROM attempts WHERE request_id=?",(request_id,)).fetchone())

    def status(self,request_id:str):
        with self._db() as db:return self._snapshot(db.execute("SELECT * FROM attempts WHERE request_id=?",(request_id,)).fetchone())

    def poll(self,request_id:str):
        with self._db() as db:
            row=db.execute("SELECT * FROM attempts WHERE request_id=?",(request_id,)).fetchone()
            self._snapshot(row)
            if row["state"] in TERMINAL:return self._snapshot(row)
            remote=db.execute("SELECT * FROM remote_operations WHERE request_id=?",(request_id,)).fetchone()
            if remote is None:
                db.execute("UPDATE attempts SET state='external_unknown',updated_at=? WHERE request_id=?",(self.clock(),request_id))
            else:
                state=remote["state"]
                if row["cancel_requested"] and state not in TERMINAL:
                    state="cancelled";db.execute("UPDATE remote_operations SET state='cancelled' WHERE request_id=?",(request_id,))
                self._check_usage(json.loads(row["envelope"]),remote["usage_units"],remote["amount_minor"])
                db.execute("UPDATE attempts SET state=?,remote_id=?,usage_units=?,amount_minor=?,updated_at=? WHERE request_id=?",(state,remote["remote_id"],remote["usage_units"],remote["amount_minor"],self.clock(),request_id))
            return self._snapshot(db.execute("SELECT * FROM attempts WHERE request_id=?",(request_id,)).fetchone())

    def cancel(self,request_id:str):
        with self._db() as db:
            row=db.execute("SELECT * FROM attempts WHERE request_id=?",(request_id,)).fetchone();self._snapshot(row)
            if row["state"] in TERMINAL:return self._snapshot(row)
            db.execute("UPDATE attempts SET cancel_requested=1,updated_at=? WHERE request_id=?",(self.clock(),request_id))
            if row["state"]!="external_unknown":
                db.execute("UPDATE remote_operations SET state='cancelled' WHERE request_id=? AND state NOT IN ('completed','failed','cancelled')",(request_id,))
            return self._snapshot(db.execute("SELECT * FROM attempts WHERE request_id=?",(request_id,)).fetchone())

    def complete_fixture(self,request_id:str,*,usage_units:int|None=None,amount_minor:int|None=None,state:str="completed"):
        """Test-only remote control. Not exposed on the public service boundary."""
        if state not in TERMINAL:raise ProviderError("INVALID_STATE","Fixture completion must be terminal")
        with self._db() as db:
            row=db.execute("SELECT * FROM attempts WHERE request_id=?",(request_id,)).fetchone();self._snapshot(row)
            envelope=json.loads(row["envelope"])
            units=envelope["max_units"] if usage_units is None else usage_units
            amount=envelope["max_spend_minor"] if amount_minor is None else amount_minor
            if state!="completed":units=amount=0
            self._check_usage(envelope,units,amount)
            db.execute("UPDATE remote_operations SET state=?,usage_units=?,amount_minor=? WHERE request_id=? AND state NOT IN ('completed','failed','cancelled')",(state,units,amount,request_id))
        return self.poll(request_id)

    @staticmethod
    def _check_usage(envelope,units,amount):
        for value,cap in [(units,envelope["max_units"]),(amount,envelope["max_spend_minor"])]:
            if isinstance(value,bool) or not isinstance(value,int) or not 0<=value<=cap:raise ProviderError("USAGE_CAP","Provider usage exceeds the accepted amount or units")

    def callback(self,raw_body:bytes,signature:str,timestamp:int):
        if self.callback_secret is None:raise ProviderError("CALLBACK_DISABLED","No callback authentication key is configured")
        if abs(self.clock()-timestamp)>300:raise ProviderError("CALLBACK_EXPIRED","Callback signature is outside replay window")
        expected=hmac.new(self.callback_secret,str(timestamp).encode()+b"."+raw_body,hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected,signature):raise ProviderError("INVALID_SIGNATURE","Callback authentication failed")
        try:event=json.loads(raw_body)
        except (ValueError,UnicodeDecodeError):raise ProviderError("INVALID_CALLBACK","Callback must be valid JSON")
        if not isinstance(event,dict) or not all(key in event for key in ["event_id","request_id","remote_id","state","usage_units","amount_minor","currency"]):raise ProviderError("INVALID_CALLBACK","Callback lacks normalized fields")
        if event["state"] not in TERMINAL|{"processing"}:raise ProviderError("INVALID_STATE","Unrecognized provider state")
        body_hash=hashlib.sha256(raw_body).hexdigest()
        with self._db() as db:
            previous=db.execute("SELECT * FROM callbacks WHERE event_id=?",(event["event_id"],)).fetchone()
            if previous and previous["body_hash"]!=body_hash:raise ProviderError("CALLBACK_CONFLICT","Callback ID was reused with changed input")
            row=db.execute("SELECT * FROM attempts WHERE request_id=?",(event["request_id"],)).fetchone();self._snapshot(row)
            envelope=json.loads(row["envelope"]);self._check_usage(envelope,event["usage_units"],event["amount_minor"])
            remote=db.execute("SELECT * FROM remote_operations WHERE request_id=?",(event["request_id"],)).fetchone()
            if remote is None or event["remote_id"]!=remote["remote_id"] or event["currency"]!=row["currency"]:raise ProviderError("CALLBACK_SCOPE","Callback belongs to a different provider operation")
            db.execute("INSERT OR IGNORE INTO callbacks(event_id,request_id,body_hash,received_at) VALUES(?,?,?,?)",(event["event_id"],event["request_id"],body_hash,self.clock()))
            if row["state"] not in TERMINAL:
                db.execute("UPDATE attempts SET state=?,remote_id=?,usage_units=?,amount_minor=?,updated_at=? WHERE request_id=?",(event["state"],event["remote_id"],event["usage_units"],event["amount_minor"],self.clock(),event["request_id"]))
                db.execute("UPDATE remote_operations SET state=?,usage_units=?,amount_minor=? WHERE request_id=?",(event["state"],event["usage_units"],event["amount_minor"],event["request_id"]))
            return {**self._snapshot(db.execute("SELECT * FROM attempts WHERE request_id=?",(event["request_id"],)).fetchone()),"duplicate":previous is not None}

    def suspend(self,provider_id:str,seconds:int=60,reason:str="operator suspension"):
        if provider_id!="fixture-provider":raise ProviderError("PROVIDER_DISABLED","Unapproved provider")
        with self._db() as db:db.execute("INSERT INTO circuits VALUES(?,?,?) ON CONFLICT(provider_id) DO UPDATE SET open_until=excluded.open_until,reason=excluded.reason",(provider_id,self.clock()+seconds,reason))

    def audit(self):
        with self._db() as db:
            return {"attempts":db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0],"remote_submits":db.execute("SELECT COALESCE(SUM(submit_count),0) FROM remote_operations").fetchone()[0],"callbacks":db.execute("SELECT COUNT(*) FROM callbacks").fetchone()[0]}
