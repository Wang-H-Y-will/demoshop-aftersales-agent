"""CPU E5 encoder, pinned revision, explicit prefixes, no silent truncation."""
from __future__ import annotations
from functools import lru_cache
import json
from app.config import DATA_DIR
from app.env_paths import ROOT

MODEL = "intfloat/multilingual-e5-small"
MODEL_FILE = DATA_DIR / "embedding_model.json"


@lru_cache(maxsize=1)
def encoder():
    import torch
    torch.set_num_threads(2)
    from sentence_transformers import SentenceTransformer
    spec = json.loads(MODEL_FILE.read_text(encoding="utf-8"))
    if spec["model"] != MODEL or len(spec["revision"]) != 40:
        raise ValueError("Invalid pinned embedding model")
    model = SentenceTransformer(MODEL, revision=spec["revision"], device="cpu",
                                cache_folder=str(ROOT / ".cache/huggingface/hub"),
                                local_files_only=True, trust_remote_code=False)
    dimension_method=getattr(model,"get_embedding_dimension",None) or model.get_sentence_embedding_dimension
    if dimension_method() != 384:
        raise ValueError("Unexpected E5 dimension")
    return model


def encode(texts: list[str], *, query: bool = False) -> list[list[float]]:
    model = encoder()
    from .normalization import normalize_terms
    values = [("query: " if query else "passage: ") + normalize_terms(t,side='query' if query else 'document') for t in texts]
    lengths = [len(model.tokenizer(t, truncation=False)["input_ids"]) for t in values]
    if max(lengths, default=0) > min(model.max_seq_length, 512):
        raise ValueError("Embedding input too long; split explicitly instead of truncating")
    return model.encode(values, normalize_embeddings=True, show_progress_bar=False).tolist()
