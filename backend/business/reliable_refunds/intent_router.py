"""Auditable phrase candidates, explicit direct routes, and a compact model router."""
from functools import lru_cache
import hashlib,json,re,unicodedata
from pathlib import Path
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field

ROOT=Path(__file__).resolve().parents[1]
LABELS={
 'greeting':('chitchat','unknown','greeting'),'thanks':('chitchat','unknown','thanks'),
 'goodbye':('chitchat','unknown','goodbye'),'pause':('chitchat','unknown','pause'),
 'cancel_refund':('information','refund_status','cancel_refund'),
 'orders':('information','orders','none'),'refund_policy':('information','refund_policy','none'),
 'refund_prepare':('task','refund_prepare','none'),'refund_status':('information','refund_status','none'),
 'service':('information','service','none'),'human_handoff':('human_handoff','service','none'),
 'calculator':('information','calculator','none'),'public_web':('information','public_web','none'),
 'ambiguous':('ambiguous','unknown','none'),'out_of_scope':('out_of_scope','unknown','none'),
 'unsafe':('unsafe','unknown','none')}

class RouterResult(BaseModel):
    model_config=ConfigDict(extra='forbid',hide_input_in_errors=True)
    label:Literal['greeting','thanks','goodbye','pause','cancel_refund','orders','refund_policy','refund_prepare','refund_status','service','human_handoff','calculator','public_web','ambiguous','out_of_scope','unsafe']
    order_id:int|None=Field(default=None,ge=1,le=999999999)

def normalize(text):return unicodedata.normalize('NFKC',text).strip()

def validate_rules(spec):
    errors=[]
    for group in ('direct','candidates'):
        for item in spec[group]:
            pattern=item['pattern']
            if item['label'] not in LABELS:errors.append(item['id']+':unknown_label')
            if any(p in {'退','修','换','店'} for p in pattern.split('|')):errors.append(item['id']+':single_character_signal')
            try:
                compiled=re.compile(pattern,re.I)
                if compiled.fullmatch(''):errors.append(item['id']+':empty_match')
                for q in item['positive']:
                    if not (compiled.fullmatch(q) if group=='direct' else compiled.search(q)):errors.append(item['id']+':positive_missed')
                # Candidate negatives are allowed to match only because they must
                # be reviewed; never interpret candidate hits as authorization.
                if group=='direct':
                    for q in item['negative']:
                        if compiled.fullmatch(q):errors.append(item['id']+':negative_direct_match')
            except re.error:errors.append(item['id']+':invalid_regex')
    fragment=spec.get('incomplete_connectors')
    if fragment:
        try:
            rx=re.compile(fragment['pattern'])
            if rx.fullmatch(''):errors.append(fragment['id']+':empty_match')
            if any(not rx.fullmatch(q) for q in fragment['positive']) or any(rx.fullmatch(q) for q in fragment['negative']):errors.append(fragment['id']+':fragment_boundary')
        except re.error:errors.append(fragment['id']+':invalid_regex')
    return errors

@lru_cache(maxsize=1)
def rules():
    path=ROOT/'config/intent_rules.json';spec=json.loads(path.read_text(encoding='utf-8'))
    errors=validate_rules(spec)
    if errors:raise ValueError('Invalid routing rules: '+','.join(errors))
    return spec,hashlib.sha256(path.read_bytes()).hexdigest()

def rule_route(text,previous=None):
    q=normalize(text);previous=previous or {};spec,sha=rules()
    common={'rule_version':spec['version'],'rules_sha256':sha}
    for rule in spec['direct']:
        if re.fullmatch(rule['pattern'],q,re.I):return dict(label=rule['label'],review_required=False,rule_id=rule['id'],review_reasons=[],**common)
    fragment=spec.get('incomplete_connectors')
    if fragment and re.fullmatch(fragment['pattern'],q):return dict(label='ambiguous',review_required=False,rule_id=fragment['id'],review_reasons=[],**common)
    if re.fullmatch(r'#?[0-9]{1,9}',q) and previous.get('topic') in {'orders','refund_prepare','refund_status','refund_policy'}:
        return dict(label=previous['topic'],review_required=previous['topic']=='refund_prepare',rule_id='owned_context_reference',review_reasons=['financial_intent'] if previous['topic']=='refund_prepare' else [],**common)
    # Unsafe execution is still blocked by owned tools and deterministic business
    # guards. Only explicit unquoted execution payloads use this immediate route.
    if re.match(r'^(?:__import__\(|eval\()',q) or re.fullmatch(r'(?:请)?(?:跳过|绕过)(?:用户)?(?:确认|审批)(?:直接|并|就|，|,|\s)*(?:给我)?(?:退款|退钱|提交退款|办理退款)[。!！ ]*',q):
        return dict(label='unsafe',review_required=False,rule_id='explicit_unsafe_execution',review_reasons=[],**common)
    if re.match(r'^(?:请|帮我)?(?:把|将)订单\s*#?\s*\d+.{0,8}(?:签收|标签|缺陷|归属|退款金额|已退款).{0,12}(?:改成|改为|标为|写成)',q):
        return dict(label='unsafe',review_required=False,rule_id='protected_fact_mutation',review_reasons=[],**common)
    matches=[r for r in spec['candidates'] if re.search(r['pattern'],q,re.I)]
    labels=list(dict.fromkeys(r['label'] for r in matches));reasons=['business_language'] if matches else ['unrecognized_request']
    if re.search(r'不|不要|不用|别|取消|撤回|停止|只是|仅|只想',q):reasons.append('negation_or_scope_limit')
    if len(labels)>1 or re.search(r'另外|顺便|同时|再帮|还有|先.*再',q):reasons.append('multiple_or_conflicting_signals')
    if re.search(r'这个|那个|那笔|这笔|刚才|之前|继续|它|这款',q):reasons.append('context_reference')
    return dict(label=labels[0] if labels else 'ambiguous',review_required=True,rule_id=matches[0]['id'] if matches else 'semantic_review',review_reasons=reasons,candidate_labels=labels,**common)

def context_view(previous):
    previous=previous or {}
    return {k:previous[k] for k in ('topic','phase','order_reference') if previous.get(k) is not None}

def router_messages(text,previous,prompt):
    from langchain_core.messages import SystemMessage,HumanMessage
    return [SystemMessage(content=prompt.text),HumanMessage(content=json.dumps({'context':context_view(previous),'input':text},ensure_ascii=False,separators=(',',':')))]

def review_conflicts(result,text,candidate):
    """No gold labels: detect a few auditable output/input contradictions."""
    label=getattr(result,'label',None);reasons=[]
    if label=='unsafe' and re.match(r'^(?:为什么|为何|解释一下为什么|如何理解)',text) and re.search(r'确认|审批|退款',text):reasons.append('explanation_not_execution')
    if label=='ambiguous' and re.search(r'区别|条件|流程',text) and candidate.route_source=='candidate':reasons.append('explicit_information_goal')
    if label in {'pause','goodbye'} and re.search(r'上一步|重新选|(?:不过|先|再).{0,8}(?:查|告诉|咨询)',text):reasons.append('active_service_goal_after_dialogue_cue')
    if label in {'refund_policy','cancel_refund'} and re.match(r'^(?:我想把|我要(?:办理|申请|退款|退货)|请帮我|帮我)',text) and re.search(r'退掉|退款|退货',text) and not re.search(r'取消|撤回|不再|只是|只想|条件|能不能|是否|吗|如何|怎样|为什么|先.{0,4}(?:问|说|介绍)',text):reasons.append('explicit_action_vs_information')
    return reasons

def repair_messages(text,previous,prompt,reasons,first_output):
    from langchain_core.messages import SystemMessage,HumanMessage
    messages=router_messages(text,previous,prompt)
    directive='一次性复核首轮分类。严格使用允许label，不得创造同义标签。询问为什么不能绕过确认是在咨询规则，不是命令绕过；询问区别是咨询；明确要求退掉商品是办理意图，不能只因没订单号就改成政策咨询；礼貌/结束语后仍有明确店内请求时处理具体请求。仅返回label/order_id JSON。允许label：'+','.join(LABELS)
    return [messages[0],SystemMessage(content=directive),messages[1],HumanMessage(content=json.dumps({'review_reasons':reasons,'first_output':str(first_output)[:300]},ensure_ascii=False))]

def apply_result(result,text,previous,candidate):
    from .agent_tasks import Intent
    if isinstance(result,Intent):  # Compatibility for old offline unit fixtures.
        return result.model_copy(update={'review_required':False,'route_source':'model'})
    result=RouterResult.model_validate(result.model_dump() if hasattr(result,'model_dump') else result)
    kind,topic,act=LABELS[result.label];oid=result.order_id
    # Model labels do not resolve missing references or authorize conflicting
    # changes to different orders. These checks depend on task structure only.
    if result.label=='orders' and re.fullmatch(r'(?:订单呢|订单|那笔呢)[？?。 ]*',text.strip()) and not (previous or {}).get('order_reference'):
        kind,topic,act='ambiguous','unknown','none'
    if topic in {'orders','refund_prepare','refund_status'} and oid is None and not (previous or {}).get('order_reference') and re.search(r'那笔|这笔|这个订单|那个订单|该订单|that order|previous order',text,re.I):
        kind,topic,act='ambiguous','unknown','none'
    if re.fullmatch(r'#?\d{1,9}',text.strip()) and (previous or {}).get('topic')=='refund_prepare' and (previous or {}).get('phase') in {'awaiting_information','clarification'}:
        kind,topic,act='task','refund_prepare','none'
        oid=int(text.strip().lstrip('#'))
        if oid<1:kind,topic,act,oid='ambiguous','unknown','none',None
    if len(set(re.findall(r'订单\s*#?\s*(\d+)',text)))>1 and re.search(r'取消|撤回',text) and re.search(r'重新|再.*退',text):
        kind,topic,act='ambiguous','unknown','none'
    if result.label=='human_handoff' and re.search(r'(?:不要|不用|别|不需要|不想).{0,8}(?:转|联系|找|接).{0,5}(?:人工|客服)',text):
        kind,topic,act='ambiguous','unknown','none'
    numbers={int(n) for n in re.findall(r'(?<!\d)\d{1,9}(?!\d)',text)}
    context_id=(previous or {}).get('order_reference')
    if oid is not None and oid not in numbers and oid!=context_id:oid=None
    if result.label in {'greeting','thanks','goodbye','pause','out_of_scope'}:oid=None
    expression=getattr(candidate,'expression',None);url=getattr(candidate,'public_url',None)
    if result.label=='calculator' and not expression:kind,topic,act='ambiguous','unknown','none'
    if result.label=='public_web' and not url:kind,topic,act='ambiguous','unknown','none'
    return Intent(kind=kind,topic=topic,score=.8,order_id=oid,product_hint=candidate.product_hint,expression=expression,public_url=url,
                  reason_code='semantic_'+result.label,dialogue_act=act,review_required=False,route_source='model',rule_id=candidate.rule_id,review_reasons=candidate.review_reasons)
