"""Source-backed demo service/catalog RAG, separate from refund authority."""
from functools import lru_cache
import hashlib
import json
import re
import numpy as np
from minsearch import Index
from app.config import DATA_DIR
from app.embeddings import MODEL_FILE,encode
from app.tfidf import tokenize,build_tfidf,embed_query,chunk_blob

MANIFEST=DATA_DIR/"knowledge_manifest.json"
POINTER=DATA_DIR/"knowledge_index.json"
SOURCES=(("demoshop_service_standard.md","SVC","demo-shop-service"),("demoshop_catalog.md","CAT","demo-shop-catalog"))
METHODS=("keyword","vector","hybrid","semantic","semantic_hybrid","bm25_semantic")

def review_sources():
    from app.ingest import load_manifest
    policy=load_manifest()
    counts={prefix:len(re.findall(r'^## '+prefix+r'-\d{3}[：:]',(DATA_DIR/name).read_text(encoding='utf-8'),re.M)) for name,prefix,_ in SOURCES}
    value={"schema_version":1,"origin":"user-authorized fictional DemoShop merchant documents","effective_from":policy['effective_from'],"version":policy['policy_version'],"refund_authority":"demo-shop-refund "+policy['policy_version']+"; service/catalog never overrides Python rules","section_counts":counts,"sources":[{"path":name,"prefix":prefix,"document_id":did,"sha256":hashlib.sha256((DATA_DIR/name).read_bytes()).hexdigest()} for name,prefix,did in SOURCES]}
    previous=json.loads(MANIFEST.read_text(encoding='utf-8')) if MANIFEST.exists() else {}
    if 'capabilities' in previous:value['capabilities']=previous['capabilities']
    from .source_quality import check_sources
    check_sources(value,DATA_DIR)
    MANIFEST.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
    return value

def manifest():
    value=json.loads(MANIFEST.read_text(encoding="utf-8"))
    for source in value["sources"]:
        if source["path"] not in {s[0] for s in SOURCES}:raise ValueError("Unknown knowledge source")
        if hashlib.sha256((DATA_DIR/source["path"]).read_bytes()).hexdigest()!=source["sha256"]:raise ValueError("Knowledge source changed; review required")
    from .source_quality import check_sources
    check_sources(value,DATA_DIR)
    return value

def documents():
    spec=manifest();docs=[]
    for source in spec["sources"]:
        from .parsers import parse_file
        text=parse_file(DATA_DIR/source['path']).body
        for match in re.finditer(r"^## ((?:SVC|CAT)-\d{3})[：:]([^\n]+)\n(.*?)(?=^## |\Z)",text,re.M|re.S):
            cid,title,body=match.groups()
            docs.append({"id":source["document_id"]+":"+spec["version"]+":"+cid,"clause_id":cid,"section":cid+"："+title.strip(),"keywords":title.strip(),"text":body.strip(),"source":"data/"+source["path"],"policy_id":source["document_id"],"policy_version":spec["version"],"effective_from":spec["effective_from"],"source_sha256":source["sha256"],"document_type":"service" if cid.startswith("SVC") else "catalog","authority":"demo_service_information_not_refund_authorization","workflow_available":False})
    counts=spec.get('section_counts',{'SVC':20,'CAT':8})
    expected_ids={f'{prefix}-{n:03}' for prefix,count in counts.items() for n in range(1,count+1)}
    if len(docs)!=len(expected_ids) or {d['clause_id'] for d in docs}!=expected_ids:raise ValueError("Knowledge inventory differs from reviewed manifest")
    from .document_import import approved_documents
    imported=approved_documents(spec['version'],spec['effective_from'])
    if {d['clause_id'] for d in docs}&{d['clause_id'] for d in imported}:raise ValueError('Imported clause collides with core reviewed source')
    return docs+imported

def chunks():
    from .chunking import chunks_for_parent
    return [chunk for parent in documents() for chunk in chunks_for_parent(parent,version='service-h3-v2')]

def expected():
    spec=manifest();model=json.loads(MODEL_FILE.read_text(encoding="utf-8"))
    from .chunking import specification_hash
    from .normalization import synonyms_hash
    return {"sources_sha256":{s["path"]:s["sha256"] for s in spec["sources"]},"version":spec["version"],"chunk_version":"service-h3-v2","chunking_sha256":specification_hash(),"normalization_sha256":synonyms_hash(),"model":model["model"],"revision":model["revision"],"dimension":384,"normalized":True,"imports_sha256":hashlib.sha256((DATA_DIR/"imports_manifest.json").read_bytes()).hexdigest() if (DATA_DIR/"imports_manifest.json").exists() else ""}

def build(*,activate=True,incremental=True):
    from .index_building import build_collection,read_previous
    from .retrieval_gate import atomic_json
    spec=build_collection(chunks(),expected(),'demoshop_service_',read_previous(POINTER),incremental=incremental)
    spec['documents']=len(documents())
    if activate:atomic_json(POINTER,spec)
    return spec


@lru_cache(maxsize=3)
def _lexical(fingerprint):
    docs=documents();index=Index(text_fields=["section","keywords","text"],vectorizer_params={"tokenizer":tokenize,"token_pattern":None,"lowercase":False});index.fit(docs)
    vocab,matrix,idf=build_tfidf([tokenize(chunk_blob(d)) for d in docs])
    return docs,index,vocab,matrix,idf

def _retrieve_unranked(query,*,method="vector",num_results=5):
    if method not in METHODS:raise ValueError("Unsupported knowledge retrieval")
    if method=='bm25_semantic':
        from .hybrid_lanes import fuse_lanes
        # The independent BM25 path must not depend on a dense model manifest.
        return fuse_lanes(query,docs=documents(),
            semantic_search=lambda q,k:_retrieve_unranked(q,method='semantic',num_results=k),
            keyword_search=lambda q,k:_retrieve_unranked(q,method='keyword',num_results=k),
            num_results=num_results)
    spec=expected();fingerprint=json.dumps(spec,sort_keys=True)
    docs,index,vocab,matrix,idf=_lexical(fingerprint);by_id={d["id"]:d for d in docs}
    pool=max(num_results*3,12)
    if method=="keyword":return index.search(query,num_results=num_results,boost_dict={"section":2,"keywords":2,"text":1})
    if method=="vector":
        q=embed_query(query,vocab,idf)
        if not np.any(q):return []
        sims=matrix@q
        return [{**docs[i],"cosine_sim":float(sims[i])} for i in np.argsort(-sims,kind="stable") if np.isfinite(sims[i]) and sims[i]>0][:num_results]
    if method in {"hybrid","semantic_hybrid"}:
        from app.hybrid import rrf_fuse
        lexical=_retrieve_unranked(query,method="keyword",num_results=pool)
        second=_retrieve_unranked(query,method="vector" if method=="hybrid" else "semantic",num_results=pool)
        if method=='semantic_hybrid':by_id.update({d['id']:d for d in second})
        return [{**by_id[did],"rrf_score":score} for did,score in rrf_fuse([[d["id"] for d in lexical],[d["id"] for d in second]])[:num_results]]
    from .active_index import read_pointer
    pointer=read_pointer('knowledge',POINTER)
    if any(pointer.get(k)!=v for k,v in spec.items()):raise ValueError("Stale service knowledge index")
    from app.semantic_store import client
    collection=client().get_collection(pointer["collection"],embedding_function=None)
    if collection.count()!=pointer["count"]:raise ValueError("Incomplete knowledge index")
    sources=manifest()['sources']
    from .document_import import approved_documents
    sources=sources+[{'document_id':d['policy_id'],'sha256':d['source_sha256']} for d in approved_documents(spec['version'],manifest()['effective_from'])]
    filters=[{'$and':[{'policy_id':s['document_id']},{'policy_version':spec['version']},{'source_sha256':s['sha256']}]} for s in sources]
    where={'$or':filters} if len(filters)>1 else filters[0]
    response=collection.query(query_embeddings=encode([query],query=True),where=where,n_results=min(pointer["count"],max(num_results*5,15)),include=["metadatas","distances"])
    result=[];seen=set()
    for part,distance in zip(response["metadatas"][0],response["distances"][0]):
        pid=part["parent_id"]
        if pid not in by_id:raise ValueError('Unreviewed service parent in current source')
        if pid not in seen:
            seen.add(pid);result.append({**by_id[pid],"cosine_sim":1-distance,"matched_chunk_id":part["id"],"index_version":pointer["index_version"],"embedding_model":pointer['model'],"embedding_revision":pointer['revision']})
        if len(result)>=num_results:break
    return result

def retrieve(query,*,method=None,num_results=5):
    from .normalization import normalize_terms
    from .settings import get_settings
    from .rerank import apply_rerank
    s=get_settings();query=normalize_terms(query);method=method or s.retrieval
    pool=max(num_results,s.rerank_candidate_pool) if s.rerank_enabled else num_results
    if method=='bm25_semantic' and s.rerank_enabled:pool=max(pool,s.bm25_candidate_pool)
    return apply_rerank(query,_retrieve_unranked(query,method=method,num_results=pool),top_k=num_results)


def is_service_query(query):
    from app.routing import analyze
    return analyze(query)['route'] in {'service','mixed'}

from app.service_evidence import search_evidence
