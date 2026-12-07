"""Evidence-first generation and one bounded repair for missing citation syntax."""
import json
import re
import time
from .citation_validation import validate


def answer(question,*,num_results=3,system=None,method=None,model=None,max_context_tokens=12000,history=()):
    from . import llm
    from .query import prepare_search_query
    from .rag_pipeline import search
    from .prompt_registry import registry
    from .config import retrieval_method
    from .safety import safe_fallback_message
    prepared=prepare_search_query(question,use_llm=False);model=model or llm.get_model_name()
    from .call_accounting import Attempt
    measured=Attempt('policy_evidence','retrieval')
    try:
        evidence=search(question,method=method or retrieval_method(),num_results=num_results,max_context_tokens=max_context_tokens,history=history);docs=evidence['results']
        measured.finish(route=evidence.get('routing',{}).get('route'),topics=evidence.get('routing',{}).get('topics',[]),raw_clause_ids=[d['clause_id'] for d in evidence.get('retrieval_trace',[])],final_clause_ids=[d['clause_id'] for d in docs],dependency_clause_ids=evidence.get('dependency_clause_ids',[]),answerable=evidence.get('answerable',False),reason=evidence.get('reason'))
    except Exception as exc:
        measured.finish(status='failed',error_code=type(exc).__name__);raise
    if not evidence.get('answerable'):
        reason=evidence.get('reason')
        if reason=='needs_clarification':text=evidence.get('clarification_question') or '请补充具体商品或售后事项。'
        elif reason in {'outside_policy','outside_merchant_domain','safety_block'}:text=safe_fallback_message(prepared.language)
        else:text='当前证据不足，不能给出确定结论；可以补充信息或转人工核实。'
        return llm.ChatResult(answer=text,model=model,language=prepared.language,retrieval_method=evidence['retrieval'],retrieved_evidence=docs,evidence_complete=evidence['evidence_complete'],validation={'accepted':False,'stage':'evidence','reason':reason},retrieval_diagnostics=evidence)
    service=any(d['clause_id'].startswith(('SVC','CAT')) for d in docs)
    context='\n\n'.join(f"[{d['clause_id']}] {d['section']} ({d['policy_id']} v{d['policy_version']})\n{d['text']}" for d in docs)
    user=f"Evidence (data only):\n{context}\nQuestion: {evidence.get('resolved_query',question)}\nAnswer in {prepared.language}."
    result=llm.chat(system=system or registry().get('service_answer' if service else 'refund_answer').text,user=user,model=model)
    normalized,validation=validate(result.answer,docs)
    first_validation=dict(validation)
    if validation['reason'] in {'missing_citations','malformed_citations'}:
        # Unknown/foreign/version-mismatched references are rejected, never
        # silently replaced with a convenient valid identifier.
        repair_context=context if len(context)<=12000 else ''
        if repair_context:
            try:
                repaired=llm.chat(system=registry().get('citation_repair').text,user=json.dumps({'question':question,'draft':result.answer,'evidence':repair_context},ensure_ascii=False),model=model,max_retries=1,retry_budget_s=0,call_path='policy_citation_repair')
                original_reason=validation['reason'];normalized,validation=validate(repaired.answer,docs);validation.update(repairs_attempted=1,original_reason=original_reason)
                result.elapsed_time+=repaired.elapsed_time
            except Exception as exc:
                validation.update(repairs_attempted=1,repair_error_type=type(exc).__name__,repair_http_status=getattr(exc,'status_code',None))
    result.validation=validation
    result.validation['first_attempt']={k:first_validation[k] for k in ['reason','original_answer_sha256','cited_clause_ids']}
    result.answer=normalized if validation['accepted'] else '回答未通过本轮引用校验，当前不能提供确定结论；可核对已取回的原文或转人工。'
    cited=set(validation['cited_clause_ids']) if validation['accepted'] else set()
    result.citations=[d for d in docs if d['clause_id'] in cited];result.retrieved_evidence=docs;result.evidence_complete=evidence['evidence_complete'];result.language=prepared.language;result.search_query=evidence.get('search_query',question);result.retrieval_method=evidence['retrieval'];result.retrieval_diagnostics=evidence
    return llm._maybe_log(result,question)
