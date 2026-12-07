"""Validate hybrid method diagnostics; score magnitudes never grant business authority."""
import json
from pathlib import Path

PIN=Path(__file__).resolve().parents[1]/'data/retrieval_model_manifest.json'


def validate_hybrid(evidence):
    docs=evidence.get('results',[])
    if not docs:
        return
    status=evidence.get('retrieval_status')
    if not isinstance(status,dict) or status.get('requested_method')!='bm25_semantic':
        raise ValueError('Missing hybrid diagnostics')
    missing=status.get('lane_missing')
    calls=status.get('calls')
    if (not isinstance(missing,list) or set(missing)-{'bm25','semantic'}
            or not isinstance(calls,list) or not calls or not isinstance(status.get('degraded'),bool)
            or status['degraded']!=bool(missing)):
        raise ValueError('Invalid hybrid degradation state')
    observed=set()
    for call in calls:
        if not isinstance(call,dict) or not isinstance(call.get('lane_missing'),list):
            raise ValueError('Invalid hybrid lane event')
        observed.update(call['lane_missing'])
    if observed!=set(missing):
        raise ValueError('Inconsistent hybrid degradation state')
    if all('semantic' in call['lane_missing'] for call in calls) and any(doc.get('semantic_rank') is not None for doc in docs):
        raise ValueError('Semantic evidence contradicts missing-lane state')
    if any('semantic' not in call['lane_missing'] for call in calls):
        pin=json.loads(PIN.read_text(encoding='utf-8'))
        if (evidence.get('embedding_model')!=pin['model'] or evidence.get('embedding_revision')!=pin['revision']
                or not evidence.get('index_version')):
            raise ValueError('Unpinned hybrid semantic model')
        for doc in docs:
            if doc.get('semantic_rank') is not None and any(doc.get(k)!=evidence.get(k) for k in
                                                        ('embedding_model','embedding_revision','index_version')):
                raise ValueError('Mixed hybrid semantic provenance')
