"""Persistent Chroma with explicit vectors and immutable versioned collections."""
from __future__ import annotations
import hashlib
import json
from app.config import DATA_DIR
from app.ingest import load_manifest, load_chunks, load_policies
from app.embeddings import MODEL_FILE, encode

INDEX_POINTER = DATA_DIR / "semantic_index.json"


def client():
    import chromadb
    from chromadb.config import Settings
    return chromadb.PersistentClient(path=str(DATA_DIR / "chroma"), settings=Settings(anonymized_telemetry=False))


def expected_spec() -> dict:
    from .chunking import specification_hash
    from .normalization import synonyms_hash
    m = load_manifest()
    model = json.loads(MODEL_FILE.read_text(encoding="utf-8"))
    return {"policy_id": m["policy_id"], "policy_version": m["policy_version"],
            "source_sha256": m["source_sha256"], "chunk_version": m["chunk_version"],"chunking_sha256":specification_hash(),"normalization_sha256":synonyms_hash(),
            "model": model["model"], "revision": model["revision"], "dimension": 384,
            "query_prefix": "query: ", "passage_prefix": "passage: ", "normalized": True}


def build(*,activate=True,incremental=True) -> dict:
    from .index_building import build_collection,read_previous
    from .retrieval_gate import atomic_json
    spec=build_collection(load_chunks(),expected_spec(),'demoshop_',read_previous(INDEX_POINTER),incremental=incremental)
    if activate:atomic_json(INDEX_POINTER,spec)
    return {**spec,'persistent_directory':str(DATA_DIR/'chroma')}



def search(query: str, num_results: int = 3, *, category: str | None = None) -> list[dict]:
    from .active_index import read_pointer
    pointer = read_pointer('policy',INDEX_POINTER)
    if any(pointer.get(k) != v for k, v in expected_spec().items()):
        raise ValueError("Stale semantic index/model/policy; explicitly rebuild")
    collection = client().get_collection(pointer["collection"], embedding_function=None)
    if collection.count() != pointer["count"]:
        raise ValueError("Incomplete semantic index")
    filters = [{"policy_id": pointer["policy_id"]}, {"policy_version": pointer["policy_version"]}, {"source_sha256": pointer["source_sha256"]}]
    if category:
        filters.append({"category": {"$in": ["all", category]}})
    response = collection.query(query_embeddings=encode([query], query=True),
                                n_results=min(collection.count(), max(num_results * 6, 12)),
                                where={"$and": filters}, include=["metadatas", "distances"])
    parents = {p["id"]: p for p in load_policies()}
    hits = []
    seen = set()
    for metadata, distance in zip(response["metadatas"][0], response["distances"][0]):
        parent_id = metadata["parent_id"]
        if parent_id not in parents:raise ValueError('Unreviewed policy parent in current source')
        if parent_id not in seen:
            seen.add(parent_id)
            hits.append({**parents[parent_id], "cosine_sim": 1 - distance, "index_version": pointer["index_version"],
                         "embedding_model": pointer["model"], "embedding_revision": pointer["revision"],"matched_chunk_id":metadata["id"]})
        if len(hits) >= num_results:
            break
    return hits
