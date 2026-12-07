from .base import ParsedDocument

def parse(path):
    value=path.read_text(encoding='utf-8-sig')
    title=next((line.lstrip('# ').strip() for line in value.splitlines() if line.strip()),path.stem)
    return ParsedDocument(str(path),path.stem,None,title,value,{'parser':'markdown-v1'})
