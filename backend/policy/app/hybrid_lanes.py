"""BM25/E5 RRF over a reviewed parent namespace, with explicit lane degradation."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from contextvars import ContextVar
from contextlib import contextmanager
import math

TRACE_FIELDS = ('bm25_rank', 'bm25_score', 'lexical_rank', 'semantic_rank',
                'semantic_cosine_sim', 'rrf_rank', 'lane_missing', 'lane_errors',
                'retrieval_lanes', 'lexical_backend', 'hybrid_candidate_pool')
_diagnostics = ContextVar('hybrid_lane_diagnostics', default=None)


@contextmanager
def capture_diagnostics():
    events = []
    token = _diagnostics.set(events)
    try:
        yield events
    finally:
        _diagnostics.reset(token)


def summarize_diagnostics(events):
    missing = sorted({lane for event in events for lane in event['lane_missing']})
    return {'requested_method': 'bm25_semantic', 'lane_missing': missing,
            'degraded': bool(missing), 'calls': events}


class LaneProvenanceError(ValueError):
    pass


def fuse_lanes(query, *, docs, semantic_search, keyword_search, num_results, pool=None):
    from .settings import get_settings
    from .bm25 import search_bm25
    from .hybrid import rrf_fuse
    from .normalization import normalize_terms
    s = get_settings()
    query = normalize_terms(query)
    pool = max(num_results, pool or 0, s.bm25_candidate_pool, s.rerank_candidate_pool)
    by_id = {d['id']: d for d in docs}
    if len(by_id) != len(docs):
        raise LaneProvenanceError('Reviewed parent identities are not unique')

    def checked(hits):
        seen = set()
        for hit in hits:
            did = hit.get('id')
            current = by_id.get(did)
            if current is None or any(hit.get(k) != current.get(k) for k in
                                     ('policy_id', 'policy_version', 'source_sha256', 'clause_id', 'source', 'text')):
                raise LaneProvenanceError('Lane evidence differs from reviewed source')
            if did not in seen:
                seen.add(did)
                yield hit

    missing, errors = [], {}
    backend = s.lexical_backend
    try:
        # Context propagation also keeps staged index evaluation isolated from
        # the active generation when a semantic query runs in a worker thread.
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix='rag-semantic') as executor:
            future = executor.submit(copy_context().run, semantic_search, query, pool)
            try:
                lexical = list(checked(search_bm25(query, pool, docs=docs, k1=s.bm25_k1, b=s.bm25_b)
                                       if backend == 'bm25' else keyword_search(query, pool)))
            except LaneProvenanceError:
                raise
            except Exception as exc:
                errors['bm25'] = type(exc).__name__
                missing.append('bm25')
                backend = 'minsearch_fallback'
                lexical = list(checked(keyword_search(query, pool)))
            try:
                dense = list(checked(future.result()))
                if any(not math.isfinite(float(d.get('cosine_sim', float('nan')))) for d in dense):
                    raise ValueError('Invalid semantic score')
            except LaneProvenanceError:
                # Never hide a source mismatch by returning successful-looking evidence.
                raise
            except Exception as exc:
                dense = []
                missing.append('semantic')
                errors['semantic'] = type(exc).__name__
    except LaneProvenanceError:
        raise
    lexical_by_id = {d['id']: d for d in lexical}
    dense_by_id = {d['id']: d for d in dense}
    lexical_ranks = {d['id']: i for i, d in enumerate(lexical, 1)}
    dense_ranks = {d['id']: i for i, d in enumerate(dense, 1)}
    ranking = rrf_fuse([list(lexical_by_id), list(dense_by_id)])
    observed = _diagnostics.get()
    if observed is not None:
        observed.append({'lane_missing': list(missing), 'lane_errors': dict(errors),
                         'lexical_backend': backend, 'candidate_pool': pool,
                         'lexical_candidates': len(lexical), 'semantic_candidates': len(dense)})
    hits = []
    for rank, (did, score) in enumerate(ranking[:num_results], 1):
        hit = {**by_id[did], 'rrf_score': score, 'rrf_rank': rank,
               'lexical_rank': lexical_ranks.get(did), 'semantic_rank': dense_ranks.get(did),
               'lane_missing': missing, 'lane_errors': errors, 'lexical_backend': backend,
               'hybrid_candidate_pool': pool,
               'retrieval_lanes': (['bm25' if backend == 'bm25' else 'keyword'] if lexical else []) + (['semantic'] if dense else [])}
        if did in lexical_by_id and 'bm25_score' in lexical_by_id[did]:
            hit.update(bm25_score=lexical_by_id[did]['bm25_score'], bm25_rank=lexical_ranks[did])
        if did in dense_by_id:
            semantic = dense_by_id[did]
            hit.update(semantic_cosine_sim=semantic['cosine_sim'], cosine_sim=semantic['cosine_sim'])
            for key in ('matched_chunk_id', 'index_version', 'embedding_model', 'embedding_revision'):
                if key in semantic:
                    hit[key] = semantic[key]
        hits.append(hit)
    return hits
