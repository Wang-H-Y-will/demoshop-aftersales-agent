"""Normalize provably valid citation syntax; never invent a missing authority."""
import hashlib
import re


def validate(answer,docs):
    by_id={d['clause_id']:d for d in docs};changes=[];issues=[]
    def replacement(match):
        payload=match[1].strip();ids=re.findall(r'(?:POL|SVC|CAT)-\d{3}',payload)
        if not ids:return match[0]
        if any(cid not in by_id for cid in ids):issues.append('unknown_citations');return match[0]
        residue=re.sub(r'(?:POL|SVC|CAT)-\d{3}','',payload)
        version=re.search(r'(?:版本|version|v)\s*(\d+\.\d+(?:\.\d+)?)',residue,re.I)
        if version:
            if any(by_id[cid]['policy_version']!=version[1] for cid in ids):issues.append('citation_version_mismatch');return match[0]
            residue=residue.replace(version[0],'')
        section=re.search(r'(\d+\.\d+)',residue)
        if section and len(ids)==1:
            if not re.search(r'^###\s+'+re.escape(section[1])+r'(?:\s|$)',by_id[ids[0]]['text'],re.M):issues.append('unknown_subsection');return match[0]
            residue=residue.replace(section[1],'')
        if re.sub(r'[\s,，、;；§：:]','',residue):issues.append('malformed_citations');return match[0]
        normalized=' '.join('['+cid+']' for cid in ids)
        if normalized!=match[0]:changes.append({'ids':ids,'kind':'syntax_only'})
        return normalized
    normalized=re.sub(r'[\[【]([^\]】\n]{1,100})[\]】]',replacement,answer)
    cited=set(re.findall(r'\[((?:POL|SVC|CAT)-\d{3})\]',normalized))
    if not cited:issues.append('missing_citations')
    if not cited<=set(by_id):issues.append('unknown_citations')
    if re.search(r'02-1234-5678|Zakard|3 business days',normalized,re.I):issues.append('forbidden_legacy_content')
    reason=next(iter(dict.fromkeys(issues)),None)
    return normalized,{'accepted':not issues,'stage':'citation','reason':reason,'all_reasons':list(dict.fromkeys(issues)),'cited_clause_ids':sorted(cited),'unknown_clause_ids':sorted(cited-set(by_id)),'normalization_applied':bool(changes),'original_answer_sha256':hashlib.sha256(answer.encode()).hexdigest(),'repairs_attempted':0}
