"""Reviewed capability consistency gate, before indexing or generation.

This checks explicit documentation contradictions, not universal semantic truth.
Archived sources stay available as historical evidence and are not rewritten.
"""
import json
import re

class SourceConflict(ValueError):
    def __init__(self,details):
        self.details=details
        super().__init__(json.dumps(details,ensure_ascii=True))

def check_sources(spec,directory):
    attachment=spec.get('capabilities',{}).get('customer_attachments',{})
    if not attachment.get('available'):return
    failures=[]
    for source in spec['sources']:
        text=(directory/source['path']).read_text(encoding='utf-8');cid=None
        for line in text.splitlines():
            title=re.match(r'## ((?:SVC|CAT)-\d{3})',line)
            if title:cid=title[1]
            if re.search(r'附件上传(?:和设备检测接口|接口|功能)?(?:尚未|未|没有)(?:接通|接入|开放)|(?:当前|目前|现阶段).*不支持(?:图片|附件|文件)上传',line) and not re.search(r'旧版|旧资料|曾经',line):
                failures.append({'source':source['path'],'clause_id':cid,'reason':'attachment_capability_conflict'})
    if failures:raise SourceConflict({'stage':'knowledge_consistency','reason':'conflicting_source_capability','conflicts':failures})
