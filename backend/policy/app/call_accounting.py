"""Durable, privacy-limited call accounting shared as independent local copies."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime,timezone
import json
from pathlib import Path
import sqlite3
import time
import uuid
from .model_pricing import snapshot as price_snapshot,estimate

context=ContextVar("agent_call_accounting",default=None)

def now():return datetime.now(timezone.utc).isoformat()

def dump(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,default=str)

class UsageDB:
    def __init__(self,path):
        self.url=str(path) if str(path).startswith(('postgresql:','postgresql+psycopg:')) else None
        self.path=None if self.url else Path(str(path)[10:] if str(path).startswith('sqlite:///') else path).resolve()
    @contextmanager
    def connection(self):
        if self.url:
            from .database_backend import transaction
            with transaction(self.url) as c:yield c
            return
        c=sqlite3.connect(self.path,timeout=15);c.row_factory=sqlite3.Row
        try:yield c;c.commit()
        except BaseException:c.rollback();raise
        finally:c.close()
    def migrate(self):
        if self.path:self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as c:
            c.execute("CREATE TABLE IF NOT EXISTS agent_work_items (task_id TEXT PRIMARY KEY,owner TEXT NOT NULL,conversation_id TEXT NOT NULL,goal TEXT NOT NULL,status TEXT NOT NULL,data_json TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)")
            c.execute("CREATE INDEX IF NOT EXISTS agent_work_owner ON agent_work_items(owner,conversation_id,updated_at)")
            c.execute("CREATE TABLE IF NOT EXISTS agent_work_turns (trace_id TEXT PRIMARY KEY,task_id TEXT NOT NULL REFERENCES agent_work_items(task_id),owner TEXT NOT NULL,conversation_id TEXT NOT NULL,nonce TEXT NOT NULL,data_json TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,UNIQUE(owner,conversation_id,nonce))")
            c.execute("CREATE TABLE IF NOT EXISTS agent_usage_calls (call_id TEXT PRIMARY KEY,task_id TEXT NOT NULL REFERENCES agent_work_items(task_id),trace_id TEXT NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,data_json TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)")
            c.execute("CREATE INDEX IF NOT EXISTS agent_call_task ON agent_usage_calls(task_id,trace_id)")
    def create_task(self,owner,cid,goal,data=None):
        key=uuid.uuid4().hex;stamp=now()
        with self.connection() as c:c.execute("INSERT INTO agent_work_items VALUES (?,?,?,?,?,?,?,?)",(key,owner,cid,goal,"running",dump(data or {}),stamp,stamp))
        return key
    def task(self,owner,key):
        with self.connection() as c:row=c.execute("SELECT * FROM agent_work_items WHERE task_id=? AND owner=?",(key,owner)).fetchone()
        if not row:raise LookupError("task_not_accessible")
        return {**dict(row),"data":json.loads(row["data_json"])}
    def tasks(self,owner=None,cid=None):
        sql="SELECT * FROM agent_work_items WHERE 1=1";args=[]
        if owner is not None:sql+=" AND owner=?";args.append(owner)
        if cid is not None:sql+=" AND conversation_id=?";args.append(cid)
        with self.connection() as c:rows=c.execute(sql+" ORDER BY created_at DESC",args).fetchall()
        return [{**dict(r),"data":json.loads(r["data_json"])} for r in rows]
    def update_task(self,owner,key,status,**fields):
        row=self.task(owner,key);data={**row["data"],**fields}
        with self.connection() as c:c.execute("UPDATE agent_work_items SET status=?,data_json=?,updated_at=? WHERE task_id=? AND owner=?",(status,dump(data),now(),key,owner))
    def begin_turn(self,owner,cid,task_id,trace_id,nonce,route):
        self.task(owner,task_id);stamp=now()
        with self.connection() as c:c.execute("INSERT INTO agent_work_turns VALUES (?,?,?,?,?,?,?,?)",(trace_id,task_id,owner,cid,nonce,dump({"status":"started","route":route,"replays":0}),stamp,stamp))
    def finish_turn(self,trace_id,**fields):
        with self.connection() as c:
            row=c.execute("SELECT data_json FROM agent_work_turns WHERE trace_id=?",(trace_id,)).fetchone()
            if row:c.execute("UPDATE agent_work_turns SET data_json=?,updated_at=? WHERE trace_id=?",(dump({**json.loads(row[0]),**fields}),now(),trace_id))
    def replay(self,trace_id):
        with self.connection() as c:
            row=c.execute("SELECT data_json FROM agent_work_turns WHERE trace_id=?",(trace_id,)).fetchone()
            if row:
                data=json.loads(row[0]);data["replays"]=data.get("replays",0)+1
                c.execute("UPDATE agent_work_turns SET data_json=?,updated_at=? WHERE trace_id=?",(dump(data),now(),trace_id))
    def begin_call(self,task_id,trace_id,name,kind,**fields):
        key=uuid.uuid4().hex;stamp=now();data={"status":"started","usage_state":"unknown" if kind=="model" else "not_applicable",**fields}
        with self.connection() as c:c.execute("INSERT INTO agent_usage_calls VALUES (?,?,?,?,?,?,?,?)",(key,task_id,trace_id,name,kind,dump(data),stamp,stamp))
        return key
    def finish_call(self,key,**fields):
        with self.connection() as c:
            row=c.execute("SELECT data_json FROM agent_usage_calls WHERE call_id=?",(key,)).fetchone()
            if row:c.execute("UPDATE agent_usage_calls SET data_json=?,updated_at=? WHERE call_id=?",(dump({**json.loads(row[0]),**fields}),now(),key))
    def calls(self,task_id,trace_id=None):
        sql="SELECT * FROM agent_usage_calls WHERE task_id=?";args=[task_id]
        if trace_id:sql+=" AND trace_id=?";args.append(trace_id)
        with self.connection() as c:rows=c.execute(sql+" ORDER BY created_at,call_id",args).fetchall()
        return [{**{k:r[k] for k in ("call_id","trace_id","name","kind","created_at","updated_at")},**json.loads(r["data_json"])} for r in rows]
    def turns(self,key):
        with self.connection() as c:rows=c.execute("SELECT * FROM agent_work_turns WHERE task_id=? ORDER BY created_at",(key,)).fetchall()
        return [{"trace_id":r["trace_id"],**json.loads(r["data_json"])} for r in rows]
    def recover_open(self):
        """Called only by the single business worker at startup, never staff/read APIs."""
        with self.connection() as c:
            for row in c.execute("SELECT call_id,data_json FROM agent_usage_calls").fetchall():
                data=json.loads(row["data_json"])
                if data.get("status")=="started":
                    data.update(status="interrupted",error_code="process_interrupted",usage_state="unknown" if data.get("usage_state")!="not_applicable" else "not_applicable")
                    c.execute("UPDATE agent_usage_calls SET data_json=?,updated_at=? WHERE call_id=?",(dump(data),now(),row["call_id"]))
            for row in c.execute("SELECT trace_id,task_id,data_json FROM agent_work_turns").fetchall():
                data=json.loads(row["data_json"])
                if data.get("status")=="started":
                    data.update(status="interrupted",outcome="waiting_retry")
                    c.execute("UPDATE agent_work_turns SET data_json=?,updated_at=? WHERE trace_id=?",(dump(data),now(),row["trace_id"]))
                    c.execute("UPDATE agent_work_items SET status='waiting_retry',updated_at=? WHERE task_id=?",(now(),row["task_id"]))

def usage_of(value):
    raw=getattr(value,"usage_metadata",None) or getattr(value,"usage",None)
    if raw is None and isinstance(value,dict):raw=value.get("usage_metadata") or value.get("usage")
    if raw is None:
        body=getattr(value,"body",None)
        if isinstance(body,dict):raw=body.get("usage")
    if raw is None:return {"input_tokens":None,"output_tokens":None,"total_tokens":None,"cached_input_tokens":None,"usage_state":"unknown"}
    if hasattr(raw,"model_dump"):raw=raw.model_dump()
    if not isinstance(raw,dict):return {"input_tokens":None,"output_tokens":None,"total_tokens":None,"cached_input_tokens":None,"usage_state":"unknown"}
    def number(*names):
        for name in names:
            v=raw.get(name)
            if type(v) is int and v>=0:return v
        return None
    ins=number("input_tokens","prompt_tokens");outs=number("output_tokens","completion_tokens");total=number("total_tokens")
    if total is None and ins is not None and outs is not None:total=ins+outs
    details=raw.get("input_token_details") or raw.get("prompt_tokens_details") or {}
    if not isinstance(details,dict):details={}
    cached=details.get("cache_read",details.get("cached_tokens",number("prompt_cache_hit_tokens","cache_read_input_tokens")))
    return {"input_tokens":ins,"output_tokens":outs,"total_tokens":total,"cached_input_tokens":cached if type(cached) is int and cached>=0 else None,"usage_state":"reported" if ins is not None and outs is not None else "unknown"}

class Attempt:
    def __init__(self,name,kind="model",**fields):
        self.ctx=context.get();self.started=time.perf_counter();self.key=None;self.kind=kind;self.fields=fields
        self.price=price_snapshot(fields.get("model","")) if kind=="model" else None
        if kind=="model":fields["price_snapshot"]=self.price
        if self.ctx:self.key=self.ctx["db"].begin_call(self.ctx["task_id"],self.ctx["trace_id"],name,kind,**fields)
    def finish(self,value=None,status="completed",**fields):
        data=usage_of(value) if self.kind=="model" else {"usage_state":"not_applicable"}
        if self.kind=="model" and self.ctx and self.ctx.get("mode")=="simulated":data={**data,"usage_state":"simulated","input_tokens":None,"output_tokens":None,"total_tokens":None}
        if self.kind=="model":data.update(estimate(data,self.price))
        data.update(status=status,duration_ms=round((time.perf_counter()-self.started)*1000,3),**fields)
        if self.key:self.ctx["db"].finish_call(self.key,**data)
        return data

def summarize(calls):
    models=[c for c in calls if c["kind"]=="model"];tools=[c for c in calls if c["kind"]=="tool"]
    unknown=[c for c in models if c.get("usage_state") not in {"reported","simulated"}];simulated=[c for c in models if c.get("usage_state")=="simulated"]
    known={k:sum(c[k] for c in models if c.get("usage_state")!="simulated" and type(c.get(k)) is int and c[k]>=0) for k in ("input_tokens","output_tokens","total_tokens")}
    known["total_tokens"]=sum(c["total_tokens"] if type(c.get("total_tokens")) is int else sum(c.get(k) or 0 for k in ("input_tokens","output_tokens")) for c in models if c.get("usage_state")!="simulated")
    from decimal import Decimal
    currencies={c["cost_currency"] for c in models if c.get("cost_state")=="estimated"};complete_cost=bool(models) and all(c.get("cost_state")=="estimated" for c in models) and len(currencies)==1
    return {"model_attempts":len(models),"tool_attempts":len(tools),"tool_dispatched":sum(bool(c.get("invoked")) for c in tools),"known_tokens":known,"unknown_usage_calls":len(unknown),"simulated_model_calls":len(simulated),"usage_state":"unknown" if unknown else "simulated" if simulated else "reported" if models else "not_applicable","total_tokens":None if unknown or simulated else known["total_tokens"],"cost_amount":format(sum((Decimal(c["cost_amount"]) for c in models),Decimal(0)).normalize(),"f") if complete_cost else None if models else 0,"cost_currency":next(iter(currencies)) if complete_cost else None,"cost_state":"estimated" if complete_cost else "unknown_usage" if unknown else "simulated" if simulated else "unpriced_or_partial" if models else "not_applicable","tool_errors":sum(c.get("status")!="completed" for c in tools)}
