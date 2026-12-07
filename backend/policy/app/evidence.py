"""Whole-clause evidence, source dependencies and shared scope analysis."""
import json
from app.ingest import load_manifest,load_policies
from app.hybrid import retrieve
from app.retrieval_plan import rank_queries,dependency_ids

def estimated_tokens(text):return len(text)

def search_evidence(query,*,method,num_results=3,policy_id=None,policy_version=None,category=None,max_context_tokens=12000,apply_rewrite=None,apply_decomposition=True,history=()):
    if apply_rewrite is None:
        from app.settings import get_settings
        apply_rewrite=get_settings().query_rewrite_enabled
    from app.routing import analyze
    from app.confidence import assess
    manifest=load_manifest();identity={k:manifest[k] for k in ('policy_id','policy_version','source_sha256','effective_from')}
    base={**identity,'query':query,'original_query':query,'search_query':query,'retrieval':method,'token_estimation':'Unicode code-point estimate; not actual tokens or a guaranteed token bound','retrieval_trace':[],'dependency_clause_ids':[],'completeness_kind':'necessary_dependencies_and_budget_not_answer_correctness'}
    empty={'results':[],'answerable':False,'evidence_complete':False,'estimated_tokens':0}
    if (policy_id and policy_id!=manifest['policy_id']) or (policy_version and policy_version!=manifest['policy_version']):return {**base,**empty,'reason':'no_applicable_version'}
    if method in {'semantic','semantic_hybrid'}:
        from app.semantic_store import INDEX_POINTER,expected_spec
        from .active_index import read_pointer
        index=read_pointer('policy',INDEX_POINTER)
        if any(index.get(k)!=v for k,v in expected_spec().items()):raise ValueError('Stale policy index')
        base.update(index_version=index['index_version'],embedding_model=index['model'],embedding_revision=index['revision'])
    analysis=analyze(query,history);text=analysis['resolved_query'];base.update(routing=analysis,resolved_query=text,context_applied=analysis['context_applied'])
    if analysis['route'] in {'outside','unsupported','clarify'}:
        reason='needs_clarification' if analysis['route']=='clarify' else 'safety_block' if analysis['reason']=='safety_block' else 'outside_policy'
        return {**base,**empty,'reason':reason,'clarification_question':analysis.get('clarification_question')}
    if method=='semantic':
        from app.semantic_store import search
        retriever=lambda q,k:search(q,k,category=category)
    elif method=='bm25_semantic':retriever=lambda q,k:retrieve(q,k,method=method,category=category)[0]
    else:retriever=lambda q,k:retrieve(q,k,method=method)[0]
    from .settings import get_settings
    from .rerank import apply_rerank
    settings=get_settings()
    pool=max(num_results,settings.rerank_candidate_pool) if settings.rerank_enabled else num_results
    if method=='bm25_semantic' and settings.rerank_enabled:pool=max(pool,settings.bm25_candidate_pool)
    from .hybrid_lanes import capture_diagnostics,summarize_diagnostics,TRACE_FIELDS
    with capture_diagnostics() as diagnostics:
        hits,plan=rank_queries(text,retriever,num_results=pool,rewrite=apply_rewrite,decompose=apply_decomposition,suite='policy')
    if method=='bm25_semantic':
        base['retrieval_status']=summarize_diagnostics(diagnostics)
        if diagnostics and any('semantic' not in d['lane_missing'] for d in diagnostics):
            from .semantic_store import INDEX_POINTER
            from .active_index import read_pointer
            pointer=read_pointer('policy',INDEX_POINTER)
            base.update(index_version=pointer['index_version'],embedding_model=pointer['model'],embedding_revision=pointer['revision'])
    hits=apply_rerank(text,hits,top_k=num_results)
    parents=load_policies()
    if category:
        parents=[d for d in parents if d['category'] in {'all',category}];hits=[d for d in hits if d['category'] in {'all',category}]
    by_id={d['clause_id']:d for d in parents};confidence=assess(text,hits,method=method)
    base.update(search_query=plan['search_query'],rewrite_applied=plan['rewrite_applied'],rewrite_method=plan['rewrite_method'],retrieval_plan=plan,confidence=confidence)
    base['retrieval_trace']=[{k:d[k] for k in ('clause_id','policy_id','policy_version','source_sha256','matched_chunk_id','cosine_sim','rrf_score','query_fusion_score','rerank_score','pre_rerank_rank','rerank_mode','rerank_degraded')+TRACE_FIELDS if k in d}|{'rank':rank} for rank,d in enumerate(hits,1)]
    required=set(dependency_ids(text,'policy'))&set(by_id)
    if analysis['route']=='uncertain':
        from app.tfidf import tokenize
        terms=set(tokenize(text));overlap=max((len(terms&set(tokenize(d['section']+d['text'])))/max(1,len(terms)) for d in hits),default=0)
        if not confidence['accepted'] or overlap<.12:return {**base,**empty,'reason':'needs_clarification','clarification_question':'请补充具体商品或售后事项，我会按对应资料查询。'}
    ordered={cid:next((d for d in hits if d['clause_id']==cid),by_id[cid]) for cid in sorted(required)}
    for d in hits:ordered.setdefault(d['clause_id'],d)
    retrieved={d['clause_id'] for d in hits};selected=[];cost=0
    for cid,d in ordered.items():
        length=estimated_tokens(d['section']+d['text'])
        if cost+length<=max_context_tokens:
            selected.append({**d,'retrieval':method,**{k:base[k] for k in ('index_version','embedding_model','embedding_revision') if k in base},'evidence_origin':'retrieved' if cid in retrieved else 'policy_dependency'});cost+=length
    actual={d['clause_id'] for d in selected};complete=bool(selected) and required<=actual
    return {**base,'results':selected,'estimated_tokens':cost,'evidence_complete':complete,'answerable':complete and confidence['accepted'],'reason':None if complete and confidence['accepted'] else 'evidence_budget_insufficient' if not complete else 'retrieval_confidence_low','omitted_clause_ids':sorted(set(ordered)-actual),'required_dependency_ids':sorted(required),'dependency_clause_ids':sorted(d['clause_id'] for d in selected if d['evidence_origin']=='policy_dependency')}
