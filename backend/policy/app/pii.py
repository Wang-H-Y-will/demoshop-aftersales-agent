"""Conservative context-aware PII detection; audit records contain no raw values."""
from dataclasses import replace
import re

class PIIBlockedError(ValueError):pass

PATTERNS={
 'phone':re.compile(r'(?<!\d)1[3-9]\d{9}(?!\d)'),
 'email':re.compile(r'[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+'),
 'id_card':re.compile(r'(?:身份证|公民身份号码)\s*[:：]?\s*(?P<value>\d{17}[\dXx])(?!\d)'),
 'bank_card':re.compile(r'(?:银行卡|开户卡号|银行账号|卡号)\s*[:：]?\s*(?P<value>\d{16,19})(?!\d)'),
 'address':re.compile(r'(?:收货地址|家庭住址|详细地址)\s*[:：]\s*(?P<value>[^\n。；]{5,100})')}

def scan_pii(text):
    results=[]
    for kind,pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            span=match.span('value') if 'value' in pattern.groupindex else match.span()
            # Explicit order identifiers are not phone/card fields.
            if kind=='phone' and re.search(r'订单(?:号|编号)?\s*[:：]?\s*$',text[max(0,span[0]-12):span[0]]):continue
            results.append({'type':kind,'span':span})
    return sorted(results,key=lambda r:r['span'])

def redact_text(text,matches,keep):
    # An address can contain a phone/email. Merge overlapping spans so masking
    # the inner value never accidentally leaves the outer private address intact.
    ranges=[]
    for item in sorted(matches,key=lambda m:(m['span'][0],-m['span'][1])):
        start,end=item['span']
        if ranges and start<ranges[-1]['end']:
            ranges[-1]['end']=max(end,ranges[-1]['end']);ranges[-1]['types'].add(item['type'])
        else:ranges.append({'start':start,'end':end,'types':{item['type']}})
    for item in reversed(ranges):
        start,end=item['start'],item['end'];value=text[start:end]
        preserve=keep if len(value)>2*keep else 0
        masked=value[:preserve]+'[REDACTED:'+','.join(sorted(item['types']))+']'+(value[-preserve:] if preserve else '')
        text=text[:start]+masked+text[end:]
    return text

def apply_pii_policy(doc,policy='mask',*,keep=1):
    if policy not in ('mask','tag','reject') or not 0<=keep<=2:raise ValueError('Invalid PII policy')
    matches=scan_pii(doc.body)
    title_matches=scan_pii(doc.title)
    if policy=='reject' and (matches or title_matches):raise PIIBlockedError('Sensitive data detected; import rejected')
    body=doc.body
    if policy=='mask':
        body=redact_text(body,matches,keep)
    metadata={**doc.metadata,'pii_policy':policy,'pii_redactions':[{'type':m['type'],'span':m['span'],'field':field,'action':policy} for field,values in [('body',matches),('title',title_matches)] for m in values],
              'requires_pii_review':bool((matches or title_matches) and policy=='tag')}
    # Title can also contain an email/phone; mask it with the same detector.
    title=doc.title
    if policy=='mask':
        title=redact_text(title,title_matches,0)
    return replace(doc,body=body,title=title,metadata=metadata)
