"""Owned cross-turn task accounting; refund facts are always projected from Store."""
import copy
import hashlib
import uuid
from .business import BusinessError
from .call_accounting import UsageDB,context,summarize
from .task_progress import project_refund,FINISHED_STEPS

ACTIVE={"running","waiting_input","waiting_confirmation","waiting_submission","waiting_approval","processing","waiting_retry","waiting_human"}

class TaskLedger:
    def __init__(self,store):self.store=store;self.db=UsageDB(store.database_url)
    def migrate(self):self.db.migrate()
    def begin(self,owner,cid,intent,trace_id,nonce,mode="real"):
        self.store.conversation(owner,cid);goal="human_service" if intent.kind=="human_handoff" else intent.topic if intent.topic!="unknown" else intent.kind;chosen=None
        if goal in {"refund_prepare","refund_status"}:
            for row in self.db.tasks(owner,cid):
                if row["goal"]!="refund_prepare":continue
                detail=self.detail(owner,row["task_id"])
                if detail["status"] in ACTIVE and (not intent.order_id or row["data"].get("order_id") in {None,intent.order_id}):chosen=row["task_id"];break
        if intent.kind=="human_handoff":
            chosen=next((r["task_id"] for r in self.db.tasks(owner,cid) if r["status"]=="waiting_human"),chosen)
        if chosen is None and intent.kind not in {"unsafe","out_of_scope"}:
            latest=next(iter(self.db.tasks(owner,cid)),None)
            if latest and latest["status"] in {"waiting_input","waiting_retry"} and latest["goal"] in {"ambiguous","unknown"}:chosen=latest["task_id"]
        if chosen is None:chosen=self.db.create_task(owner,cid,"ambiguous" if intent.review_required else goal,{"order_id":intent.order_id,"intent":intent.model_dump(),"plan":[]})
        self.db.begin_turn(owner,cid,chosen,trace_id,nonce,"customer_chat")
        return {"db":self.db,"task_id":chosen,"trace_id":trace_id,"owner":owner,"conversation_id":cid,"mode":mode}
    def finish(self,ctx,response,http_status=200):
        owner,key=ctx["owner"],ctx["task_id"];row=self.db.task(owner,key);old=row["data"]
        intent=response.get("intent") or old.get("intent") or {};goal=row["goal"]
        if not (goal=="refund_prepare" and old.get("confirmation_id") or goal=="human_service" and old.get("ticket_id")) and intent.get("kind"):
            goal="human_service" if intent["kind"]=="human_handoff" else intent["topic"] if intent.get("topic") not in {None,"unknown"} else intent["kind"]
            with self.db.connection() as c:c.execute("UPDATE agent_work_items SET goal=? WHERE task_id=?",(goal,key))
        turn_plan=copy.deepcopy(response.get("task_plan") or old.get("plan",[]))
        plan=copy.deepcopy(turn_plan)
        if goal=="refund_prepare" and old.get("confirmation_id"):
            # A progress query is a turn plan, not another financial workflow.
            # Preserve the prepared workflow IDs/dependencies; Store projects its
            # confirmation/approval/execution states when read below.
            plan=copy.deepcopy(old.get("plan",[]))
        progress=response.get("task_progress") or {};outcome=response.get("outcome")
        status=progress.get("status") or ("waiting_human" if response.get("chat_mode")=="human" else "waiting_retry" if http_status>=400 else "waiting_input" if response.get("support_action") else "completed")
        if not progress and any("选择一笔订单" in m.get("content","") for m in response.get("messages",[])):status="waiting_input"
        prepared=response.get("confirmation") or {};request=response.get("request") or {}
        data={"intent":intent,"plan":plan,"last_turn_outcome":outcome or status,"order_id":(response.get("order") or {}).get("order_id") or request.get("order_id") or old.get("order_id"),"confirmation_id":prepared.get("confirmation_id") or old.get("confirmation_id"),"request_id":request.get("request_id") or old.get("request_id"),"ticket_id":response.get("ticket_id") or old.get("ticket_id"),"last_trace_id":ctx["trace_id"],"next_actions":progress.get("pending",[]),"result":{"eligibility":(response.get("eligibility") or {}).get("decision"),"error_code":response.get("error") or (response.get("routing_error") or {}).get("error_code"),"routing_error":response.get("routing_error"),"intent_kind":intent.get("kind"),"reason_code":intent.get("reason_code"),"validation":response.get("answer_validation")}}
        data['result'].update(dialogue_act=intent.get('dialogue_act','none'),route_source=intent.get('route_source'),rule_id=intent.get('rule_id'),review_reasons=intent.get('review_reasons',[]))
        self.db.update_task(owner,key,status,**data)
        self.db.finish_turn(ctx["trace_id"],status="completed" if http_status<400 else "failed",outcome=outcome or status,task_status=status,http_status=http_status,plan=turn_plan)
        return self.detail(owner,key)
    def detail(self,owner,key):
        try:row=self.db.task(owner,key)
        except LookupError:raise BusinessError("task_not_accessible",404) from None
        data=copy.deepcopy(row["data"]);confirmation=None;request=None
        cid=row["conversation_id"]
        if data.get("confirmation_id"):
            with self.store.transaction() as c:
                record=c.execute("SELECT * FROM confirmations WHERE confirmation_id=? AND owner_user_id=? AND conversation_id=?",(data["confirmation_id"],owner,cid)).fetchone()
            confirmation=dict(record) if record else None
        rid=data.get("request_id") or (confirmation or {}).get("used_request_id")
        if rid:request=self.store.request(owner,rid)
        status=row["status"];plan=data.get("plan",[])
        if row["goal"]=="human_service" and data.get("ticket_id"):
            with self.store.transaction() as c:ticket=c.execute("SELECT status FROM support_tickets WHERE ticket_id=? AND owner_user_id=?",(data["ticket_id"],owner)).fetchone()
            if ticket:status={"resolved":"completed","closed":"closed","waiting_customer":"waiting_input"}.get(ticket["status"],"waiting_human")
        if row["goal"]=="refund_prepare":
            projected=project_refund(plan,confirmation,request)
            if projected:status=projected
            if confirmation and not request:
                from datetime import datetime
                if self.store.clock()>=datetime.fromisoformat(confirmation["expires_at"]):
                    status="expired"
                    from .task_progress import mark
                    mark(plan,"confirm_user","expired","confirmation_expired")
                    for step in plan:
                        if step["action"] in {"submit_request","await_approval","execute_refund"} and step["status"] not in FINISHED_STEPS:
                            step.update(status="skipped",reason_code="confirmation_expired")
        calls=self.db.calls(key)
        # Old U9 swallowed classifier errors as user ambiguity. Correct only the
        # read projection; retain original events, provider errors and usage.
        last_classifications=[c for c in calls if c["trace_id"]==data.get("last_trace_id") and c["name"]=="intent_classification"]
        if status=="waiting_input" and data.get("intent",{}).get("reason_code")=="unrecognized_request" and last_classifications and all(c["status"] in {"failed","interrupted"} for c in last_classifications):
            status="waiting_retry"
            plan=[{"step":1,"action":"retry_intent_classification","depends_on":[],"status":"waiting_retry","reason_code":"intent_classification_failed"}]
            data["result"]={**data.get("result",{}),"error_code":"intent_classification_failed","state_correction":"historical_intent_failure"}
        pending=[s for s in plan if s["status"] not in FINISHED_STEPS]
        if status=="completed" and pending:
            status="waiting_retry";data["result"]={**data.get("result",{}),"error_code":"required_steps_incomplete"}
        turns=self.db.turns(key);usage=summarize(calls)
        if data.get("historical_usage_unknown"):usage.update(total_tokens=None,cost_amount=None,usage_state="unknown_historical",cost_state="unknown_historical",historical_usage_unknown=True)
        return {"task_id":key,"conversation_id":cid,"owner":owner,"goal":row["goal"],"status":status,"order_id":data.get("order_id"),"request_id":rid,"business_status":request["status"] if request else None,"completion_kind":"saved_simulated_refund" if row["goal"]=="refund_prepare" and status=="completed" else "information_or_decision" if status=="completed" else None,"plan":plan,"pending":pending,"result":data.get("result",{}),"usage":usage,"calls":calls,"turns":turns,"created_at":row["created_at"],"updated_at":row["updated_at"]}
    def list(self,owner=None,cid=None):
        return [self.detail(r["owner"],r["task_id"]) for r in self.db.tasks(owner,cid)]
    def statistics(self,owner=None):
        from collections import Counter
        tasks=self.list(owner);calls=[c for t in tasks for c in t["calls"]];turns=[v for t in tasks for v in t["turns"]];usage=summarize(calls)
        if any(t["usage"].get("historical_usage_unknown") for t in tasks):usage.update(total_tokens=None,cost_amount=None,usage_state="unknown_historical",cost_state="unknown_historical")
        total=len(tasks);completed=sum(t["status"]=="completed" for t in tasks)
        return {"observed_tasks":total,"by_status":dict(Counter(t["status"] for t in tasks)),"by_goal":{g:dict(Counter(t["status"] for t in tasks if t["goal"]==g)) for g in sorted({t["goal"] for t in tasks})},"completed_tasks":completed,"completion_fraction":{"numerator":completed,"denominator":total,"rate":completed/total if total else None},"completion_definition":"goal completed / all observed tasks; waiting and safe refusals remain separate; not answer accuracy","turns":len(turns),"replayed_requests":sum(v.get("replays",0) for v in turns),"average_model_attempts_per_task":usage["model_attempts"]/total if total else None,"average_tool_attempts_per_task":usage["tool_attempts"]/total if total else None,"average_model_attempts_per_turn":usage["model_attempts"]/len(turns) if turns else None,"average_tool_attempts_per_turn":usage["tool_attempts"]/len(turns) if turns else None,"usage":usage,"historical_unknown_tasks":sum(bool(t["usage"].get("historical_usage_unknown")) for t in tasks)}
    def api_task(self,owner,cid,order_id,route,**payload):
        from .agent_tasks import Intent
        trace=uuid.uuid4().hex;intent=Intent(kind="task",topic="refund_prepare",score=1,order_id=order_id)
        existing=next((r for r in self.db.tasks(owner,cid) if payload.get("confirmation_id") and r["data"].get("confirmation_id")==payload["confirmation_id"]),None)
        if existing:
            self.db.begin_turn(owner,cid,existing["task_id"],trace,trace,route)
            ctx={"db":self.db,"task_id":existing["task_id"],"trace_id":trace,"owner":owner,"conversation_id":cid,"mode":"real"}
        else:ctx=self.begin(owner,cid,intent,trace,trace)
        ctx["route"]=route
        return ctx
