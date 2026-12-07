"""Shared cross-source read-only pipeline used by HTTP search and generation."""
from .routing import analyze

def search(query,*,method=None,num_results=5,max_context_tokens=12000,history=(),apply_rewrite=None,apply_decomposition=True,policy_id=None,policy_version=None,category=None):
    from .settings import get_settings
    method=method or get_settings().retrieval
    if apply_rewrite is None:
        from .settings import get_settings
        apply_rewrite=get_settings().query_rewrite_enabled
    decision=analyze(query,history)
    if policy_id or decision['route'] not in {'service','mixed'}:
        from .evidence import search_evidence
        return search_evidence(query,method=method,num_results=num_results,policy_id=policy_id,policy_version=policy_version,category=category,max_context_tokens=max_context_tokens,apply_rewrite=apply_rewrite,apply_decomposition=apply_decomposition,history=history)
    from .knowledge import search_evidence as service
    if decision['route']=='service':return service(query,method=method,num_results=num_results,max_characters=max_context_tokens,apply_rewrite=apply_rewrite,apply_decomposition=apply_decomposition,history=history)
    from .evidence import search_evidence as policy
    first=policy(query,method=method,num_results=num_results,max_context_tokens=max_context_tokens//2,apply_rewrite=apply_rewrite,apply_decomposition=apply_decomposition,history=history)
    second=service(query,method=method,num_results=num_results,max_characters=max_context_tokens-max_context_tokens//2,apply_rewrite=apply_rewrite,apply_decomposition=apply_decomposition,history=history)
    complete=first['evidence_complete'] and second['evidence_complete'];answerable=first.get('answerable',False) and second.get('answerable',False)
    status={}
    if method=='bm25_semantic':
        from .hybrid_lanes import summarize_diagnostics
        calls=first.get('retrieval_status',{}).get('calls',[])+second.get('retrieval_status',{}).get('calls',[])
        status={'retrieval_status':summarize_diagnostics(calls)}
    from itertools import zip_longest
    trace=[d for pair in zip_longest(first.get('retrieval_trace',[]),second.get('retrieval_trace',[])) for d in pair if d is not None][:num_results]
    trace=[{**d,'rank':i} for i,d in enumerate(trace,1)]
    return {**status,'query':query,'resolved_query':decision['resolved_query'],'routing':decision,'knowledge_id':'demo-shop-mixed-evidence','retrieval':method,'results':first['results']+second['results'],'evidence_complete':complete,'answerable':answerable,'estimated_tokens':first['estimated_tokens']+second['estimated_tokens'],'reason':None if answerable else 'mixed_source_evidence_incomplete','source_results':{'policy':first,'service':second},'retrieval_trace':trace,'dependency_clause_ids':first.get('dependency_clause_ids',[])+second.get('dependency_clause_ids',[]),'execution_available':False,'token_estimation':'Unicode code-point estimate, not provider tokens'}
