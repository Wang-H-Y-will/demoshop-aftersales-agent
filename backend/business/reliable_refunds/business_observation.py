"""Observe approval/workflow attempts without using telemetry to authorize money."""
import sqlite3
from sqlalchemy.exc import IntegrityError
from .call_accounting import Attempt,context
from .task_ledger import TaskLedger
from .task_progress import business_phase

def observe_business(store,request_id,name,callback,actor_id=None):
    with store.transaction() as c:request=c.execute("SELECT r.*,c.conversation_id FROM refund_requests r JOIN confirmations c ON c.confirmation_id=r.confirmation_id WHERE r.request_id=?",(request_id,)).fetchone()
    if not request:return callback()
    request=dict(request);owner=request["owner_user_id"];cid=request["conversation_id"];ledger=TaskLedger(store)
    rows=ledger.db.tasks(owner,cid)
    found=next((r for r in rows if r["goal"]=="refund_prepare" and (r["data"].get("confirmation_id")==request["confirmation_id"] or r["data"].get("request_id")==request_id)),None)
    if found:key=found["task_id"]
    else:key=ledger.db.create_task(owner,cid,"refund_prepare",{"order_id":request["order_id"],"confirmation_id":request["confirmation_id"],"request_id":request_id,"plan":[],"historical_usage_unknown":True})
    trace="business-"+request_id+"-"+name
    try:ledger.db.begin_turn(owner,cid,key,trace,trace,name)
    except (sqlite3.IntegrityError,IntegrityError):pass  # A DBOS retry is another attempt of the same step.
    ctx={"db":ledger.db,"task_id":key,"trace_id":trace,"mode":"real"};token=context.set(ctx)
    span=Attempt(name,"workflow",request_id=request_id,actor_id=actor_id)
    try:
        result=callback();span.finish()
        current=store.request(owner,request_id)
        ledger.db.update_task(owner,key,business_phase(current["status"]),request_id=request_id,confirmation_id=request["confirmation_id"])
        ledger.db.finish_turn(trace,status="completed",outcome=current["status"])
        return result
    except Exception as exc:
        span.finish(status="failed",error_code=type(exc).__name__);ledger.db.finish_turn(trace,status="failed",outcome="waiting_retry",error_code=type(exc).__name__)
        raise
    finally:context.reset(token)
