"""Explicit optional reranking; raw scores are not probabilities."""
from functools import lru_cache
from pathlib import Path
import json,math,threading
from contextvars import ContextVar

enabled_override=ContextVar('rerank_evaluation_override',default=None)

def is_enabled():
    from .settings import get_settings
    override=enabled_override.get()
    return get_settings().rerank_enabled if override is None else override

def overlap_reranker(query,candidates):
    from .tfidf import tokenize
    q=set(tokenize(query));scores=[]
    for item in candidates:
        terms=set(tokenize(item['section']+' '+item['text']))
        scores.append(len(q&terms)/max(1,len(q)))
    return scores

@lru_cache(maxsize=1)
def _cross_encoder(directory,revision):
    import torch
    from sentence_transformers import CrossEncoder
    torch.set_num_threads(2)
    p=Path(directory).resolve();spec=json.loads((p/'manifest.json').read_text(encoding='utf-8'))
    if spec['repository']!='BAAI/bge-reranker-v2-m3' or spec['revision']!=revision or len(revision)!=40:raise ValueError('Unpinned reranker')
    return CrossEncoder(str(p),device='cpu',local_files_only=True,trust_remote_code=False,max_length=512)

_lock=threading.Lock()
def cross_encoder_reranker(query,candidates):
    from .settings import get_settings
    s=get_settings();model=_cross_encoder(s.rerank_model_dir or s.rerank_model,s.rerank_revision)
    pairs=[(query,item['section']+'\n'+item['text']) for item in candidates]
    for first,second in pairs:
        if len(model.tokenizer(first,second,truncation=False)['input_ids'])>512:raise ValueError('Rerank input exceeds explicit token budget')
    with _lock:return [float(v) for v in model.predict(pairs,batch_size=2,show_progress_bar=False)]

def apply_rerank(query,candidates,*,top_k):
    from .settings import get_settings
    s=get_settings()
    if not is_enabled():return candidates[:top_k]
    mode='overlap';degraded=None
    try:
        if s.rerank_model:scores=cross_encoder_reranker(query,candidates);mode='cross_encoder'
        else:scores=overlap_reranker(query,candidates)
        if len(scores)!=len(candidates) or not all(math.isfinite(v) for v in scores):raise ValueError('Invalid reranker scores')
    except Exception as exc:
        scores=overlap_reranker(query,candidates);degraded=type(exc).__name__
    ranked=[{**item,'rerank_score':score,'pre_rerank_rank':i,'rerank_mode':mode if not degraded else 'overlap_degraded',
             **({'rerank_degraded':degraded} if degraded else {})} for i,(item,score) in enumerate(zip(candidates,scores),1)]
    ranked.sort(key=lambda item:-item['rerank_score'])
    return ranked[:min(top_k,s.rerank_top_k)]
