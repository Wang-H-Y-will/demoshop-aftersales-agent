"""Frozen retrieval-only regression gate. Never auto-accept a changed baseline."""
from pathlib import Path
import hashlib,json
from datetime import datetime,timezone
from .config import DATA_DIR
from .evaluate import first_relevant_rank,hit_at_k

class GateBlockedError(RuntimeError):pass

def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temporary.replace(path)

def load_gate_cases(path):
    from .ingest import load_policies
    from .knowledge import documents
    known={d['clause_id'] for d in load_policies()+documents()}
    value=json.loads(Path(path).read_text(encoding='utf-8'));cases=value if isinstance(value,list) else value.get('cases',[])
    aliases=json.loads((DATA_DIR/'section_aliases.json').read_text(encoding='utf-8'))['aliases'];result=[]
    for i,row in enumerate(cases):
        expected=row.get('expected_section_ids',row.get('relevant_clauses',row.get('required_clauses',[])))
        expected=[v for old in expected for v in (aliases.get(old,[old]) if isinstance(aliases.get(old,[old]),list) else [aliases[old]])]
        if set(expected)-known:raise ValueError('Evaluation references unknown clause identities')
        query=row.get('question',row.get('query',''))
        if not isinstance(query,str) or not query.strip():raise ValueError('Missing evaluation query')
        answerable=row.get('answerable',row.get('label','answerable')!='unanswerable')
        if answerable and not expected:raise ValueError('Answerable query has no gold evidence')
        result.append({'id':row.get('id',row.get('question_id',str(i))),'question':query,'expected_section_ids':expected,
                       'answerable':bool(answerable),'history':row.get('history_questions',[])})
    if not result or not any(c['answerable'] for c in result):raise ValueError('Empty answerable evaluation set')
    return result

def raw_retrieve(query,history,method,n):
    from .routing import analyze
    from .hybrid import retrieve,rrf_fuse
    from .knowledge import retrieve as knowledge_retrieve
    route=analyze(query,history);q=route['resolved_query'];kind=route['route']
    if kind in ('outside','unsupported','clarify'):return []
    from .settings import get_settings
    from .rerank import apply_rerank
    s=get_settings();pool=max(n,s.rerank_candidate_pool) if s.rerank_enabled else n
    if method=='bm25_semantic' and s.rerank_enabled:pool=max(pool,s.bm25_candidate_pool)
    policy=apply_rerank(q,retrieve(q,pool,method=method)[0],top_k=n) if kind!='service' else []
    service=knowledge_retrieve(q,method=method,num_results=n) if kind in ('service','mixed') else []
    if not policy:return service
    if not service:return policy
    by_id={d['id']:d for d in policy+service}
    return [by_id[key] for key,_ in rrf_fuse([[d['id'] for d in policy],[d['id'] for d in service]])[:n]]

def index_fingerprint(method):
    from .ingest import load_manifest
    from .knowledge import manifest
    from .chunking import specification_hash
    from .settings import get_settings
    from .rerank import is_enabled
    p=load_manifest();k=manifest()
    result={'method':method,'policy_sha256':p['source_sha256'],'policy_version':p['policy_version'],'chunk_version':p['chunk_version'],
            'knowledge_sources':{s['path']:s['sha256'] for s in k['sources']},'chunking_sha256':specification_hash(),
            'normalization_sha256':hashlib.sha256((DATA_DIR/'synonyms.json').read_bytes()).hexdigest() if (DATA_DIR/'synonyms.json').exists() else None,
            'representation':'TF-IDF' if method=='vector' else method,
            'rerank':{'enabled':is_enabled(),'model':get_settings().rerank_model or 'overlap','revision':get_settings().rerank_revision}}
    if method=='bm25_semantic':
        from .semantic_store import expected_spec
        from .knowledge import expected
        s=get_settings()
        result['hybrid_spec']={'bm25_k1':s.bm25_k1,'bm25_b':s.bm25_b,'candidate_pool':s.bm25_candidate_pool,
            'lexical_backend':s.lexical_backend,'rrf_k':60,'policy_semantic':expected_spec(),'knowledge_semantic':expected()}
    return result

def run_retrieval_eval(*,eval_path,method='vector',num_results=5):
    cases=load_gate_cases(eval_path);rows=[];answerable=[]
    for c in cases:
        from .hybrid_lanes import capture_diagnostics,summarize_diagnostics
        with capture_diagnostics() as diagnostics:
            found=raw_retrieve(c['question'],c['history'],method,num_results)
        ids=[d['clause_id'] for d in found];rank=first_relevant_rank(c['expected_section_ids'],ids) if c['answerable'] else None
        row={'id':c['id'],'answerable':c['answerable'],'retrieved_ids':ids,'rank':rank,
             'rerank_modes':sorted({d.get('rerank_mode','disabled') for d in found})}
        rows.append(row)
        if method=='bm25_semantic':row['retrieval_status']=summarize_diagnostics(diagnostics)
        if c['answerable']:answerable.append(row)
    metrics={'hit@'+str(k):sum(hit_at_k(r['rank'],k) for r in answerable)/len(answerable) for k in (1,3,5)}
    metrics.update(mrr=sum(1/r['rank'] if r['rank'] else 0 for r in answerable)/len(answerable),n=len(answerable))
    return {'schema_version':1,'created_at':datetime.now(timezone.utc).isoformat(),'retrieval_method':method,
            'eval_set_sha256':hashlib.sha256(Path(eval_path).read_bytes()).hexdigest(),'index_fingerprint':index_fingerprint(method),'metrics':metrics,'cases':rows}

def compare_gate(current,baseline,thresholds):
    reasons=[];regressions=[]
    if current['eval_set_sha256']!=baseline['eval_set_sha256']:reasons.append('eval_set_changed_requires_explicit_baseline')
    if current['retrieval_method']!=baseline['retrieval_method']:reasons.append('retrieval_method_changed_requires_explicit_baseline')
    # Source/chunk/model specification changes are precisely what this gate must
    # compare. Record them; never silently replace a baseline because they changed.
    for metric,key in [('hit@5','hit5'),('mrr','mrr')]:
        delta=current['metrics'][metric]-baseline['metrics'][metric]
        if delta < -thresholds[key]-1e-12:regressions.append({'metric':metric,'baseline':baseline['metrics'][metric],'current':current['metrics'][metric],'delta':delta,'allowed_drop':thresholds[key]})
    return {'passed':not reasons and not regressions,'metrics':current['metrics'],'reasons':reasons,'regressions':regressions,
            'specification_changed':current['index_fingerprint']!=baseline['index_fingerprint']}

def write_baseline(summary,path):atomic_json(path,summary)
