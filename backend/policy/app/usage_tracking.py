"""Policy-side model accounting; no order facts or refund authority stored here."""
from contextlib import contextmanager
import os
from pathlib import Path
import uuid
import json
from .call_accounting import UsageDB,context,summarize
from .env_paths import ROOT

def database():
    private=ROOT/'data/.postgres.local.json'
    configured=json.loads(private.read_text(encoding='utf-8'))['usage_url'] if private.is_file() and not os.getenv('PRA_USAGE_DATABASE_PATH') else None
    path=configured or Path(os.getenv("PRA_USAGE_DATABASE_PATH",str(ROOT/"artifacts/agent_usage/policy.sqlite")))
    db=UsageDB(path);db.migrate();return db

@contextmanager
def scope(goal="policy_answer"):
    existing=context.get()
    if existing:
        yield existing;return
    db=database();cid=uuid.uuid4().hex;key=db.create_task("local",cid,goal);trace=uuid.uuid4().hex
    db.begin_turn("local",cid,key,trace,trace,goal)
    ctx={"db":db,"task_id":key,"trace_id":trace,"mode":os.getenv("AGENT_GENERATION_MODE","real"),"outcome":"completed"}
    token=context.set(ctx)
    try:
        yield ctx
        db.finish_turn(trace,status="completed",outcome=ctx["outcome"])
        db.update_task("local",key,ctx["outcome"])
    except Exception as exc:
        db.finish_turn(trace,status="failed",outcome="waiting_retry",error_code=type(exc).__name__)
        db.update_task("local",key,"waiting_retry",error_code=type(exc).__name__)
        raise
    finally:context.reset(token)

def summary(ctx):
    return {"task_id":ctx["task_id"],"trace_id":ctx["trace_id"],**summarize(ctx["db"].calls(ctx["task_id"]))}
