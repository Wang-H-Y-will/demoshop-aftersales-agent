"""Separate staff-only HTTP application. Shares business storage, not customer UI."""
import os
from contextlib import asynccontextmanager
from .settings import get_settings
from fastapi import FastAPI,HTTPException,Request,Response
from fastapi.responses import HTMLResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
from .business import Store,BusinessError,ROOT
from .local_config import database_url
from .staff_access import StaffAccess
from .support import SupportStore
from .policy_client import search_policy,PolicyUnavailable
from .service_chat import ServiceChat
from .task_ledger import TaskLedger
from .business_observation import observe_business

get_settings()
store=Store(database_url())
staff_access=StaffAccess()
@asynccontextmanager
async def lifespan(app):
    from .attachments import Attachments
    Attachments(store).migrate()
    yield
app=FastAPI(title="DemoShop 客服后台",lifespan=lifespan)
FRONTEND_DIR = ROOT.parents[1] / "frontend"
PAGE_DIR = FRONTEND_DIR / "staff"
app.mount("/assets", StaticFiles(directory=PAGE_DIR / "assets"), name="assets")
app.mount("/shared", StaticFiles(directory=FRONTEND_DIR / "shared"), name="shared")

class Entry(BaseModel):model_config={"extra":"forbid"}
class Decision(BaseModel):
    model_config={"extra":"forbid","str_strip_whitespace":True}
    decision:str=Field(pattern="^(approve|reject)$")
    note:str=Field(min_length=2,max_length=1000)
    attachment_ids:list[str]=Field(default_factory=list,max_length=10)
class Reply(BaseModel):
    model_config={"extra":"forbid","str_strip_whitespace":True}
    body:str=Field(min_length=1,max_length=4000)
    nonce:str=Field(min_length=1,max_length=128)
    status:str=Field(pattern="^(in_progress|waiting_customer|resolved)$")

class Verification(BaseModel):
    model_config={"extra":"forbid","str_strip_whitespace":True}
    values:dict[str,object]
    expected_facts_hash:str=Field(pattern="^[a-f0-9]{64}$")
    note:str=Field(min_length=2,max_length=1000)
    attachment_ids:list[str]=Field(default_factory=list,max_length=10)

def writes():
    if not get_settings().refund_tools_enabled:raise HTTPException(403,"当前客服后台为只读模式。")

@app.middleware("http")
async def response_policy(request,call_next):
    result=await call_next(request)
    result.headers["Cache-Control"]="no-store"
    result.headers["Cross-Origin-Resource-Policy"]="same-origin"
    result.headers["X-Frame-Options"]="DENY"
    return result

@app.exception_handler(BusinessError)
async def error_handler(request,exc):return JSONResponse({"error":exc.code},status_code=exc.status)

@app.get("/")
def frontend():return HTMLResponse((PAGE_DIR/"staff.html").read_text(encoding="utf-8"))
@app.get("/health")
def health():return {"status":"ok","service":"staff-console","writes_enabled":get_settings().refund_tools_enabled}

@app.get("/staff/tasks-ui")
def task_frontend():return HTMLResponse((PAGE_DIR/"staff_tasks.html").read_text(encoding="utf-8"))

@app.get("/staff/tasks")
def agent_tasks(request:Request):
    staff_access.require(request)
    rows=TaskLedger(store).list()
    from collections import Counter
    return {"tasks":[{k:r[k] for k in ("task_id","owner","goal","status","order_id","request_id","usage","updated_at")} for r in rows],"counts":dict(Counter(r["status"] for r in rows)),"statistics":TaskLedger(store).statistics(),"scope":"local observed tasks since U9; not production traffic"}

@app.get("/staff/tasks/{task_id}")
def agent_task_detail(request:Request,task_id:str):
    staff_access.require(request);ledger=TaskLedger(store)
    with ledger.db.connection() as c:row=c.execute("SELECT owner FROM agent_work_items WHERE task_id=?",(task_id,)).fetchone()
    if not row:raise BusinessError("task_not_accessible",404)
    return ledger.detail(row["owner"],task_id)
@app.get("/staff/session")
def session(request:Request):return staff_access.status(request)
@app.post("/staff/session")
def enter(request:Request,response:Response,body:Entry):return staff_access.enter(request,response)
@app.delete("/staff/session")
def leave(request:Request,response:Response):return staff_access.leave(request,response)
@app.get("/staff/refunds")
def refunds(request:Request,queue:str="pending"):
    staff=staff_access.require(request)
    return {**store.staff_requests(queue),"staff_id":staff["staff_id"],"writes_enabled":get_settings().refund_tools_enabled}
@app.get("/staff/refunds/{request_id}")
def detail(request:Request,request_id:str):
    staff_access.require(request);return store.staff_detail(request_id)
@app.get("/staff/refunds/{request_id}/evidence")
def evidence(request:Request,request_id:str):
    staff_access.require(request);value=store.staff_detail(request_id)
    try:return search_policy("申请整笔退款，核对订单归属、签收期限、损坏、标签、通电及确认缺陷例外、金额与人工审批条件。",category=value["review"]["order"]["category"],max_context_tokens=12000)
    except PolicyUnavailable as exc:raise HTTPException(503,str(exc)) from exc
@app.post("/staff/refunds/{request_id}/decision")
def decide(request:Request,request_id:str,body:Decision):
    staff=staff_access.write(request);writes()
    observe_business(store,request_id,"staff_approval",lambda:store.decide(request_id,body.decision,actor_id=staff["staff_id"],note=body.note,require_note=True,attachment_ids=body.attachment_ids),staff["staff_id"])
    return store.staff_detail(request_id)

@app.post("/staff/refunds/{request_id}/verification")
def verify(request:Request,request_id:str,body:Verification):
    staff=staff_access.write(request);writes()
    observe_business(store,request_id,"staff_verification",lambda:store.verify_facts(request_id,body.values,actor_id=staff["staff_id"],note=body.note,expected_facts_hash=body.expected_facts_hash,attachment_ids=body.attachment_ids),staff["staff_id"])
    return store.staff_detail(request_id)
@app.get("/staff/tickets")
def tickets(request:Request,queue:str="active"):
    staff_access.require(request)
    return {"tickets":SupportStore(store).list(queue=queue),"writes_enabled":get_settings().refund_tools_enabled}
@app.get("/staff/tickets/{ticket_id}")
def ticket(request:Request,ticket_id:str):
    staff_access.require(request)
    value=SupportStore(store).detail(ticket_id)
    from .attachments import Attachments
    materials=Attachments(store).list(value['owner_user_id'],value['order_id']) if value['order_id'] else []
    return {**value,"attachments":materials,"chat":ServiceChat(store).staff_transcript(ticket_id)}

@app.get("/staff/tickets/{ticket_id}/chat")
def ticket_chat(request:Request,ticket_id:str,after:int=0):
    staff_access.require(request)
    SupportStore(store).detail(ticket_id)
    if after<0:raise HTTPException(422,"Invalid cursor")
    return ServiceChat(store).staff_transcript(ticket_id,after)
@app.post("/staff/tickets/{ticket_id}/reply")
def reply(request:Request,ticket_id:str,body:Reply):
    staff=staff_access.write(request);writes()
    return SupportStore(store).message(ticket_id,actor_id=staff["staff_id"],body=body.body,nonce=body.nonce,status=body.status)

from .attachment_api import staff_routes
staff_routes(app,lambda:store,staff_access)

if __name__=="__main__":
    import uvicorn
    uvicorn.run(app,host="127.0.0.1",port=get_settings().staff_port)
