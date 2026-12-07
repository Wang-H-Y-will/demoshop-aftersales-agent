"""Clause-level diffs, incremental embedding computation, full-snapshot publish."""
import hashlib,json

def clause_manifest(docs,chunks):
    return {'schema_version':2,'entries':[{'clause_id':p['clause_id'],'source':p['source'],
        'clause_sha256':hashlib.sha256(json.dumps({k:p[k] for k in ('section','text','keywords')},sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
        'chunk_ids':[c['id'] for c in chunks if c['parent_id']==p['id']]} for p in docs]}

def diff_sources(previous,current_docs):
    old={e['clause_id']:e['clause_sha256'] for e in (previous or {}).get('entries',[])}
    new={e['clause_id']:e['clause_sha256'] for e in clause_manifest(current_docs,[])['entries']}
    return {kind:sorted(ids) for kind,ids in [('added',set(new)-set(old)),('removed',set(old)-set(new)),
        ('changed',{k for k in old.keys()&new.keys() if old[k]!=new[k]}),('unchanged',{k for k in old.keys()&new.keys() if old[k]==new[k]})]}

def affected_chunk_ids(diff,previous_entries):
    return {key for e in previous_entries for key in e['chunk_ids'] if e['clause_id'] in set(diff['changed']+diff['removed'])}

def incremental_rebuild(*,force_full=False):
    from .rebuild_index import rebuild
    return rebuild(incremental=not force_full)
