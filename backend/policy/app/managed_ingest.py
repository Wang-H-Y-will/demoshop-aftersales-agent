"""Build candidates, evaluate, then atomically publish the two-library bundle."""
from datetime import datetime,timezone
import hashlib,json
from filelock import FileLock
from .config import DATA_DIR,POLICY_PATH
from .retrieval_gate import atomic_json,run_retrieval_eval,compare_gate,write_baseline,GateBlockedError

def rebuild(*,smoke_query='退款申请期限',incremental=True,accept_baseline=False,no_gate=False):
    with FileLock(str(DATA_DIR/'.ingest.lock'),timeout=5):
        return _rebuild(smoke_query,incremental,accept_baseline,no_gate)

def _rebuild(smoke_query,incremental,accept_baseline,no_gate):
    from .settings import get_settings
    from .ingest import load_policies,load_chunks,load_manifest
    from .knowledge import documents,chunks,build as build_knowledge,POINTER
    from .semantic_store import build as build_policy,INDEX_POINTER
    from .chunking import profile_chunks
    from .ingest_incremental import clause_manifest,diff_sources
    from .index_building import read_previous
    s=get_settings();docs=load_policies();service=documents();parts=load_chunks();service_parts=chunks()
    for values in (parts,service_parts):
        if not values or any(not p['text'].strip() for p in values):raise ValueError('Empty candidate chunks')
    changes={'policy':diff_sources(read_previous(DATA_DIR/'chunk_manifest.json'),docs),
             'knowledge':diff_sources(read_previous(DATA_DIR/'knowledge_chunk_manifest.json'),service)}
    policy=build_policy(activate=False,incremental=incremental)
    knowledge=build_knowledge(activate=False,incremental=incremental)
    profiles={'policy':profile_chunks(parts),'knowledge':profile_chunks(service_parts)}
    path=DATA_DIR/s.gate_eval_path;baseline_path=DATA_DIR/s.gate_baseline_path
    if no_gate or not s.gate_enabled:
        gate={'passed':False,'bypassed':True,'reason':'explicit_operator_bypass'}
    else:
        from .active_index import candidate_bundle
        with candidate_bundle(policy,knowledge):
            current=run_retrieval_eval(eval_path=path,method=s.retrieval,num_results=s.gate_num_results)
        if accept_baseline:
            gate={'passed':True,'baseline_initialized':True,'metrics':current['metrics']}
        else:
            if not baseline_path.is_file():
                gate={'passed':False,'metrics':current['metrics'],'reasons':['baseline_missing_requires_explicit_initialization']}
            else:
                gate=compare_gate(current,json.loads(baseline_path.read_text(encoding='utf-8')),{'hit5':s.gate_max_hit5_drop,'mrr':s.gate_max_mrr_drop})
        approval_path=DATA_DIR/'ingest_approvals.json'
        if s.retrieval=='vector' and s.rerank_enabled and not s.rerank_model and approval_path.is_file():
            approval=json.loads(approval_path.read_text(encoding='utf-8'))
            if approval.get('feature')=='overlap_rerank' and approval.get('eval_set_sha256')==current['eval_set_sha256']:
                from .rerank import enabled_override
                token=enabled_override.set(False)
                try:control=run_retrieval_eval(eval_path=path,method='vector',num_results=s.gate_num_results)
                finally:enabled_override.reset(token)
                baseline=json.loads(baseline_path.read_text(encoding='utf-8'))
                control_gate=compare_gate(control,baseline,{'hit5':s.gate_max_hit5_drop,'mrr':s.gate_max_mrr_drop})
                pure_rerank=compare_gate(current,control,{'hit5':0,'mrr':0})
                gate.update(passed=control_gate['passed'],control_without_rerank=control_gate,
                    rerank_comparison=pure_rerank,approved_exception=approval,
                    quality_without_exception=not pure_rerank['regressions'],
                    note='User accepted lexical-rerank metric decrease; source/config/data validation is still enforced')
        if s.retrieval=='bm25_semantic' and any(
            row.get('retrieval_status',{}).get('degraded') or 'overlap_degraded' in row.get('rerank_modes',[])
            for row in current.get('cases',[])):
            gate.update(passed=False,degraded_trial_blocked=True)
        atomic_json(DATA_DIR/'eval_gate_last.json',gate)
        if not gate['passed']:
            atomic_json(DATA_DIR/'index_attempt.json',{'status':'blocked','gate':gate,'active_generation_retained':True})
            raise GateBlockedError('Retrieval regression blocked; active pointers retained')
        if accept_baseline:write_baseline(current,baseline_path)
    from .hybrid import retrieve,_build_local_index
    from .search import build_index
    build_index(force=True);_build_local_index(force=True)
    from .active_index import candidate_bundle
    with candidate_bundle(policy,knowledge):
        hits,used=retrieve(smoke_query,method=s.retrieval,num_results=3)
    manifest={'schema_version':2,'status':'ok','rebuilt_at':datetime.now(timezone.utc).isoformat(),
              'policy_sha256':hashlib.sha256(POLICY_PATH.read_bytes()).hexdigest(),'section_count':len(docs),'knowledge_section_count':len(service),
              'policy_index':policy,'knowledge_index':knowledge,'retrieval_method':s.retrieval,'smoke_retrieval_used':used,
              'smoke_hits':[{'id':d['id'],'section':d['section']} for d in hits],'sections':[{'id':d['id'],'section':d['section']} for d in docs],
              'vector_chunks':len(parts),'vector_error':None,'gate':gate,'changes':changes,'chunk_profiles':profiles,
              'tfidf_matrix_rebuilt':'full','minsearch_rebuilt':'full','semantic_update':'reuse unchanged embeddings; publish copy-on-write collection',
              'bm25_index_rebuilt':'full statistics on reviewed namespace; lazy cached for online retrieval',
              'pgvector_update':'not enabled; no optional PostgreSQL vector table mutated'}
    manifest['profile_sha256']={k:hashlib.sha256(json.dumps(v,sort_keys=True).encode()).hexdigest() for k,v in profiles.items()}
    if s.use_pgvector:raise ValueError('Managed ingest does not update an optional TF-IDF pgvector table incrementally; disable it or use a separately verified full-vector rebuild')
    # All publication inputs have passed; one replace activates both libraries.
    atomic_json(DATA_DIR/'index_manifest.json',manifest)
    # Compatibility/inspection mirrors are written only after the authoritative pointer.
    atomic_json(INDEX_POINTER,policy);atomic_json(POINTER,knowledge)
    for name,values,parent_values in [('policy',parts,docs),('knowledge',service_parts,service)]:
        atomic_json(DATA_DIR/('chunk_profile_'+name+'.json'),profiles[name])
        atomic_json(DATA_DIR/('chunk_manifest.json' if name=='policy' else 'knowledge_chunk_manifest.json'),clause_manifest(parent_values,values))
    return manifest
