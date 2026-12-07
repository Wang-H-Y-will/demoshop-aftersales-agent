"""Correlated JSONL stage/error logs; no prompts, secrets or raw tool arguments."""
from contextvars import ContextVar
from datetime import datetime,timezone
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import time
import traceback
import uuid
from .settings import get_settings,ROOT

current_trace=ContextVar("agent_trace",default=None)

def _hash(value):return hashlib.sha256(str(value).encode()).hexdigest()[:16]

def logger():
    settings=get_settings();path=Path(settings.trace_directory)
    if not path.is_absolute():path=ROOT/path
    path=path.resolve()
    name="agent_trace."+_hash(path);log=logging.getLogger(name)
    if not log.handlers:
        path.mkdir(parents=True,exist_ok=True);handler=RotatingFileHandler(path/"events.jsonl",maxBytes=settings.trace_max_bytes,backupCount=settings.trace_backups,encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"));log.addHandler(handler);log.setLevel(logging.INFO);log.propagate=False
    return log

class Trace:
    def __init__(self,owner,cid):
        self.trace_id=uuid.uuid4().hex;self.owner_hash=_hash(owner);self.conversation_hash=_hash(cid);self.started=time.perf_counter();self.events=[];self.tool_events=[]
    def emit(self,node,status="ok",**fields):
        # Fields are selected by callers; intentionally never accept raw message/args.
        denied={"api_key","key","token","password","prompt","message","body","arguments","args","content"}
        safe={k:v for k,v in fields.items() if k.lower() not in denied}
        row={"at":datetime.now(timezone.utc).isoformat(),"trace_id":self.trace_id,"owner_hash":self.owner_hash,"conversation_hash":self.conversation_hash,"node":node,"status":status,"elapsed_ms":round((time.perf_counter()-self.started)*1000,3),**safe}
        self.events.append(row)
        if node.startswith("tool."):self.tool_events.append(row)
        try:logger().info(json.dumps(row,ensure_ascii=False,default=str))
        except OSError:pass  # A log-disk error must not turn a saved refund into failure.
        return row
    def exception(self,node,exc,**fields):
        stack=[{"file":Path(f.filename).name,"line":f.lineno,"function":f.name} for f in traceback.extract_tb(exc.__traceback__)[-8:]]
        causes=[];cause=exc
        for _ in range(4):
            if cause is None:break
            causes.append(type(cause).__name__);cause=cause.__cause__ or cause.__context__
        return self.emit(node,"error",error_type=type(exc).__name__,cause_types=causes,stack=stack,**fields)
    def public(self):
        return {"trace_id":self.trace_id,"elapsed_ms":round((time.perf_counter()-self.started)*1000,3),"nodes":[{"node":e["node"],"status":e["status"]} for e in self.events],"tools":[{k:e[k] for k in ("node","status","tool","duration_ms","error_code","invoked") if k in e} for e in self.tool_events]}

def event(node,status="ok",**fields):
    trace=current_trace.get()
    if trace:return trace.emit(node,status,**fields)

def close_logs():
    for name,log in list(logging.Logger.manager.loggerDict.items()):
        if name.startswith("agent_trace.") and isinstance(log,logging.Logger):
            for handler in list(log.handlers):handler.close();log.removeHandler(handler)
