"""Copy-on-write semantic generations; reuse vectors, never mutate active ones."""
import hashlib,json,uuid
import numpy as np

def build_collection(parts,spec,prefix,previous=None,*,incremental=False):
    from .semantic_store import client
    from .embeddings import encode
    fingerprint=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:24]
    reusable={};same=False
    if previous:
        compatible=all(previous.get(k)==spec.get(k) for k in ('model','revision','dimension','chunk_version','chunking_sha256','normalization_sha256'))
        if compatible:
            try:
                old=client().get_collection(previous['collection'],embedding_function=None)
                records=old.get(include=['embeddings','metadatas','documents'])
                reusable={key:(records['embeddings'][i],records['metadatas'][i],records['documents'][i]) for i,key in enumerate(records['ids'])}
                same=all(previous.get(k)==v for k,v in spec.items()) and set(reusable)=={p['id'] for p in parts} and all(reusable[p['id']][1]==p and reusable[p['id']][2]==p['text'] for p in parts)
                if same and incremental:return {**previous,'encoded_chunks':0,'reused_chunks':len(parts),'metadata_rows_written':0,'unchanged':True}
            except Exception:reusable={}
    if not incremental:reusable={}
    encoded=[];vectors={};reuse_count=0
    for p in parts:
        old=reusable.get(p['id'])
        if old and old[2]==p['text'] and old[1].get('section')==p['section']:
            vector=np.asarray(old[0])
            if vector.shape==(spec['dimension'],) and np.isfinite(vector).all():vectors[p['id']]=vector.tolist();reuse_count+=1;continue
        encoded.append(p)
    if encoded:
        for p,vector in zip(encoded,encode([p['section']+'\n'+p['text'] for p in encoded])):vectors[p['id']]=vector
    name=prefix+fingerprint+'_'+uuid.uuid4().hex[:8]
    collection=client().create_collection(name,embedding_function=None,metadata={'hnsw:space':'cosine'})
    if parts:collection.upsert(ids=[p['id'] for p in parts],embeddings=[vectors[p['id']] for p in parts],documents=[p['text'] for p in parts],metadatas=parts)
    if set(collection.get()['ids'])!={p['id'] for p in parts}:raise ValueError('Incomplete candidate collection')
    return {**spec,'index_version':fingerprint,'collection':name,'count':collection.count(),'encoded_chunks':len(encoded),
            'reused_chunks':reuse_count,'metadata_rows_written':len(parts),'unchanged':False}

def read_previous(path):
    try:return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return None
