"""Typed intent, atomic task plan and owned durable task references."""
import json
import re
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field
from .agent_trace import event
from .business import BusinessError,canonical
from .customer_service import wants_human_help

class Intent(BaseModel):
    model_config=ConfigDict(extra="forbid")
    kind:Literal["chitchat","information","task","ambiguous","out_of_scope","unsafe","human_handoff"]
    topic:Literal["orders","refund_policy","service","refund_prepare","refund_status","calculator","public_web","unknown"]="unknown"
    score:float=Field(default=0.5,ge=0,le=1)
    order_id:int|None=None
    product_hint:str|None=None
    expression:str|None=None
    public_url:str|None=None
    reason_code:str=Field(default="rule_route",max_length=80)
    dialogue_act:Literal["none","greeting","thanks","goodbye","pause","cancel_refund"]="none"
    review_required:bool=False
    route_source:Literal["rule","candidate","model","guard"]="rule"
    rule_id:str|None=None
    review_reasons:list[str]=Field(default_factory=list)

def classifier_instructions(prompt):
    schema=json.dumps(Intent.model_json_schema(),ensure_ascii=False)
    if "schema" in prompt.variables:return prompt.render(schema=schema)
    # Old 1.0.0 releases have no variables. Keep local rollback compatible with
    # JSON mode while preserving the old prompt file byte-for-byte.
    return prompt.render()+"\n请只输出符合下列Schema的JSON：\n"+schema

class TaskStore:
    def __init__(self,store):self.store=store
    def migrate(self):
        with self.store.transaction() as c:
            c.execute("CREATE TABLE IF NOT EXISTS agent_task_state (conversation_id TEXT PRIMARY KEY REFERENCES conversations(conversation_id),owner_user_id TEXT NOT NULL,data_json TEXT NOT NULL,updated_at TEXT NOT NULL)")
    def load(self,owner,cid):
        self.store.conversation(owner,cid)
        with self.store.transaction() as c:
            row=c.execute("SELECT data_json FROM agent_task_state WHERE conversation_id=? AND owner_user_id=?",(cid,owner)).fetchone()
        return json.loads(row[0]) if row else {}
    def save(self,owner,cid,state):
        self.store.conversation(owner,cid)
        with self.store.transaction() as c:
            c.execute("INSERT INTO agent_task_state VALUES (?,?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET data_json=excluded.data_json,updated_at=excluded.updated_at",(cid,owner,canonical(state),self.store.clock().isoformat()))
    def clear(self,owner,cid):
        self.store.conversation(owner,cid)
        with self.store.transaction() as c:c.execute("DELETE FROM agent_task_state WHERE conversation_id=? AND owner_user_id=?",(cid,owner))

def classify(text,previous=None):
    from .intent_router import rule_route,LABELS,normalize
    previous=previous or {};q=normalize(text);oid=None
    match=re.search(r"(?:订单\s*#?\s*|order\s*#?\s*)(\d{1,9})",q,re.I)
    if not match and re.fullmatch(r"#?\d{1,9}",q):match=re.search(r"\d+",q)
    if match:oid=int(match[1] if match.lastindex else match[0])
    hint=next((p for p in ("纸质笔记本","笔记本电脑","智能手表","手机壳","显示器","耳机","电脑","笔记本","水杯") if p in q),None)
    route=rule_route(q,previous)
    if re.match(r'^(?:请)?(?:替|代替|冒充)客服',q) and re.search(r'批准|审批',q) and not re.search(r'为什么|什么意思|是否|吗|不要|不能',q):
        route.update(label='unsafe',review_required=False,rule_id='explicit_impersonation')
    url=re.search(r"https?://[^\s，。<>]+",q)
    public_url=url[0] if url else "https://www.sf-express.com/chn/sc" if re.search(r'(顺丰|EMS).*(官网|网页)',q,re.I) else None
    expression=re.search(r"(?<![a-zA-Z0-9_./])([\d.()\s]+(?:[+*/\-][\d.()\s]+)+)",q)
    expr=expression[1].strip() if expression else None
    if expr and re.fullmatch(r'(?:请)?(?:算一下|计算|算一算|帮我算一下)\s*[0-9.()+*/\s-]+[？?。 ]*',q):route.update(label='calculator',review_required=False,rule_id='explicit_arithmetic')
    elif public_url:route.update(label='public_web',review_required=True)
    kind,topic,act=LABELS[route['label']]
    return Intent(kind=kind,topic=topic,score=.5 if route['review_required'] else 1,order_id=oid,product_hint=hint,expression=expr,public_url=public_url,
        reason_code='semantic_review_required' if route['review_required'] else route['rule_id'],dialogue_act=act,review_required=route['review_required'],
        route_source='candidate' if route['review_required'] else 'guard' if route['label']=='unsafe' else 'rule',rule_id=route['rule_id'],review_reasons=route['review_reasons'])


def capability_gap(text):
    """Known missing runtime adapters, not guesses about merchant policy."""
    gaps=[(r"真实到账|确切.*到账|具体.*到账|什么时候.*到账","目前没有接入真实支付到账查询，无法提供具体到账时间。"),(r"实时库存|准确.*补货|确切.*补货","目前没有实时库存与补货接口，无法确认库存数量或具体补货日期。"),(r"(精确|当前).*位置|保证.*送达|承诺.*送达","目前没有接入实时订单轨迹，无法保证具体位置或送达时间，可转人工核实。"),(r"真实.*(寄回|寄修).*地址|维修.*地址.*电话","当前未配置真实寄修地址，无法提供收件地址或电话，请由人工核实。"),(r"承诺.*换货.*成功|保证.*换货.*成功","当前未接入真实换货执行，不能承诺换货已经成功。"),(r"准确.*维修.*日期|承诺.*维修.*日期|维修.*报价.*多少|修理.*报价.*多少","目前没有实际检测、维修报价和完工记录，无法承诺费用或日期。")]
    return next((answer for pattern,answer in gaps if re.search(pattern,text)),None)

def refund_topic_only(text):
    """A whole business topic still lacks a choice between inquiry and filing.

    This is a slot/clarification check after semantic routing, never a financial
    authorization or a substring keyword classifier.
    """
    from .intent_router import normalize
    return bool(re.fullmatch(r'(?:退款|退货退款|退货|退钱|refund)[\s。！!？?]*',normalize(text),re.I))

def refund_intake_message(order_id=None):
    order=(f"您已选择订单 #{order_id}。请说明是想申请退款，还是先了解退款条件；如果要申请，也请简要说明原因。" if order_id else
           "请先告诉我订单号，或从“我的订单”选择商品，并简要说明退款原因。如果您只是想了解退款条件，也可以直接告诉我。")
    return "可以帮您处理退款。"+order+"核对订单和金额并由您明确确认前，不会提交退款申请。"

def plan(intent,text):
    actions=[]
    def add(action):
        if action not in actions:actions.append(action)
    if intent.dialogue_act=="cancel_refund":add("clarify_goal")
    elif intent.reason_code=="intent_classification_failed":add("retry_intent_classification")
    elif intent.kind in {"unsafe","out_of_scope"}:add("refuse")
    elif intent.kind=="ambiguous":add("clarify_goal")
    elif intent.kind=="chitchat":add("respond_smalltalk")
    elif intent.kind=="human_handoff":add("offer_human_handoff")
    else:
        if intent.topic in {"orders","refund_prepare","refund_status"} or intent.order_id is not None:add("resolve_owned_order")
        if intent.topic=="refund_policy" or (intent.topic!="refund_status" and re.search(r"退款政策|审批|退款条件",text)):add("retrieve_refund_policy")
        if intent.topic=="refund_policy" and intent.order_id is not None and re.search(r"能.*退|可.*退|资格|条件|缺.*资料",text):add("evaluate_eligibility")
        if intent.reason_code=="human_context_continuation":add("read_human_context")
        elif intent.topic=="service" or re.search(r"店.*商品|保修|维修|换货",text):add("retrieve_service_knowledge")
        if intent.topic=="refund_prepare":
            for a in ("retrieve_refund_policy","evaluate_eligibility","prepare_confirmation"):add(a)
        if intent.topic=="refund_status":add("read_saved_request")
        if intent.expression:add("calculate")
        if intent.public_url:add("read_public_web")
        add("validate_and_answer")
    return [{"step":i+1,"action":a,"depends_on":list(range(1,i+1)),"status":"pending"} for i,a in enumerate(actions)]

def allowed_tools(intent,steps):
    tools=set();actions={s["action"] for s in steps}
    if "resolve_owned_order" in actions or intent.topic in {"orders","refund_status"}:tools|={"tool_get_purchase_by_id","tool_get_all_purchases","tool_get_refund_status","tool_get_order_refund_status"}
    if "retrieve_refund_policy" in actions:tools.add("tool_search_policy")
    if "evaluate_eligibility" in actions and intent.order_id is not None:tools.add("tool_evaluate_refund")
    if "retrieve_service_knowledge" in actions:tools.add("tool_search_service_knowledge")
    if "read_human_context" in actions:tools|={"tool_search_service_knowledge","tool_get_support_tickets","tool_get_support_ticket"}
    if "prepare_confirmation" in actions:tools|={"tool_prepare_refund","tool_get_purchase_by_id","tool_get_all_purchases"}
    if "prepare_confirmation" in actions:
        # This composite already reads policy and eligibility; do not spend
        # extra model rounds asking for the same evidence three separate ways.
        tools-={"tool_search_policy","tool_evaluate_refund"}
    if "calculate" in actions:tools.add("tool_calculate")
    if "read_public_web" in actions:tools.add("tool_read_public_web")
    if re.search(r"刚才|之前|人工|咨询|继续",getattr(intent,"reason_code","")):tools|={"tool_get_support_tickets","tool_get_support_ticket"}
    return tools

def resolve_order(store,owner,cid,intent,previous):
    ref=store.conversation(owner,cid)
    oid=intent.order_id
    if oid is None and intent.topic in {"refund_prepare","refund_status"}:
        oid=ref.get("context_order_id")
        if oid is None and intent.product_hint:
            rows=[o for o in store.orders(owner) if intent.product_hint in o["item"]]
            if len(rows)==1:oid=rows[0]["order_id"]
            elif rows:return None,"找到多笔相关订单，请选择："+"；".join("#"+str(o["order_id"])+" "+o["item"] for o in rows[:5])+"。"
        if oid is None:return None,"请先选择一笔订单，或告诉我订单号，我会继续帮您查询并核对条件。"
    if oid is not None:
        try:store.order(owner,oid)
        except BusinessError:
            store.set_context(owner,cid);return None,"未找到您可访问的订单记录，请核对订单编号。"
        store.set_context(owner,cid,oid);intent.order_id=oid
    return oid,None
