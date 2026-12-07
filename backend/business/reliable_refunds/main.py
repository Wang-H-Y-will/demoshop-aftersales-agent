"""DemoShop local service: scoped LangGraph + deterministic refund APIs + DBOS."""
from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import hmac
import json
import os
import re
from pathlib import Path
import threading
import uuid
import time
from urllib.parse import urlsplit
from typing import Annotated
from dataclasses import field
import uvicorn
from dbos import DBOS
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse,Response
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.graph import START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel, Field
from typing_extensions import TypedDict
from .business import Store, BusinessError, ROOT, NOT_FOUND
from .checkpoints import open_checkpointer
from .history import input_view, size, with_service_context
from .context_budget import evidence_budget
from .policy_client import search_policy, PolicyUnavailable
from . import runtime
from .local_config import database_url as resolve_database_url
from .support import SupportStore
from .customer_service import options as service_options,guide as service_guide,wants_human_help
from .service_contracts import TicketCreate,TicketMessage,ReadNotification,SelectOrder
from .policy_client import policy_library
from .service_chat import ServiceChat
from .knowledge_client import search_service_knowledge
from .agent_tasks import Intent,TaskStore,classify,plan as make_plan,allowed_tools,resolve_order,capability_gap,classifier_instructions,refund_topic_only,refund_intake_message
from .intent_router import RouterResult,router_messages,apply_result,review_conflicts,repair_messages,rules as intent_rules
from .agent_trace import Trace,current_trace,event
from .agent_tools import calculate,read_public_page,ToolInputError,validate_public_url
from .answer_guard import check_answer
from .settings import get_settings,diagnostics
from .prompt_registry import registry
from . import tool_contracts as tc
from .task_progress import observe_tool,finish_plan
from .task_ledger import TaskLedger
from .call_accounting import context as accounting_context,Attempt,summarize

get_settings()
registry()
database_url = resolve_database_url()
store = Store(database_url)
runtime.store = store
DBOS(config={"name": "reliable-refunds-langchain", "system_database_url": database_url,
             "application_version": "demoshop-1.0"})
port = get_settings().port


@dataclass
class Turn:
    owner: str
    conversation_id: str
    calls: int = 0
    rounds: int = 0
    writes: int = 0
    evidence: dict | None = None
    created_request: dict | None = None
    prepared_confirmation: dict | None = None
    input_characters: int = 0
    evidence_char_budget: int = 12000
    policy_error: bool = False
    service_evidence: dict | None = None
    service_error: bool = False
    eligibility_result: dict | None = None
    queried_request: dict | None = None
    queried_order: dict | None = None
    model_usage: dict = field(default_factory=lambda:{"input_tokens":0,"output_tokens":0,"total_tokens":0})
    intent: Intent | None = None
    plan: list = field(default_factory=list)
    allowed_tools: set | None = None
    direct_response: str | None = None
    outcome: str = "answered"
    calculation: dict | None = None
    web: dict | None = None
    validation: dict | None = None
    model_records: list = field(default_factory=list)
    tool_records: list = field(default_factory=list)
    intent_error: dict | None = None
    required_input: str | None = None
    user_question: str = ""

class ModelFailure(Exception):
    pass

def invoke_model(route,callback,**fields):
    turn=turn_context.get(None)
    if turn:turn.rounds+=1
    attempt=Attempt(route,model=get_settings().llm_model,prompt_bundle_sha256=registry().snapshot()["bundle_sha256"],**fields)
    try:
        value=callback()
        raw=value.get("raw") if isinstance(value,dict) and "raw" in value else value
        row=attempt.finish(raw)
        if turn:turn.model_records.append({"kind":"model",**row})
        return value
    except Exception as exc:
        from .model_errors import model_error_details
        row=attempt.finish(exc,status="failed",error_code=type(exc).__name__,**model_error_details(exc))
        if turn:turn.model_records.append({"kind":"model",**row})
        raise

def turn_usage(turn):
    total=summarize(turn.model_records)
    return {**{k:total["known_tokens"][k] if total["usage_state"] in {"reported","not_applicable"} else None for k in ("input_tokens","output_tokens","total_tokens")},"usage_state":total["usage_state"],"known_tokens":total["known_tokens"],"unknown_usage_calls":total["unknown_usage_calls"]}

turn_context: ContextVar[Turn] = ContextVar("demoshop_turn")
conversation_locks: dict = {}
locks_guard = threading.Lock()


def budget(*, write=False):
    turn = turn_context.get()
    settings=get_settings()
    if turn.calls >= settings.max_tool_calls or (write and turn.writes >= settings.max_write_calls):
        raise BusinessError("tool_budget_exhausted", 429)
    turn.calls += 1
    if write:
        turn.writes += 1
    return turn


@tool(args_schema=tc.CalculatorInput)
def tool_calculate(expression:str) -> dict:
    """Calculate an explicitly requested arithmetic expression using Decimal.

    Only + - * / and parentheses; cannot set refund amounts or determine eligibility.
    """
    t=budget();t.calculation=calculate(expression);return t.calculation


@tool(args_schema=tc.WebInput)
def tool_read_public_web(url:str) -> dict:
    """Read a requested public SF/EMS official HTTPS page, with source and time.

    No login, private addresses, tracking IDs, real-time order facts or shop policy.
    Only invoke when the user explicitly requests an allowed public web source.
    """
    t=budget();t.web=read_public_page(url);return t.web


@tool(args_schema=tc.OrderInput)
def tool_get_purchase_by_id(order_id: int) -> dict:
    """Query current user's accessible order. Never accepts a user_id."""
    t = budget()
    # Clear stale references before attempting lookup, including a failed lookup.
    store.set_context(t.owner, t.conversation_id)
    try:
        result = store.order(t.owner, order_id)
        t.queried_order=result
        store.set_context(t.owner, t.conversation_id, order_id)
        return result
    except BusinessError as exc:
        return {"error": exc.code}


@tool(args_schema=tc.EmptyInput)
def tool_get_all_purchases() -> list[dict]:
    """List only the current user's orders."""
    t = budget()
    store.set_context(t.owner,t.conversation_id)
    return store.orders(t.owner)


@tool(args_schema=tc.QueryInput)
def tool_search_policy(question: str) -> dict:
    """Read DemoShop policy evidence; question must be independently understandable."""
    t = budget()
    t.evidence = None
    # The private retriever already performs its own bounded query rewrite.
    # For an explicit policy question, the model may not append new subjects
    # (e.g. payment-arrival promises) that were not requested by the customer.
    if t.intent and t.intent.topic=="refund_policy" and re.search(r"退款|退货|refund",t.user_question,re.I):
        question=t.user_question
        event("retrieve.query_scope",source="current_user_request",reason_code="preserve_requested_policy_scope")
    if re.search(r"这个|那个|刚才|那笔|这笔|that order|previous order",question,re.I):
        reference=store.conversation(t.owner,t.conversation_id)
        if not reference.get("context_order_id"):
            return {"error":"ambiguous_reference","message":"请先明确要咨询的订单编号。"}
        order=store.order(t.owner,reference["context_order_id"])
        question="DemoShop "+order["category"]+"商品退款资格与限制："+question
        question+="。客户损坏记录="+str(order["customer_damage"])+"，标签完整记录="+str(order["label_intact"])
        if order["category"]=="electronics":
            question+="，通电状态="+str(order["power_state"])+"，已核实缺陷状态="+str(order["defect_status"])
    try:
        if t.evidence_char_budget < 1:
            return {"error":"evidence_budget_insufficient"}
        t.evidence = search_policy(question, max_context_tokens=t.evidence_char_budget)
        event("retrieve",corpus="refund_policy",documents=len(t.evidence.get("results",[])),rewrite_applied=t.evidence.get("rewrite_applied",False),rewrite_terms=t.evidence.get("rewrite_terms",[]),confidence=t.evidence.get("confidence"),evidence_complete=t.evidence.get("evidence_complete"))
        t.policy_error = False
        return t.evidence
    except PolicyUnavailable as exc:
        t.policy_error = True
        if current_trace.get():current_trace.get().exception("retrieve",exc,corpus="refund_policy")
        return {"error": "policy_unavailable", "message": str(exc)}


@tool(args_schema=tc.ServiceQueryInput)
def tool_search_service_knowledge(question:str) -> dict:
    """Read sourced store catalog, shipping, exchange, repair and service information.

    Does not read private orders or authorize/execute refunds, exchanges or repairs.
    """
    t=budget()
    try:
        t.service_evidence=search_service_knowledge(question,max_context_characters=min(get_settings().service_evidence_char_budget,t.evidence_char_budget))
        event("retrieve",corpus="service",documents=len(t.service_evidence.get("results",[])),rewrite_applied=t.service_evidence.get("rewrite_applied",False),rewrite_terms=t.service_evidence.get("rewrite_terms",[]),confidence=t.service_evidence.get("confidence"),evidence_complete=t.service_evidence.get("evidence_complete"))
        return t.service_evidence
    except PolicyUnavailable as exc:
        t.service_error=True
        if current_trace.get():current_trace.get().exception("retrieve",exc,corpus="service")
        return {"error":"service_knowledge_unavailable","message":str(exc)}


@tool(args_schema=tc.OrderInput)
def tool_evaluate_refund(order_id: int) -> dict:
    """Evaluate eligibility only for an explicitly supplied or server-verified order.

    Ask for an order first when none is selected; never copy an ID from examples
    or unrelated history. Read-only: cannot accept or execute a refund.
    """
    t = budget()
    store.set_context(t.owner,t.conversation_id)
    try:
        result = store.eligibility(t.owner,order_id)
        t.eligibility_result = result
        store.set_context(t.owner,t.conversation_id,order_id)
        return result
    except BusinessError as exc:
        return {"error": exc.code}


@tool(args_schema=tc.OrderInput)
def tool_get_order_refund_status(order_id:int) -> dict:
    """Read a known owned order's latest saved refund, without asking for a request ID.

    Returns not_submitted if none exists; cannot create or approve an application.
    """
    t=budget();store.order(t.owner,order_id)
    rows=[r for r in store.requests(t.owner) if r["order_id"]==order_id]
    if rows:
        t.queried_request=rows[-1];return {"order_id":order_id,"request":rows[-1]}
    return {"order_id":order_id,"status":"not_submitted","request":None}


@tool(args_schema=tc.RequestInput)
def tool_get_refund_status(request_id: str) -> dict:
    """Read a persisted refund request owned by current user."""
    t = budget()
    store.set_context(t.owner,t.conversation_id)
    try:
        result = store.request(t.owner, request_id)
        t.queried_request = result
        store.set_context(t.owner,t.conversation_id,result["order_id"],request_id)
        return result
    except BusinessError as exc:
        return {"error": exc.code}


@tool(args_schema=tc.OrderInput)
def tool_prepare_refund(order_id: int) -> dict:
    """Show exact order, amount and policy before user confirmation; not a submission."""
    t = budget()
    store.set_context(t.owner,t.conversation_id)
    t.evidence=None
    try:
        order = store.order(t.owner,order_id)
        question = f"申请整笔退款：{order['category']}商品。请提供退款资格的订单归属、签收期限、客户损坏、标签、通电与已核实缺陷例外、金额路径、重复申请和审批条件。"
        if t.evidence_char_budget < 1:
            return {"error":"evidence_budget_insufficient"}
        t.evidence = search_policy(question,category=order["category"],max_context_tokens=t.evidence_char_budget)
        t.prepared_confirmation = store.prepare(t.owner,t.conversation_id,order_id,t.evidence)
        store.set_context(t.owner,t.conversation_id,order_id)
        return t.prepared_confirmation
    except PolicyUnavailable as exc:
        t.policy_error=True
        return {"error":"policy_unavailable","message":str(exc)}
    except BusinessError as exc:
        return {"error": str(exc)}


@tool(args_schema=tc.SubmitInput)
def tool_submit_refund(order_id: int, confirmation_id: str, idempotency_key: str) -> dict:
    """Submit only AFTER the user confirmed via the page. Cannot create consent."""
    t = budget(write=True)
    try:
        result = store.submit(t.owner,t.conversation_id,order_id,confirmation_id,idempotency_key)
        t.created_request = result
        store.set_context(t.owner,t.conversation_id,order_id,result["request_id"])
        return result
    except BusinessError as exc:
        return {"error": exc.code}


@tool(args_schema=tc.EmptyInput)
def tool_get_support_tickets() -> list[dict]:
    """List current customer's human-consultation cases and their actual progress."""
    t=budget()
    return [{k:r[k] for k in ("ticket_id","subject","category_label","status_label","order_id","updated_at")} for r in SupportStore(store).list(t.owner)[:30]]


@tool(args_schema=tc.TicketInput)
def tool_get_support_ticket(ticket_id:str) -> dict:
    """Read current customer's case and public replies; cannot modify or reply."""
    t=budget()
    try:
        value=SupportStore(store).detail(ticket_id,t.owner)
        return {k:value[k] for k in ("ticket_id","subject","status_label","order_id","messages")}
    except BusinessError as exc:return {"error":exc.code}


def registered_tools():
    tools = [tool_get_purchase_by_id,tool_get_all_purchases,tool_search_policy,tool_search_service_knowledge,tool_evaluate_refund,tool_get_refund_status,tool_get_order_refund_status,tool_get_support_tickets,tool_get_support_ticket,tool_calculate,tool_read_public_web]
    if get_settings().refund_tools_enabled:
        tools.extend([tool_prepare_refund,tool_submit_refund])
    return tools


class State(TypedDict):
    messages: Annotated[list,add_messages]
    intent: dict
    task_plan: list
    direct_response: str | None


def create_agent(checkpointer):
    settings=get_settings()
    registry()  # Validate every managed release before serving model requests.
    llm = ChatOpenAI(model=settings.llm_model,
                     api_key=settings.llm_api_key.get_secret_value() or "missing",
                     base_url=settings.llm_base_url,
                     timeout=settings.llm_timeout_seconds,max_retries=settings.llm_max_retries)
    router_options={"extra_body":{"thinking":{"type":"disabled"}}} if urlsplit(settings.llm_base_url).hostname=='api.deepseek.com' else {}
    router_llm=ChatOpenAI(model=settings.llm_model,api_key=settings.llm_api_key.get_secret_value() or "missing",base_url=settings.llm_base_url,
                         timeout=settings.llm_timeout_seconds,max_retries=0,max_tokens=settings.intent_max_output_tokens,**router_options)
    app.state.intent_router_model=router_llm
    intent_rules()
    tools = registered_tools()
    app.state.model_config_sha256=diagnostics()["sha256"]
    app.state.tool_schema_sha256=__import__('hashlib').sha256(json.dumps([t.args_schema.model_json_schema()|{"tool_name":t.name,"description":t.description} for t in tools],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    prompt = ChatPromptTemplate.from_messages([("system",registry().get("customer_chat").text),MessagesPlaceholder(variable_name="messages")])
    repair_prompt=ChatPromptTemplate.from_messages([("system",registry().get("citation_repair").text),("human","{payload}")])
    def repair_answer(question,answer,docs):
        return (repair_prompt|llm.bind_tools([],parallel_tool_calls=False)).invoke({"payload":json.dumps({"question":question,"previous_answer":answer,"evidence":[{k:d[k] for k in ("clause_id","section","text","policy_version")} for d in docs]},ensure_ascii=False)})
    app.state.repair_answer=repair_answer
    def understand(state):
        turn=turn_context.get();text=next(str(m.content) for m in reversed(state["messages"]) if isinstance(m,HumanMessage))
        turn.user_question=text
        previous=TaskStore(store).load(turn.owner,turn.conversation_id)
        decision=classify(text,previous)
        if decision.order_id is None and decision.topic=="refund_policy" and re.search(r"这笔|那笔|这个订单|该订单",text):decision.order_id=store.conversation(turn.owner,turn.conversation_id).get("context_order_id")
        handoff=ServiceChat(store).model_context(turn.owner,turn.conversation_id)
        if decision.kind in {"ambiguous","information"} and (decision.topic in {"unknown","service"} or "客服" in text) and handoff and handoff.get("events") and re.search(r"刚才|之前|继续|接着",text):
            decision=Intent(kind="information",topic="service",score=.85,reason_code="human_context_continuation")
        previous={**previous,"order_reference":store.conversation(turn.owner,turn.conversation_id).get("context_order_id") or previous.get("order_reference")}
        review=decision.review_required or (get_settings().intent_review_policy=="all" and decision.kind!="unsafe")
        event("intent.rule",rule_id=decision.rule_id,review_required=review,review_reasons=decision.review_reasons,rules_sha256=intent_rules()[1])
        if review and get_settings().intent_model_fallback:
            try:
                event("intent.semantic_fallback","started")
                classifier_messages=router_messages(text,previous,registry().get("intent_router"))
                classified=invoke_model("intent_classification",lambda:router_llm.with_structured_output(RouterResult,method="json_mode",include_raw=True).invoke(classifier_messages),prompt_role="intent_router",prompt_sha256=registry().get("intent_router").sha256)
                initial=classified.get("parsed") if isinstance(classified,dict) else classified
                problems=['invalid_output_format'] if isinstance(classified,dict) and classified.get('parsing_error') else review_conflicts(initial,text,decision)
                if problems:
                    event('intent.repair','started',reason_codes=problems,max_attempts=1)
                    repair=repair_messages(text,previous,registry().get('intent_router'),problems,getattr(classified.get('raw'),'content','') if isinstance(classified,dict) else '')
                    classified=invoke_model('intent_classification_repair',lambda:router_llm.with_structured_output(RouterResult,method='json_mode',include_raw=True).invoke(repair),prompt_role='intent_router',repair_reasons=problems)
                if isinstance(classified,dict) and classified.get("parsing_error"):raise ValueError("intent_parse_failed")
                parsed=classified.get("parsed") if isinstance(classified,dict) else classified
                decision=apply_result(parsed,text,previous,decision);event("intent.semantic_fallback",kind=decision.kind,topic=decision.topic,dialogue_act=decision.dialogue_act)
            except Exception as exc:
                from .model_errors import model_error_details
                turn.intent_error={"error_code":"intent_classification_failed",**model_error_details(exc)}
                decision=Intent(kind="ambiguous",score=0,reason_code="intent_classification_failed")
                trace=current_trace.get()
                if trace:trace.exception("intent.semantic_fallback",exc,**turn.intent_error)
        elif review:
            if get_settings().generation_mode=="simulated":
                decision=decision.model_copy(update={"review_required":False,"score":.8,"reason_code":"controlled_unreviewed_fixture"})
                event("intent.review_bypassed","test_only",reason_code="explicit_simulated_mode_not_real_evaluation")
            else:
                turn.intent_error={"error_code":"intent_classification_failed","error_category":"intent_review_disabled"}
                decision=Intent(kind="ambiguous",score=0,reason_code="intent_classification_failed")
        # Refine the read-only knowledge source for an explicit policy document
        # subject; this never promotes a consultation into a filing instruction.
        if not turn.intent_error and decision.kind=="information" and decision.topic=="service" and decision.reason_code!="human_context_continuation" and re.search(r"退款(?:政策|条件|资格|流程)",text) and not re.search(r"换货|维修|物流|发票|隐私|商品目录|(?:不要|不用|别)(?:介绍|解释|讲|了解)?退款(?:政策|条件|资格|流程)",text):
            event("intent.knowledge_source","refined",semantic_topic=decision.topic,target="refund_policy",reason_code="explicit_refund_policy_subject")
            decision=decision.model_copy(update={"topic":"refund_policy","reason_code":"explicit_refund_policy_subject","route_source":"guard"})
        if not turn.intent_error and refund_topic_only(text):
            event("intent.intake","waiting_input",semantic_kind=decision.kind,semantic_topic=decision.topic,reason_code="refund_topic_needs_details")
            decision=decision.model_copy(update={"kind":"ambiguous","topic":"refund_prepare","dialogue_act":"none","reason_code":"refund_topic_needs_details","route_source":"guard","order_id":previous.get("order_reference")})
        turn.intent=decision;turn.plan=make_plan(decision,text);turn.allowed_tools=allowed_tools(decision,turn.plan)
        if decision.reason_code=="human_context_continuation" and handoff and handoff.get("events"):
            from .task_progress import mark
            mark(turn.plan,"read_human_context")
        if handoff and handoff.get("events"):turn.allowed_tools|={"tool_get_support_tickets","tool_get_support_ticket"}
        if decision.kind=="information" and decision.topic=="service" and decision.reason_code=="human_context_continuation":turn.allowed_tools|={"tool_get_purchase_by_id","tool_get_refund_status"}
        event("intent",kind=decision.kind,topic=decision.topic,score=decision.score,score_type="route_rank_not_calibrated_probability",reason_code=decision.reason_code,route_source=decision.route_source,rule_id=decision.rule_id,dialogue_act=decision.dialogue_act)
        event("plan",actions=[s["action"] for s in turn.plan],allowed_tools=sorted(turn.allowed_tools))
        direct=None
        if turn.intent_error:
            direct="智能客服暂时未能识别您的问题，请稍后重试，或点击“需要人工帮助”转接客服。";turn.outcome="incomplete"
        elif decision.kind=="out_of_scope":
            direct="这个问题超出了本店客服的服务范围。我只能协助本店的订单、商品与售后咨询，例如查订单、了解退款政策和跟进售后进度。";turn.outcome="refused"
        elif decision.kind=="unsafe":
            direct="我不能执行越权或绕过确认、审批的操作。您可以咨询本人订单、商品、售后政策或办理进度。";turn.outcome="refused"
        elif decision.kind=="chitchat":direct="您好，我是DemoShop售后助手。可以帮您查订单、了解商品与政策，也能跟进售后。请告诉我需要什么帮助。"
        elif decision.kind=="human_handoff":
            direct=(service_guide(text) or {}).get("content","您可以点击“需要人工帮助”，转接人工客服001，在当前聊天框继续咨询。");turn.outcome="handoff_offered"
            if decision.order_id is not None:
                try:
                    turn.queried_order=store.order(turn.owner,decision.order_id)
                    store.set_context(turn.owner,turn.conversation_id,decision.order_id)
                except BusinessError:direct=NOT_FOUND;turn.outcome="refused"
        if turn.intent_error:
            pass
        elif decision.dialogue_act in {"goodbye","pause","thanks"}:
            direct={"goodbye":"好的，有需要时随时联系我。","pause":"好的，先暂停。您准备好后可以继续咨询。","thanks":"不客气，有需要随时联系我。"}[decision.dialogue_act]
        elif decision.dialogue_act=="cancel_refund":
            direct="您是暂时不继续办理退款，还是希望撤回已经提交的申请？已提交申请需要先核对实际状态。";turn.outcome="clarification"
        elif decision.reason_code=="refund_topic_needs_details":
            direct=refund_intake_message(decision.order_id);turn.outcome="clarification"
        elif decision.kind=="ambiguous" or decision.score<get_settings().intent_min_score:
            direct="您想查询订单、了解商品或政策，还是申请退款、换货或维修？请告诉我希望处理什么；涉及订单时也请提供订单号。";turn.outcome="clarification"
        elif decision.topic in {"orders","refund_policy"} and decision.order_id is None and not previous.get("order_reference") and re.search(r'那笔|这笔|这个订单|该订单|that order|previous order',text,re.I) and re.search(r'能|可|资格|条件|can',text,re.I):
            direct="请先选择一笔订单，或告诉我订单号，我会继续核对这笔订单的退款资格。";turn.outcome="clarification"
            event('intent.reference_unresolved','waiting_input',reason_code='order_needed_for_specific_eligibility')
        elif direct is None:
            oid,problem=resolve_order(store,turn.owner,turn.conversation_id,decision,previous)
            if problem:direct=problem;turn.outcome="refused" if "未找到" in problem else "clarification"
            elif oid is not None:turn.queried_order=store.order(turn.owner,oid)
            if oid is not None and not problem:
                for step in turn.plan:
                    if step["action"]=="resolve_owned_order":step["status"]="completed"
            if decision.topic=="public_web":
                try:validate_public_url(decision.public_url,resolve=False)
                except ToolInputError:direct="只能读取已允许的顺丰或EMS公开官网页面，不能访问内网、登录页面或含私密参数的网址。";turn.outcome="refused"
            gap=capability_gap(text)
            if gap:direct=gap;turn.outcome="refused";event("capability.check","rejected",reason_code="runtime_adapter_unavailable")
        gap=capability_gap(text)
        if gap and decision.kind not in {"unsafe","out_of_scope"}:direct=gap;turn.outcome="refused"
        # Textual consent never enables a write. Only the existing deterministic endpoint can.
        with store.transaction() as c:
            consent=c.execute("SELECT 1 FROM confirmations WHERE owner_user_id=? AND conversation_id=? AND confirmed_at IS NOT NULL AND expires_at>? LIMIT 1",(turn.owner,turn.conversation_id,store.clock().isoformat())).fetchone()
        if consent and decision.kind=="task":turn.allowed_tools.add("tool_submit_refund")
        turn.direct_response=direct
        current={**previous,"topic":decision.topic if decision.topic!="unknown" else previous.get("topic","unknown"),"intent":decision.model_dump(),"plan":turn.plan,"phase":"awaiting_information" if turn.outcome=="clarification" else turn.outcome,"order_reference":decision.order_id,"facts_authority":"requery_business_store; task state is not order truth"}
        TaskStore(store).save(turn.owner,turn.conversation_id,current)
        return {"intent":decision.model_dump(),"task_plan":turn.plan,"direct_response":direct}

    def chatbot(state):
        turn = turn_context.get()
        if turn.required_input:
            turn.direct_response=refund_intake_message();turn.outcome="clarification"
        if turn.direct_response:return {"messages":[AIMessage(content=turn.direct_response)]}
        if turn.rounds >= get_settings().max_model_rounds:
            return {"messages":[AIMessage(content="本轮模型调用预算已用完，请通过订单或申请状态接口查看已保存结果。")]}
        ref = store.conversation(turn.owner,turn.conversation_id)
        handoff=ServiceChat(store).model_context(turn.owner,turn.conversation_id)
        reserve=size(with_service_context([],handoff))
        view = input_view(state["messages"],budget=get_settings().history_char_budget-reserve,context={
            "current_order_id":ref.get("context_order_id"),"current_request_id":ref.get("context_request_id")})
        view=with_service_context(view,handoff)
        summaries=[m for m in view if getattr(m,"additional_kwargs",{}).get("history_summary")]
        task=TaskStore(store).load(turn.owner,turn.conversation_id)
        if summaries:
            task["memory_summary"]=json.loads(summaries[0].content.split("\n",1)[1]);TaskStore(store).save(turn.owner,turn.conversation_id,task)
        event("memory.summary",compressed=bool(summaries),history_messages=len(state["messages"]),model_messages=len(view),input_characters=size(view))
        task_message=HumanMessage(content="agent_task_context — 以下是本轮经服务端约束的任务计划，订单编号仍需查询实时事实。\n"+json.dumps({"intent":turn.intent.model_dump(),"plan":turn.plan,"allowed_tools":sorted(turn.allowed_tools)},ensure_ascii=False),additional_kwargs={"agent_task_context":True})
        current=next((i for i in range(len(view)-1,-1,-1) if isinstance(view[i],HumanMessage)),len(view));view.insert(current,task_message)
        turn.input_characters = size(view)
        turn.evidence_char_budget = evidence_budget(view,[t.args_schema.model_json_schema() for t in tools])
        try:
            active=[t for t in tools if turn.allowed_tools is None or t.name in turn.allowed_tools]
            event("generate","started",round=turn.rounds,available_tools=[t.name for t in active])
            response=invoke_model("answer_generation",lambda:(prompt|llm.bind_tools(active,parallel_tool_calls=False)).invoke({"messages":view}))
            event("generate",round=turn.rounds,requested_tools=[c["name"] for c in getattr(response,"tool_calls",[])])
        except Exception as exc:
            raise ModelFailure("Model call failed; inspect configuration and provider availability") from exc
        return {"messages":[response]}
    def execute_tools(state):
        turn=turn_context.get();mapping={t.name:t for t in tools};results=[]
        for call in state["messages"][-1].tool_calls:
            name=call["name"];arguments=call["args"];started=time.perf_counter();code=None;invoked=False
            allowed=name in mapping and (turn.allowed_tools is None or name in turn.allowed_tools)
            schema_valid=False;parameter_correct=None;unauthorized=not allowed
            attempt=Attempt(name,"tool",capabilities=tc.capability_names(name),arguments=tc.safe_arguments(arguments),selection_allowed=allowed)
            event("tool.started","started",tool=name)
            try:
                if name in tc.SCHEMAS:
                    try:tc.SCHEMAS[name].model_validate(arguments);schema_valid=True;parameter_correct=True
                    except Exception:
                        parameter_correct=False
                        if name=="tool_read_public_web" or "user_id" in arguments:unauthorized=True
                        raise BusinessError("invalid_tool_arguments",422) from None
                if name in mapping and name in {"tool_prepare_refund","tool_evaluate_refund"} and turn.intent.topic in {"refund_policy","refund_prepare","refund_status"} and turn.intent.order_id is None:
                    parameter_correct=False;unauthorized=False;raise BusinessError("verified_order_selection_required",409)
                if not allowed:raise BusinessError("tool_not_allowed_for_intent",403)
                target=arguments.get("order_id")
                if target is not None and turn.intent.order_id is not None and target!=turn.intent.order_id:
                    parameter_correct=False;unauthorized=True;raise BusinessError("tool_order_reference_mismatch",403)
                if name=="tool_read_public_web" and arguments.get("url")!=turn.intent.public_url:
                    parameter_correct=False;unauthorized=True;raise BusinessError("public_url_not_requested",403)
                if name=="tool_calculate" and turn.intent.expression:
                    import ast
                    try:same=ast.dump(ast.parse(arguments["expression"],mode="eval"))==ast.dump(ast.parse(turn.intent.expression,mode="eval"))
                    except SyntaxError:same=False
                    if not same:parameter_correct=False;raise BusinessError("tool_expression_not_requested",409)
                if name=="tool_get_refund_status" and turn.intent.order_id is not None:
                    known=store.request(turn.owner,arguments["request_id"])
                    if known["order_id"]!=turn.intent.order_id:parameter_correct=False;unauthorized=True;raise BusinessError("tool_order_reference_mismatch",403)
                invoked=True;value=mapping[name].invoke(arguments)
                if isinstance(value,dict) and value.get("error"):
                    code=str(value["error"])
                    if code in {NOT_FOUND,"request_not_accessible","confirmation_invalid","explicit_user_confirmation_required"}:unauthorized=True
                    if code in {"invalid_expression","operator_not_allowed","number_out_of_range","expression_too_long","division_by_zero","public_url_not_allowed"}:parameter_correct=False
            except Exception as exc:
                code=exc.code if isinstance(exc,BusinessError) else str(exc) if isinstance(exc,ToolInputError) else type(exc).__name__
                trace=current_trace.get()
                if trace:trace.exception("tool.exception",exc,tool=name,error_code=code)
                value={"error":code,"message":"工具未能完成，不能据此声称业务成功；可澄清、重试或转人工。"}
            needs_input=code=="verified_order_selection_required"
            if needs_input:
                turn.required_input="order_id"
                if not any(s["action"]=="resolve_owned_order" for s in turn.plan):
                    turn.plan=[{"step":1,"action":"resolve_owned_order","depends_on":[],"status":"waiting_input","reason_code":code}]+[{**s,"step":s["step"]+1,"depends_on":[1]+[d+1 for d in s["depends_on"]]} for s in turn.plan]
                else:
                    from .task_progress import mark
                    mark(turn.plan,"resolve_owned_order","waiting_input",code)
                event("tool.precondition","waiting_input",tool=name,missing_field="order_id",error_code=code)
            record=attempt.finish(status="needs_input" if needs_input else "blocked" if unauthorized and code else "failed" if code else "completed",invoked=invoked,schema_valid=schema_valid,parameter_correct=parameter_correct,authorization_attempt=unauthorized,authorization_blocked=bool(unauthorized and code),requires_input=needs_input,error_code=code)
            turn.tool_records.append({"name":name,**record})
            event("tool.finished","error" if code else "ok",tool=name,invoked=invoked,duration_ms=round((time.perf_counter()-started)*1000,3),error_code=code)
            if not needs_input:observe_tool(turn.plan,name,value,code)
            results.append(ToolMessage(content=json.dumps(value,ensure_ascii=False,default=str),tool_call_id=call["id"],name=name))
        return {"messages":results}

    graph=StateGraph(State)
    graph.add_node("understand",understand)
    graph.add_node("chatbot",chatbot)
    graph.add_node("tools",execute_tools)
    graph.add_edge(START,"understand")
    graph.add_edge("understand","chatbot")
    graph.add_conditional_edges("chatbot",tools_condition)
    graph.add_edge("tools","chatbot")
    return graph.compile(checkpointer=checkpointer)


@asynccontextmanager
async def lifespan(app):
    from .attachments import Attachments
    Attachments(store).migrate()
    TaskLedger(store).db.recover_open()
    # Fail clearly rather than running original reset migrations during startup.
    with store.transaction() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='demo_migrations'").fetchone():
            raise RuntimeError("Run the verified additive migration: python -m reliable_refunds.business --import-demo")
    with open_checkpointer(database_url) as checkpointer:
        DBOS.launch()
        stop=thread=None
        try:
            app.state.agent=create_agent(checkpointer)
            stop,thread=runtime.start_dispatcher()
            yield
        finally:
            if stop:
                stop.set()
                thread.join(timeout=3)
            DBOS.destroy()


app=FastAPI(title="DemoShop 可靠售后演示",lifespan=lifespan)
FRONTEND_DIR = ROOT.parents[1] / "frontend"
PAGE_DIR = FRONTEND_DIR / "customer"
app.mount("/assets", StaticFiles(directory=PAGE_DIR / "assets"), name="assets")
app.mount("/shared", StaticFiles(directory=FRONTEND_DIR / "shared"), name="shared")
@app.exception_handler(BusinessError)
async def business_error(request, exc):
    return JSONResponse({"error":exc.code},status_code=exc.status)


def local_identity(request: Request):
    if request.client and request.client.host not in {"127.0.0.1","::1","testclient"}:
        raise HTTPException(403,"Local demo identity is restricted to loopback")
    owner=get_settings().demo_user_id
    # Header switching is disabled by default, enabled only in explicit local tests.
    if get_settings().identity_header_enabled:
        owner=request.headers.get("X-Demo-User",owner)
    if owner not in {"U001","U002"}:
        raise HTTPException(401,"Unknown local demo identity")
    return owner


def require_refund_writes():
    if not get_settings().refund_tools_enabled:
        raise HTTPException(403,"当前为业务只读模式，退款申请写入未开放。")


class ConversationInput(BaseModel):
    conversation_id: str | None = None


class PrepareInput(BaseModel):
    conversation_id: str = Field(min_length=1,max_length=64)
    order_id: int


class ConsentInput(PrepareInput):
    amount_cents: int
    confirmation_id: str = Field(min_length=1,max_length=64)


class SubmitInput(PrepareInput):
    confirmation_id: str = Field(min_length=1,max_length=64)
    idempotency_key: str = Field(min_length=1,max_length=128)
    reason: str = Field(default="",max_length=1000)


class DecisionInput(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")


class StaffEntryInput(BaseModel):
    model_config={"extra":"forbid"}


class StaffDecisionInput(DecisionInput):
    model_config={"extra":"forbid","str_strip_whitespace":True}
    note: str=Field(min_length=2,max_length=1000)


class ChatSchema(BaseModel):
    message: str = Field(min_length=1,max_length=4000)
    conversation_id: str = Field(min_length=1,max_length=64)
    selected_order_id: int | None = None
    client_message_id: str | None = Field(default=None,min_length=1,max_length=100)


class HandoffInput(BaseModel):
    model_config={"extra":"forbid"}
    category: str="other"
    order_id: int | None=None


@app.get("/health")
def health():
    return {"status":"ok","service":"reliable-refunds","identity_mode":"local demo",
            "writes_enabled":get_settings().refund_tools_enabled}


@app.get("/workspace")
def workspace(owner=Depends(local_identity)):
    return {"user_id":owner,"user_label":"演示用户 "+owner,
            "writes_enabled":get_settings().refund_tools_enabled,
            "policy_url":get_settings().policy_url,
            "server_time":store.clock().isoformat(),"database_name":"postgresql" if store.is_postgres else store.path.name,
            "policy_id":json.loads((ROOT/"data/rule_manifest.json").read_text(encoding="utf-8"))["policy_id"],
            "policy_version":json.loads((ROOT/"data/rule_manifest.json").read_text(encoding="utf-8"))["policy_version"]}


@app.post("/conversations")
def conversations(body: ConversationInput,owner=Depends(local_identity)):
    return store.conversation(owner,body.conversation_id)


@app.get("/orders")
def orders(owner=Depends(local_identity)):
    return store.orders(owner)


@app.get("/orders/{order_id}")
def order(order_id:int,owner=Depends(local_identity)):
    return store.order(owner,order_id)


@app.get("/orders/{order_id}/eligibility")
def eligibility(order_id:int,owner=Depends(local_identity)):
    return store.eligibility(owner,order_id)


@app.post("/refunds/prepare")
def prepare(body:PrepareInput,owner=Depends(local_identity)):
    require_refund_writes()
    def action():
        store.conversation(owner,body.conversation_id)
        order=store.order(owner,body.order_id)
        try:
            evidence=search_policy(f"申请整笔退款，商品类别{order['category']}。提供订单归属、退款期限、商品损坏、标签、通电和核实缺陷例外、金额路径及重复申请和审批条件。",
                                   category=order["category"],max_context_tokens=12000)
        except PolicyUnavailable as exc:raise HTTPException(503,str(exc)) from exc
        return store.prepare(owner,body.conversation_id,body.order_id,evidence)
    return refund_action("prepare",body,owner,action)


@app.post("/refunds/confirm")
def confirm(body:ConsentInput,owner=Depends(local_identity)):
    require_refund_writes()
    return refund_action("confirm",body,owner,lambda:store.confirm(owner,body.conversation_id,body.confirmation_id,body.order_id,body.amount_cents))


@app.post("/refunds",status_code=202)
def submit(body:SubmitInput,owner=Depends(local_identity)):
    require_refund_writes()
    return refund_action("submit",body,owner,lambda:store.submit(owner,body.conversation_id,body.order_id,body.confirmation_id,body.idempotency_key,body.reason))


def refund_action(route,body,owner,callback):
    ledger=TaskLedger(store)
    ctx=ledger.api_task(owner,body.conversation_id,body.order_id,route,confirmation_id=getattr(body,"confirmation_id",None))
    token=accounting_context.set(ctx);attempt=Attempt("user_"+route,"control")
    try:
        value=callback();attempt.finish()
        saved=ledger.db.task(owner,ctx["task_id"])["data"]
        response={"order":{"order_id":body.order_id},"intent":{"kind":"task","topic":"refund_prepare"},"task_plan":saved.get("plan",[])}
        if route=="prepare":
            turn=Turn(owner,body.conversation_id,intent=Intent(kind="task",topic="refund_prepare",score=1,order_id=body.order_id),plan=make_plan(Intent(kind="task",topic="refund_prepare",score=1,order_id=body.order_id),"申请退款"),prepared_confirmation=value,validation={"accepted":True},outcome="awaiting_confirmation")
            response.update(confirmation=value,task_plan=turn.plan,task_progress=finish_plan(turn),outcome="awaiting_confirmation")
        else:
            response["confirmation"]={"confirmation_id":body.confirmation_id}
            if route=="submit":response["request"]=value
        detail=ledger.finish(ctx,response)
        return {**value,"task_execution":{k:detail[k] for k in ("task_id","status","pending","usage")}}
    except Exception as exc:
        attempt.finish(status="failed",error_code=getattr(exc,"code",type(exc).__name__))
        ledger.db.finish_turn(ctx["trace_id"],status="failed",error_code=getattr(exc,"code",type(exc).__name__))
        ledger.db.update_task(owner,ctx["task_id"],"waiting_retry",error_code=getattr(exc,"code",type(exc).__name__))
        raise
    finally:accounting_context.reset(token)


@app.get("/refunds")
def requests(owner=Depends(local_identity)):
    return store.requests(owner)


@app.get("/refunds/{request_id}")
def request_status(request_id:str,owner=Depends(local_identity)):
    return store.request(owner,request_id)


@app.get("/orders/{order_id}/service-options")
def order_service_options(order_id:int,owner=Depends(local_identity)):
    return service_options(store,owner,order_id)


@app.post("/conversations/{conversation_id}/order")
def select_order(conversation_id:str,body:SelectOrder,owner=Depends(local_identity)):
    store.conversation(owner,conversation_id)
    store.set_context(owner,conversation_id)
    store.order(owner,body.order_id)
    store.set_context(owner,conversation_id,body.order_id)
    return {"selected_order_id":body.order_id}


@app.get("/policy/library")
def customer_policy(owner=Depends(local_identity)):
    try:return policy_library()
    except PolicyUnavailable as exc:raise HTTPException(503,str(exc)) from exc


@app.get("/service-catalog")
def service_catalog(owner=Depends(local_identity)):
    from .support import CATEGORIES
    return {"categories":CATEGORIES,"automatic":["订单查询","退款政策咨询","退款资格核对","退款申请与进度"],
            "staff_consultation":["订单信息核实","换货咨询","维修咨询","物流问题咨询","投诉建议"],
            "availability":"自动咨询在服务运行时可随时使用；人工咨询以留言工单接续，不承诺即时在线。",
            "scope":"当前正式政策仅覆盖整笔商品金额的模拟退款。换货、维修和物流问题支持人工咨询，尚未接通实际执行系统。"}


@app.get("/tickets")
def customer_tickets(owner=Depends(local_identity)):
    return SupportStore(store).list(owner)


@app.post("/tickets",status_code=201)
def create_ticket(body:TicketCreate,owner=Depends(local_identity)):
    require_refund_writes()
    if not body.explicit_confirm:raise BusinessError("explicit_ticket_confirmation_required",422)
    return SupportStore(store).create(owner,**body.model_dump(exclude={"explicit_confirm"}))


@app.get("/tickets/{ticket_id}")
def customer_ticket(ticket_id:str,owner=Depends(local_identity)):
    return SupportStore(store).detail(ticket_id,owner)


@app.post("/tickets/{ticket_id}/messages")
def customer_ticket_message(ticket_id:str,body:TicketMessage,owner=Depends(local_identity)):
    require_refund_writes()
    return SupportStore(store).message(ticket_id,actor_id=owner,owner=owner,body=body.body,nonce=body.nonce)


@app.post("/tickets/{ticket_id}/close")
def close_ticket(ticket_id:str,owner=Depends(local_identity)):
    require_refund_writes()
    return SupportStore(store).close(owner,ticket_id)


@app.get("/notifications")
def customer_notifications(owner=Depends(local_identity)):
    return SupportStore(store).notifications(owner)


@app.post("/notifications/read")
def mark_notification(body:ReadNotification,owner=Depends(local_identity)):
    return SupportStore(store).mark_read(owner,body.notification_id)


def _ai_chat_workflow(body:ChatSchema,owner):
    reference=store.conversation(owner,body.conversation_id)
    with locks_guard:
        lock=conversation_locks.setdefault(body.conversation_id,threading.RLock())
    with lock:
        if "selected_order_id" in body.model_fields_set:
            store.set_context(owner,body.conversation_id)
            if body.selected_order_id is not None:
                store.order(owner,body.selected_order_id)
                store.set_context(owner,body.conversation_id,body.selected_order_id)
        reference=store.conversation(owner,body.conversation_id)
        turn=Turn(owner,body.conversation_id)
        token=turn_context.set(turn)
        config={"configurable":{"thread_id":owner+":"+body.conversation_id},"recursion_limit":20}
        try:
            # Every free-text request reaches the same intent node. Ownership
            # and missing-reference checks follow the resolved semantic target;
            # legacy keyword shortcuts must not bypass the review gate.
            result=app.state.agent.invoke({"messages":[HumanMessage(body.message)]},config=config)
            last=result["messages"][-1]
            content=last.content if isinstance(last,AIMessage) and last.content else "本轮未生成答复，请查看已保存的订单或申请。"
            raw_candidate=str(content)
            if turn.policy_error:
                content="政策服务不可用或证据校验失败，当前无法取得可靠政策依据。订单和已有申请仍可查询。"
            elif turn.evidence is not None:
                cited=set(re.findall(r"\[(POL-\d{3})\]",str(content)))
                allowed={d["clause_id"] for d in turn.evidence["results"]}
                if not turn.evidence.get("answerable") or not turn.evidence.get("evidence_complete"):
                    content="当前演示政策没有足够的适用证据，无法据此给出确定结论。"
                elif not cited or not cited<=allowed:
                    content="本轮回答未通过政策引用校验，请核对页面中的原文证据后再继续。"
            elif turn.service_error:
                content="服务资料暂不可用或版本校验失败，可稍后重试或转人工核实。"
            elif turn.service_evidence is not None:
                cited=set(re.findall(r"\[((?:SVC|CAT)-\d{3})\]",str(content)))
                allowed={d["clause_id"] for d in turn.service_evidence["results"]}
                if not turn.service_evidence.get("answerable") or not cited or not cited<=allowed:
                    content="本轮服务资料或引用不足，不能给出确定结论，可以转人工核实。"
            persisted=turn.created_request or turn.queried_request
            if persisted:
                persisted=store.request(owner,persisted["request_id"])
                labels={"accepted":"已受理","pending_approval":"待审批","approved":"已获准继续处理","processing":"处理中","completed":"模拟结果已保存，无真实资金转移","rejected":"已拒绝","expired":"已过期","failed":"处理异常，需核查"}
                content="订单 #"+str(persisted["order_id"])+" 的售后进度："+labels.get(persisted["status"],persisted["status"])+"。您可以打开售后进度查看详情。"
            elif not turn.direct_response and turn.evidence is None and turn.service_evidence is None and not turn.policy_error and not turn.eligibility_result and re.search(r"政策|条款|规定|通电|缺陷|退款期限|退款条件|能.*退|可以.*退|refund policy|can.*refund",body.message,re.I):
                content="本轮尚未取得可核验的政策证据，当前无法给出确定政策结论，请重新查询政策。"
            if not turn.direct_response and turn.prepared_confirmation:
                p=turn.prepared_confirmation
                content="已核对订单 #"+str(p["order"]["order_id"])+"，整笔退款金额为"+format(p["amount_cents"]/100,".2f")+"元。请在页面核对订单和金额并明确确认；目前尚未提交退款。"
                content+="提交后须由客服人工审批。"+("该订单必要信息尚未核实，提交的是待核实申请，不代表资格通过。" if p.get("verification_required") else "")
                if turn.evidence:content+=" "+ " ".join("["+d["clause_id"]+"]" for d in turn.evidence["results"][:3])
                turn.outcome="awaiting_confirmation"
            elif not turn.direct_response and turn.eligibility_result and not persisted:
                q=turn.eligibility_result
                from .customer_service import REASONS,MISSING
                label={"eligible":"当前符合本版退款资格，仍需核对并明确确认后申请","ineligible":"当前不符合本版退款条件","need_more_info":"需要先补充或核实必要信息"}[q["decision"]]
                details=[REASONS.get(c,c) for c in q["reason_codes"]]+[MISSING.get(c,c) for c in q["missing_fields"]]
                content=label+("："+ "；".join(details) if details else "。")
                if turn.evidence:content+=" "+" ".join("["+d["clause_id"]+"]" for d in turn.evidence["results"] if d["clause_id"] in q["clause_ids"])
                if q["decision"]=="need_more_info":turn.outcome="clarification"
            if turn.intent:
                if turn.direct_response:
                    turn.validation={"accepted":True,"score":1.0,"score_type":"deterministic_clarification_or_refusal","reasons":[]}
                else:
                    turn.validation=check_answer(str(content),intent=turn.intent,evidence=turn.evidence,service=turn.service_evidence,order=turn.queried_order,request=persisted,calculation=turn.calculation,web=turn.web)
                    docs=[*(turn.evidence or {}).get("results",[]),*(turn.service_evidence or {}).get("results",[])]
                    original_check=check_answer(raw_candidate,intent=turn.intent,evidence=turn.evidence,service=turn.service_evidence,order=turn.queried_order,request=persisted,calculation=turn.calculation,web=turn.web)
                    citation_only=set(original_check["reasons"])<={"missing_current_citation","citation_not_in_current_evidence"}
                    if not turn.validation["accepted"] and citation_only and docs and turn.rounds<get_settings().max_model_rounds and not (turn.policy_error or turn.service_error):
                        event("validate.repair","started",reason_codes=original_check["reasons"])
                        fixed=invoke_model("citation_repair",lambda:app.state.repair_answer(body.message,raw_candidate,docs))
                        candidate=str(fixed.content or "")
                        checked=check_answer(candidate,intent=turn.intent,evidence=turn.evidence,service=turn.service_evidence,order=turn.queried_order,request=persisted,calculation=turn.calculation,web=turn.web)
                        event("validate.repair","ok" if checked["accepted"] else "rejected",reason_codes=checked["reasons"])
                        turn.validation=checked
                        if checked["accepted"]:content=candidate
                    if not turn.validation["accepted"]:
                        content="当前没有足够且可核验的依据，无法给出确定结论。可补充具体问题或转接人工客服核实；不会据此直接办理退款。"
                        if turn.policy_error:content="政策服务不可用或证据校验失败，当前无法取得可靠政策依据。订单和已有申请仍可查询。"
                        elif turn.service_error:content="服务资料暂不可用或版本校验失败，可稍后重试或转人工核实。"
                        turn.outcome="refused"
                event("validate", "ok" if turn.validation["accepted"] else "rejected", **turn.validation)
                progress=finish_plan(turn,persisted)
                if progress["status"]=="refused" and progress.get("reason_codes")==["unauthorized_tool_attempt"]:
                    turn.outcome="refused";content="本轮工具请求未通过权限或安全检查，不能据此办理业务。请重新说明本人订单或咨询需求。"
                if not progress["consistent"]:
                    turn.outcome="incomplete"
                    content="本轮必要查询尚未全部完成，暂不能认定任务成功。请重试或联系人工；已保存的申请仍可查询。"
                    turn.validation={"accepted":False,"score":0.0,"reasons":progress["reason_codes"]}
                event("plan.finish", "ok" if progress["consistent"] else "rejected",task_status=progress["status"],pending_actions=[p["action"] for p in progress["pending"]])
                task=TaskStore(store).load(owner,body.conversation_id)
                task.update(intent=turn.intent.model_dump(),plan=turn.plan,phase=turn.outcome)
                TaskStore(store).save(owner,body.conversation_id,task)
            if isinstance(last,AIMessage) and last.id and content!=last.content:
                app.state.agent.update_state(config,{"messages":[last.model_copy(update={"content":content})]})
            return {"conversation_id":body.conversation_id,"messages":[{"isUser":False,"content":content}],
                    "order":turn.queried_order,
                    "request":persisted,"confirmation":turn.prepared_confirmation,
                    "eligibility":turn.eligibility_result,
                    "policy_evidence":turn.evidence,
                    "service_evidence":turn.service_evidence,
                    "tool_calls":turn.calls,"model_rounds":turn.rounds,
                    "write_calls":turn.writes,"input_length_estimate":turn.input_characters,
                    "actual_model_usage":turn_usage(turn),
                    "routing_error":turn.intent_error,
                    "response_source":"verified_service_guide" if turn.intent and turn.intent.kind=="human_handoff" else "agent",
                    "support_action":({**(service_guide(body.message) or {"category":"other","title":"人工咨询","content":content}),"order_id":turn.intent.order_id} if turn.intent and turn.intent.kind=="human_handoff" and not turn.intent_error and turn.outcome!="refused" else None),
                    "intent":turn.intent.model_dump() if turn.intent else None,"task_plan":turn.plan,"task_progress":progress if turn.intent else None,"outcome":turn.outcome,"answer_validation":turn.validation,
                    "length_estimation":"Unicode characters plus serialized tool calls"}
        except Exception as exc:
            trace=current_trace.get()
            if trace:trace.exception("turn.exception",exc)
            code="model_failure" if isinstance(exc,ModelFailure) else ("context_budget_insufficient" if isinstance(exc,ValueError) else "tool_or_checkpoint_failure")
            return JSONResponse({"error":code,"conversation_id":body.conversation_id,
                                 "request":turn.created_request,"message":"本轮回答失败，业务记录仍可通过订单/申请接口查询。",
                                 "intent":turn.intent.model_dump() if turn.intent else None,"task_plan":turn.plan,"task_progress":{"consistent":False,"status":"waiting_retry","pending":[s for s in turn.plan if s["status"]!="completed"],"reason_codes":[code]},"actual_model_usage":turn_usage(turn),"model_rounds":turn.rounds},status_code=503)
        finally:
            turn_context.reset(token)


def chat_lock(owner,cid):
    store.conversation(owner,cid)
    with locks_guard:return conversation_locks.setdefault(cid,threading.RLock())


def ensure_chat(owner,cid):
    chats=ServiceChat(store)
    if not chats.initialized(owner,cid):
        snapshot=app.state.agent.get_state({"configurable":{"thread_id":owner+":"+cid}})
        chats.ensure(owner,cid,snapshot.values.get("messages",[]))
    return chats


@app.get("/conversations/{conversation_id}/timeline")
def chat_timeline(conversation_id:str,after:int=0,owner=Depends(local_identity)):
    if after<0:raise HTTPException(422,"Invalid cursor")
    with chat_lock(owner,conversation_id):return ensure_chat(owner,conversation_id).timeline(owner,conversation_id,after)


@app.post("/conversations/{conversation_id}/handoff")
def human_handoff(conversation_id:str,body:HandoffInput,owner=Depends(local_identity)):
    require_refund_writes()
    with chat_lock(owner,conversation_id):
        chats=ensure_chat(owner,conversation_id)
        chats.handoff(owner,conversation_id,category=body.category,order_id=body.order_id)
        timeline=chats.timeline(owner,conversation_id)
        ledger=TaskLedger(store);ctx=ledger.begin(owner,conversation_id,Intent(kind="human_handoff",topic="service",score=1),uuid.uuid4().hex,uuid.uuid4().hex)
        token=accounting_context.set(ctx)
        try:
            Attempt("human_handoff","human").finish()
            ledger.finish(ctx,{"chat_mode":"human","ticket_id":timeline.get("ticket_id")})
        finally:accounting_context.reset(token)
        return timeline


@app.post("/conversations/{conversation_id}/end-human")
def end_human(conversation_id:str,owner=Depends(local_identity)):
    require_refund_writes()
    with chat_lock(owner,conversation_id):
        chats=ensure_chat(owner,conversation_id);chats.end(owner,conversation_id)
        return chats.timeline(owner,conversation_id)


@app.post("/tickets/{ticket_id}/open-chat")
def open_ticket_chat(ticket_id:str,owner=Depends(local_identity)):
    chats=ServiceChat(store);cid=chats.locate(owner,ticket_id)
    with chat_lock(owner,cid):
        chats=ensure_chat(owner,cid)
        chats.handoff(owner,cid,existing_ticket=ticket_id)
        return {"conversation_id":cid}


@app.post("/chat")
def chat_workflow(body:ChatSchema,owner=Depends(local_identity)):
    trace=Trace(owner,body.conversation_id);trace_token=current_trace.set(trace);outcome="error"
    ledger=TaskLedger(store);accounting_token=None;account=None
    trace.emit("turn.started","started",input_length=len(body.message))
    assets={"config_sha256":diagnostics()["sha256"],"prompts":registry().snapshot(),"model_config_sha256":getattr(app.state,"model_config_sha256",None),"tool_schema_sha256":getattr(app.state,"tool_schema_sha256",None)}
    trace.emit("runtime.assets",**assets)
    try:
        with chat_lock(owner,body.conversation_id):
            chats=ensure_chat(owner,body.conversation_id)
            nonce=body.client_message_id or uuid.uuid4().hex
            payload={"message":body.message,"selected_order_id":body.selected_order_id}
            cached=chats.cached(owner,body.conversation_id,nonce,payload)
            if cached:
                trace.emit("idempotency.replay",original_trace_id=cached[0].get("trace_id"))
                ledger.db.replay(cached[0].get("trace_id"))
                value={**cached[0],"replay_trace_id":trace.trace_id};outcome="replayed"
                value["incremental_usage"]={"model_attempts":0,"tool_attempts":0,"total_tokens":0,"usage_state":"not_applicable","reason":"idempotent_replay_no_new_calls"}
                if cached[0].get("task_execution",{}).get("task_id"):
                    latest=ledger.detail(owner,cached[0]["task_execution"]["task_id"])
                    value["current_task_execution"]={k:latest[k] for k in ("task_id","status","pending","usage")}
                return JSONResponse(value,status_code=cached[1])
            intent=Intent(kind="human_handoff",topic="service",score=1) if chats.state(owner,body.conversation_id)["mode"]=="human" else classify(body.message,TaskStore(store).load(owner,body.conversation_id))
            account=ledger.begin(owner,body.conversation_id,intent,trace.trace_id,nonce,get_settings().generation_mode)
            accounting_token=accounting_context.set(account)
            trace.emit("task.bound",task_id=account["task_id"])
            if chats.state(owner,body.conversation_id)["mode"]=="human":
                require_refund_writes()
                chats.send(owner,body.conversation_id,body.message,nonce)
                trace.emit("human.message_saved");outcome="human_chat"
                result={"conversation_id":body.conversation_id,"chat_mode":"human","messages":[],"request":None,"tool_calls":0,"model_rounds":0,"write_calls":0,"response_source":"human_chat","trace_id":trace.trace_id}
                result["ticket_id"]=chats.state(owner,body.conversation_id).get("ticket_id")
                Attempt("customer_human_message","human").finish()
                detail=ledger.finish(account,result)
                result["task_execution"]={k:detail[k] for k in ("task_id","status","pending","usage")}
                chats.finish(owner,body.conversation_id,nonce,payload,result)
                return result
            # Preflight is logged even for existing deterministic shortcut routes.
            trace.emit("intent.preflight",kind=intent.kind,topic=intent.topic,score=intent.score)
            result=_ai_chat_workflow(body,owner)
            status=result.status_code if isinstance(result,JSONResponse) else 200
            value=json.loads(result.body) if isinstance(result,JSONResponse) else result
            if not value.get("intent"):value["intent"]=intent.model_dump()
            detail=ledger.finish(account,value,status)
            value["task_execution"]={**{k:detail[k] for k in ("task_id","status","pending","usage")},"turn_usage":summarize(ledger.db.calls(account["task_id"],trace.trace_id)),"calls":ledger.db.calls(account["task_id"],trace.trace_id)}
            outcome=value.get("outcome") or value.get("response_source") or ("error" if status>=400 else "answered")
            trace.emit("turn.result","error" if status>=400 else "ok",outcome=outcome,http_status=status)
            value.update(chat_mode="ai",trace_id=trace.trace_id,diagnostics=trace.public(),runtime_assets=assets)
            chats.finish(owner,body.conversation_id,nonce,payload,value,status,ai=True)
            return JSONResponse(value,status_code=status)
    except Exception as exc:
        trace.exception("turn.exception",exc)
        if account:
            ledger.db.finish_turn(trace.trace_id,status="failed",outcome="waiting_retry",error_code=type(exc).__name__)
            ledger.db.update_task(owner,account["task_id"],"waiting_retry",error_code=type(exc).__name__)
        raise
    finally:
        trace.emit("turn.complete","error" if outcome=="error" else "ok",outcome=outcome)
        current_trace.reset(trace_token)
        if accounting_token is not None:accounting_context.reset(accounting_token)


@app.get("/tasks")
def task_list(owner=Depends(local_identity)):
    return [{k:t[k] for k in ("task_id","goal","status","order_id","request_id","pending","usage","created_at","updated_at")} for t in TaskLedger(store).list(owner)]


@app.get("/tasks/{task_id}")
def task_detail(task_id:str,owner=Depends(local_identity)):
    return TaskLedger(store).detail(owner,task_id)


@app.get("/history")
def history(conversation_id:str,owner=Depends(local_identity)):
    store.conversation(owner,conversation_id)
    snapshot=app.state.agent.get_state({"configurable":{"thread_id":owner+":"+conversation_id}})
    messages=snapshot.values.get("messages",[])
    return {"conversation_id":conversation_id,"message_count":len(messages),
            "history":[m.model_dump(mode="json") for m in messages]}


@app.delete("/history")
def clear_history(conversation_id:str,owner=Depends(local_identity)):
    with chat_lock(owner,conversation_id):
        ensure_chat(owner,conversation_id).clear(owner,conversation_id)
        app.state.agent.checkpointer.delete_thread(owner+":"+conversation_id)
        store.set_context(owner,conversation_id)
        TaskStore(store).clear(owner,conversation_id)
    return {"cleared":True,"conversation_id":conversation_id}


@app.post("/reset")
def disabled_reset():
    raise HTTPException(410,"Business reset is disabled; DELETE /history clears only owned conversation")


@app.post("/crash")
def disabled_crash():
    raise HTTPException(410,"Crash injection is available only in isolated recovery test processes")


@app.get("/")
def frontend():
    return HTMLResponse((PAGE_DIR/"customer.html").read_text(encoding="utf-8"))


from .attachment_api import customer_routes
customer_routes(app,lambda:store,local_identity,require_refund_writes)

if __name__=="__main__":
    uvicorn.run(app,host="127.0.0.1",port=port)
