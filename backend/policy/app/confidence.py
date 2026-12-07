"""Retrieval similarity gate. This score is not a probability of correctness."""
from app.tfidf import tokenize
from app.settings import get_settings

def assess(query,hits,*,threshold=None,method="semantic"):
    settings=get_settings()
    threshold=settings.semantic_min_support if threshold is None else threshold
    if not hits:return {"score":0.0,"threshold":threshold,"accepted":False,"kind":"retrieval_support_heuristic_not_probability"}
    scores=[h.get("cosine_sim") for h in hits if h.get("cosine_sim") is not None]
    if scores and method in {"semantic","semantic_hybrid"}:score=max(float(s) for s in scores)
    else:
        q={t for t in tokenize(query) if t.startswith("zh2_") or not t.startswith("zh_")}
        overlaps=[len(q&set(tokenize(h["section"]+h["text"])))/max(1,len(q)) for h in hits]
        score=max(overlaps,default=0.0)
        # Lexical overlap uses a different scale; no rescaling into fake certainty.
        threshold=settings.lexical_min_support
    return {"score":round(score,6),"threshold":threshold,"accepted":score>=threshold,"kind":"retrieval_support_heuristic_not_probability"}
