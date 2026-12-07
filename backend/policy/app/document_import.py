"""Local operator import: parse -> normalize -> redact -> review -> index.

No upload endpoint, arbitrary-path API, OCR or customer attachment integration.
Raw originals are private local archives, never embeddings or model context.
"""
from pathlib import Path
from dataclasses import asdict,replace
import argparse,hashlib,json,re,shutil,unicodedata
from .config import DATA_DIR
from .parsers import parse_file,ParserError
from .pii import apply_pii_policy,PIIBlockedError,scan_pii
from .retrieval_gate import atomic_json

def import_file(path,*,document_id,clause_id,reviewed=False,policy=None):
    from .settings import get_settings
    s=get_settings()
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,60}',document_id) or not re.fullmatch(r'(SVC|CAT)-\d{3}',clause_id):raise ValueError('Explicit safe document and service/catalog clause identity required')
    if scan_pii(document_id):raise PIIBlockedError('Document identity must not contain private contact data')
    doc=parse_file(path);original=doc.raw_sha256
    body='\n'.join(re.sub(r'[ \t]+',' ',line) for line in unicodedata.normalize('NFKC',doc.body).splitlines())
    doc=replace(doc,document_id=document_id,clause_id=clause_id,body=body)
    if s.pii_scan_enabled:doc=apply_pii_policy(doc,policy or s.pii_policy,keep=s.pii_mask_keep)
    elif reviewed:raise PIIBlockedError('Formal imports require PII scanning')
    if reviewed and doc.metadata.get('requires_pii_review'):raise PIIBlockedError('Tagged private data cannot enter published knowledge; redact or reject it first')
    root=DATA_DIR/'imports'/document_id/original;root.mkdir(parents=True,exist_ok=True)
    destination=root/('source'+Path(path).suffix.lower())
    if not destination.exists():shutil.copy2(path,destination)
    elif hashlib.sha256(destination.read_bytes()).hexdigest()!=original:raise ValueError('Immutable source archive mismatch')
    # Archive location is internal, replacing the caller's possibly personal path.
    doc=replace(doc,source_path=destination.relative_to(DATA_DIR).as_posix())
    payload=asdict(doc);payload['review_status']='approved' if reviewed else 'needs_review'
    normalized_sha=hashlib.sha256(doc.body.encode()).hexdigest();payload['normalized_sha256']=normalized_sha
    processed=root/(normalized_sha+'.json');atomic_json(processed,payload)
    if reviewed:
        from .knowledge import documents
        known={p['clause_id']:p['policy_id'] for p in documents()}
        if clause_id in known and known[clause_id]!=document_id:raise ValueError('Clause identity already belongs to another reviewed document')
        registry_path=DATA_DIR/'imports_manifest.json'
        registry=json.loads(registry_path.read_text(encoding='utf-8')) if registry_path.exists() else {'schema_version':1,'entries':[]}
        registry['entries']=[e for e in registry['entries'] if e['document_id']!=document_id]
        registry['entries'].append({'document_id':document_id,'clause_id':clause_id,'processed_path':processed.relative_to(DATA_DIR).as_posix(),
            'processed_sha256':hashlib.sha256(processed.read_bytes()).hexdigest(),'raw_sha256':original,'normalized_sha256':normalized_sha})
        atomic_json(registry_path,registry)
    return {'document_id':document_id,'clause_id':clause_id,'review_status':payload['review_status'],'raw_sha256':original,
            'normalized_sha256':normalized_sha,'pii_count':len(doc.metadata.get('pii_redactions',[])),'artifact':processed.relative_to(DATA_DIR).as_posix()}

def approved_documents(version,effective_from):
    registry=DATA_DIR/'imports_manifest.json'
    if not registry.exists():return []
    entries=json.loads(registry.read_text(encoding='utf-8'))['entries'];result=[]
    for e in entries:
        processed=(DATA_DIR/e['processed_path']).resolve()
        if not processed.is_relative_to((DATA_DIR/'imports').resolve()):raise ValueError('Invalid imported document path')
        if hashlib.sha256(processed.read_bytes()).hexdigest()!=e['processed_sha256']:raise ValueError('Imported normalized document changed after review')
        d=json.loads(processed.read_text(encoding='utf-8'));raw=(DATA_DIR/d['source_path']).resolve()
        if not raw.is_relative_to((DATA_DIR/'imports').resolve()) or hashlib.sha256(raw.read_bytes()).hexdigest()!=e['raw_sha256']:raise ValueError('Imported raw source fingerprint mismatch')
        if d['review_status']!='approved' or d['metadata'].get('requires_pii_review'):raise ValueError('Unapproved import')
        if hashlib.sha256(d['body'].encode()).hexdigest()!=e['normalized_sha256']:raise ValueError('Normalized content fingerprint mismatch')
        result.append({'id':e['document_id']+':'+version+':'+e['clause_id'],'clause_id':e['clause_id'],'section':e['clause_id']+'：'+d['title'],
            'keywords':d['title'],'text':d['body'],'source':'data/'+d['source_path'],'policy_id':e['document_id'],'policy_version':version,
            'effective_from':effective_from,'source_sha256':e['raw_sha256'],'normalized_sha256':e['normalized_sha256'],
            'document_type':'service' if e['clause_id'].startswith('SVC') else 'catalog','authority':'reviewed_reference_not_refund_authorization','workflow_available':False})
    if len({p['clause_id'] for p in result})!=len(result):raise ValueError('Duplicate imported clause identities')
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('path');p.add_argument('--document-id',required=True);p.add_argument('--clause-id',required=True)
    p.add_argument('--reviewed',action='store_true');p.add_argument('--pii-policy',choices=['mask','tag','reject'])
    a=p.parse_args();print(json.dumps(import_file(a.path,document_id=a.document_id,clause_id=a.clause_id,reviewed=a.reviewed,policy=a.pii_policy)))

if __name__=='__main__':main()
