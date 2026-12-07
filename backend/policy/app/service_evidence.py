"""Service evidence with shared routing, task decomposition and explicit links."""
import json
from .retrieval_plan import rank_queries,dependency_ids

def search_evidence(query,*,method=None,num_results=5,max_characters=12000,apply_rewrite=None,apply_decomposition=True,history=()):
    from .settings import get_settings
    method=method or get_settings().retrieval
    if apply_rewrite is None:
        from .settings import get_settings
        apply_rewrite=get_settings().query_rewrite_enabled
    from .knowledge import manifest,documents,retrieve,POINTER
    from .routing import analyze
    from .confidence import assess
    from .coverage import declared_gap
    spec=manifest();analysis=analyze(query,history);text=analysis['resolved_query'];all_docs=documents();by_id={d['clause_id']:d for d in all_docs}
    from .active_index import read_pointer
    if method=='bm25_semantic':
        # A missing dense pointer must not prevent independently validated BM25
        # from serving current text. Its snapshot identity remains source-bound.
        import hashlib
        source_index='bm25-source-'+hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:24]
    else:source_index=read_pointer('knowledge',POINTER)['index_version']
    base={'query':query,'original_query':query,'resolved_query':text,'search_query':text,'routing':analysis,'context_applied':analysis['context_applied'],'knowledge_id':'demo-shop-service-knowledge','knowledge_version':spec['version'],'retrieval':method,'sources_sha256':{s['path']:s['sha256'] for s in spec['sources']},'index_version':source_index,'execution_available':False,'token_estimation':'Unicode code-point estimate, not actual tokens','notice':'用户授权拟定的虚构商店资料，不证明真实库存、物流、维修或支付已执行。','retrieval_trace':[],'dependency_clause_ids':[]}
    empty={'results':[],'estimated_tokens':0,'evidence_complete':False,'answerable':False}
    if analysis['route'] in {'outside','unsupported','clarify'}:
        reason='needs_clarification' if analysis['route']=='clarify' else analysis['reason']
        return {**base,**empty,'reason':reason,'clarification_question':analysis.get('clarification_question')}
    gap=declared_gap(text)
    if gap:return {**base,**empty,'reason':'requested_field_not_provided','confidence':{'accepted':False,'coverage_rejection':gap}}
    from .hybrid_lanes import capture_diagnostics,summarize_diagnostics,TRACE_FIELDS
    with capture_diagnostics() as diagnostics:
        hits,plan=rank_queries(text,lambda q,k:retrieve(q,method=method,num_results=k),num_results=num_results,rewrite=apply_rewrite,decompose=apply_decomposition,suite='service')
    if method=='bm25_semantic':
        base['retrieval_status']=summarize_diagnostics(diagnostics)
        if diagnostics and any('semantic' not in d['lane_missing'] for d in diagnostics):
            pointer=read_pointer('knowledge',POINTER)
            base.update(index_version=pointer['index_version'],embedding_model=pointer['model'],embedding_revision=pointer['revision'])
    confidence=assess(text,hits,method=method)
    base.update(search_query=plan['search_query'],retrieval_plan=plan,rewrite_applied=plan['rewrite_applied'],rewrite_method=plan['rewrite_method'],confidence=confidence)
    base['retrieval_trace']=[{k:d[k] for k in ('clause_id','policy_id','policy_version','source_sha256','matched_chunk_id','cosine_sim','rrf_score','query_fusion_score','rerank_score','pre_rerank_rank','rerank_mode','rerank_degraded')+TRACE_FIELDS if k in d}|{'rank':i} for i,d in enumerate(hits,1)]
    required=(set(dependency_ids(text,'service'))|set(analysis.get('product_clauses',[])))&set(by_id)
    # These are explicit domain relationships, not gold answers. Raw rank and
    # dependency rescue remain separate in every evaluation record.
    ordered={cid:next((d for d in hits if d['clause_id']==cid),by_id[cid]) for cid in sorted(required)}
    for d in hits:ordered.setdefault(d['clause_id'],d)
    retrieved={d['clause_id'] for d in hits};selected=[];consumed=0
    for cid,d in ordered.items():
        cost=len(d['section']+d['text'])
        if consumed+cost<=max_characters and len(selected)<12:
            selected.append({**d,'evidence_origin':'retrieved' if cid in retrieved else 'service_dependency','retrieval':method});consumed+=cost
    complete=bool(selected) and required<={d['clause_id'] for d in selected}
    return {**base,'results':selected,'estimated_tokens':consumed,'evidence_complete':complete,'answerable':complete and confidence['accepted'],'reason':None if complete and confidence['accepted'] else 'evidence_budget_insufficient' if not complete else 'retrieval_confidence_low','dependency_clause_ids':[d['clause_id'] for d in selected if d['evidence_origin']=='service_dependency'],'required_dependency_ids':sorted(required),'completeness_kind':'necessary_dependencies_and_budget_not_answer_correctness'}
