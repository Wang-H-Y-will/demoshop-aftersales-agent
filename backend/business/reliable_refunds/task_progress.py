"""Step completion derives from observations, not from an assistant saying done."""
from .tool_contracts import CAPABILITIES,ACTION_CAPABILITIES

HUMAN_ACTIONS={"confirm_user","submit_request","verify_order_facts","await_approval","execute_refund"}
FINISHED_STEPS={"completed","skipped","rejected","expired"}

def mark(steps,action,status="completed",reason=None):
    for step in steps:
        if step["action"]==action:
            step["status"]=status
            if reason:step["reason_code"]=reason
            else:step.pop("reason_code",None)

def observe_tool(steps,name,value,error=None):
    caps=CAPABILITIES.get(name,set())
    for action,needs in ACTION_CAPABILITIES.items():
        if caps&needs:mark(steps,action,"failed" if error else "completed",error)
    if name in {"tool_search_policy","tool_search_service_knowledge"} and not error:
        action="retrieve_refund_policy" if name=="tool_search_policy" else "retrieve_service_knowledge"
        if not value.get("answerable") or not value.get("evidence_complete"):
            mark(steps,action,"blocked",value.get("reason") or "evidence_incomplete")

def append_step(steps,action,status="pending"):
    if not any(s["action"]==action for s in steps):steps.append({"step":len(steps)+1,"action":action,"depends_on":[steps[-1]["step"]] if steps else [],"status":status})

def finish_plan(turn,persisted=None):
    steps=turn.plan;intent=turn.intent
    if not intent:return {"consistent":True,"status":"completed","pending":[],"reason_codes":[]}
    if turn.direct_response:
        if intent.reason_code=="intent_classification_failed":mark(steps,"retry_intent_classification","waiting_retry","intent_classification_failed")
        elif turn.outcome=="handoff_offered":mark(steps,"offer_human_handoff","waiting_input","user_can_request_handoff")
        elif turn.outcome=="clarification":
            for step in steps:
                if step["action"] in {"clarify_goal","resolve_owned_order"}:step["status"]="waiting_input"
        else:
            for step in steps:
                if step["action"] in {"respond_smalltalk","refuse","offer_human_handoff"}:step["status"]="completed"
    valid=bool((turn.validation or {}).get("accepted"))
    mark(steps,"validate_and_answer","completed" if valid else "failed",None if valid else "answer_validation_failed")
    prepared=turn.prepared_confirmation
    if prepared:
        for action in ("resolve_owned_order","retrieve_refund_policy","evaluate_eligibility","prepare_confirmation"):mark(steps,action)
        append_step(steps,"confirm_user","waiting_confirmation")
        append_step(steps,"submit_request")
        if prepared.get("verification_required"):append_step(steps,"verify_order_facts")
        append_step(steps,"await_approval")
        append_step(steps,"execute_refund")
    eligibility=turn.eligibility_result or (prepared or {}).get("eligibility")
    status="completed"
    if turn.outcome in {"clarification","handoff_offered"}:status="waiting_input"
    elif turn.outcome=="refused":status="refused"
    elif turn.outcome=="awaiting_confirmation":status="waiting_confirmation"
    elif turn.outcome in {"error","incomplete"}:status="waiting_retry"
    if intent.topic=="refund_prepare" and eligibility:
        if eligibility["decision"]=="ineligible":
            status="not_eligible";mark(steps,"prepare_confirmation","skipped","not_eligible")
        elif eligibility["decision"]=="need_more_info" and not prepared:
            status="waiting_input";mark(steps,"prepare_confirmation","waiting_input","verification_required")
    if persisted and intent.topic=="refund_prepare":status=business_phase(persisted["status"])
    records=getattr(turn,"tool_records",[])
    security=any(r.get("authorization_blocked") for r in records)
    unresolved=set()
    for record in records:
        if record.get("requires_input"):continue
        names=CAPABILITIES.get(record["name"],{record["name"]})
        if record["status"]=="completed":unresolved.difference_update(names)
        else:unresolved.update(names)
    if not persisted and not prepared:
        if security:status="refused"
        elif getattr(turn,"required_input",None):status="waiting_input"
        elif unresolved or getattr(turn,"policy_error",False) or getattr(turn,"service_error",False):status="waiting_retry"
    missing=[s["action"] for s in steps if s["action"] not in HUMAN_ACTIONS and s["status"] not in {"completed","skipped"}]
    # A response can pause legitimately; an answer cannot hide missing required work.
    inconsistent=bool(missing and status in {"completed","waiting_confirmation"})
    if inconsistent:status="waiting_retry"
    pending=[{"action":s["action"],"status":s["status"],"reason_code":s.get("reason_code")} for s in steps if s["status"] not in FINISHED_STEPS]
    return {"consistent":not inconsistent,"status":status,"pending":pending,"reason_codes":["required_steps_incomplete"] if inconsistent else ["unauthorized_tool_attempt"] if security else ["tool_or_service_failure"] if unresolved else []}

def business_phase(status):
    return {"accepted":"processing","pending_approval":"waiting_approval","approved":"processing","processing":"processing","completed":"completed","rejected":"rejected","expired":"expired","failed":"failed"}.get(status,"waiting_retry")

def project_refund(steps,confirmation,request):
    if confirmation:
        append_step(steps,"confirm_user")
        mark(steps,"confirm_user","completed" if confirmation.get("confirmed_at") else "waiting_confirmation")
    if request:
        append_step(steps,"submit_request");mark(steps,"submit_request")
        if request.get("verification_required"):
            append_step(steps,"verify_order_facts","waiting_verification")
            mark(steps,"verify_order_facts","skipped" if request["status"] in {"rejected","expired"} else "waiting_verification")
        elif any(s["action"]=="verify_order_facts" for s in steps):mark(steps,"verify_order_facts")
        if request.get("policy_version")=="1.1" or request["amount_cents"]>100000 or request.get("approval_decision") or request["status"]=="pending_approval":
            append_step(steps,"await_approval")
            state="rejected" if request.get("approval_decision")=="reject" else "completed" if request.get("approval_decision")=="approve" else {"pending_approval":"waiting_approval","rejected":"rejected","expired":"expired"}.get(request["status"],"pending")
            mark(steps,"await_approval",state)
        append_step(steps,"execute_refund")
        state={"completed":"completed","failed":"failed","rejected":"skipped","expired":"skipped"}.get(request["status"],"pending" if request["status"]=="pending_approval" else "running")
        mark(steps,"execute_refund",state)
        if request["status"]=="pending_approval" and request.get("approval_decision"):
            mark(steps,"execute_refund","skipped" if request["approval_decision"]=="reject" else "pending")
            return "rejected" if request["approval_decision"]=="reject" else "processing"
        return business_phase(request["status"])
    return "waiting_confirmation" if confirmation and not confirmation.get("confirmed_at") else "waiting_submission" if confirmation else None
