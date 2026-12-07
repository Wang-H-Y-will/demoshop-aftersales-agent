"""Measured, sentence-bounded child chunks; complete parents stay authoritative."""
import hashlib,json,re,statistics,unicodedata

def specification_hash():
    from .settings import get_settings
    s=get_settings()
    return hashlib.sha256(json.dumps({k:getattr(s,k) for k in type(s).model_fields if k.startswith('chunk_')},sort_keys=True).encode()).hexdigest()

def split_by_headings(parent_text):
    parts=re.split(r'(?=^### )',parent_text,flags=re.M)
    return [{'title':part.split('\n',1)[0][4:] if part.startswith('### ') else '',
             'body':part.strip(),'heading_level':3 if part.startswith('### ') else 2} for part in parts if part.strip()]

def split_long_block(block,*,max_chars,overlap_chars):
    if max_chars<1 or not 0<=overlap_chars<max_chars:raise ValueError('Invalid chunk sizes')
    text=block['body']
    # Decimal points, identifiers and words are never split. Unbreakable units
    # may exceed the soft bound and are reported, never silently truncated.
    units=re.findall(r'.*?(?:[。！？；\n]|[.!?](?=\s)|$)',text,flags=re.S)
    units=[u for u in units if u];groups=[];current=[];overlap=0
    for unit in units:
        if current and len(''.join(current))+len(unit)>max_chars:
            groups.append({**block,'body':''.join(current).strip(),'overlap_chars':overlap})
            tail=[]
            for item in reversed(current[:-1] if len(current)==1 else current):
                if len(''.join(tail))+len(item)>overlap_chars:break
                tail.insert(0,item)
            if len(tail)==len(current):tail=[]
            current=tail;overlap=len(''.join(tail))
            if overlap+len(unit)>max_chars:current=[];overlap=0
        current.append(unit)
    if current:groups.append({**block,'body':''.join(current).strip(),'overlap_chars':overlap})
    return groups or [{**block,'overlap_chars':0}]

def attach_neighbors(chunks,*,neighbor_count=1):
    for i,chunk in enumerate(chunks):
        chunk.update(prev_chunk_id=chunks[i-1]['id'] if i else '',next_chunk_id=chunks[i+1]['id'] if i+1<len(chunks) else '',
                     neighbor_refs=json.dumps([{'id':c['id'],'title':c.get('heading','')} for j,c in enumerate(chunks) if j!=i and abs(j-i)<=neighbor_count],ensure_ascii=False))
    return chunks

def chunks_for_parent(parent,*,version):
    from .settings import get_settings
    s=get_settings();parts=[]
    for section in split_by_headings(parent['text']):
        parts.extend(split_long_block(section,max_chars=s.chunk_max_chars,overlap_chars=s.chunk_overlap_chars))
    merged=[]
    for part in parts:
        if merged and len(merged[-1]['body'])<s.chunk_min_chars and len(merged[-1]['body'])+len(part['body'])+1<=s.chunk_max_chars:
            previous=merged.pop();part={**part,'body':previous['body']+'\n'+part['body'],'overlap_chars':previous.get('overlap_chars',0)}
        merged.append(part)
    result=[]
    for i,part in enumerate(merged):
        identity=hashlib.sha256((part['title']+'\n'+part['body']).encode()).hexdigest()[:16]
        result.append({**parent,'id':f"{parent['id']}:{i}:{identity}",'parent_id':parent['id'],'text':part['body'],
                       'heading':part['title'],'chunk_version':version,'overlap_chars':part.get('overlap_chars',0)})
    return attach_neighbors(result,neighbor_count=s.chunk_neighbor_context)

def profile_chunks(chunks):
    from .settings import get_settings
    s=get_settings();sizes=[len(c['text']) for c in chunks];seen={};duplicates=[]
    for c in chunks:
        key=re.sub(r'\s','',unicodedata.normalize('NFKC',c['text']))
        if key in seen:duplicates.append({'id':c['id'],'same_as':seen[key]})
        else:seen[key]=c['id']
    def category(predicate):
        ids=[c['id'] for c in chunks if predicate(len(c['text']))]
        return {'count':len(ids),'ratio':len(ids)/len(chunks) if chunks else 0,'ids':ids}
    return {'chunk_count':len(chunks),'char_count':{'min':min(sizes,default=0),'median':statistics.median(sizes) if sizes else 0,'mean':statistics.mean(sizes) if sizes else 0,'max':max(sizes,default=0),'total':sum(sizes)},
            'long_chunks':category(lambda n:n>s.chunk_long_chars),'over_soft_max':category(lambda n:n>s.chunk_max_chars),'tiny_chunks':category(lambda n:n<s.chunk_tiny_chars),
            'empty_chunks':[c['id'] for c in chunks if not c['text'].strip()],'duplicate_text_chunks':duplicates,
            'overlap_total_chars':sum(c.get('overlap_chars',0) for c in chunks),
            'thresholds':{k:getattr(s,'chunk_'+k) for k in ('max_chars','min_chars','overlap_chars','long_chars','tiny_chars')}}
