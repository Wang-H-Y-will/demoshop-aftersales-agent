import zipfile
from .base import ParsedDocument,ParserError

def parse(path):
    from docx import Document
    from docx.table import Table
    with zipfile.ZipFile(path) as archive:
        entries=archive.infolist()
        if sum(e.file_size for e in entries)>50_000_000 or any(e.file_size/max(e.compress_size,1)>100 for e in entries):
            raise ParserError('DOCX archive expansion budget exceeded')
    document=Document(path);parts=[]
    for item in document.iter_inner_content():
        if isinstance(item,Table):
            parts.extend(' | '.join(cell.text for cell in row.cells) for row in item.rows)
        else:
            style=item.style.name if item.style else ''
            prefix='#'*min(3,int(style[-1]))+' ' if style.startswith('Heading ') and style[-1:].isdigit() else ''
            parts.append(prefix+item.text)
    title=next((s.lstrip('# ').strip() for s in parts if s.strip()),path.stem)
    return ParsedDocument(str(path),path.stem,None,title,'\n'.join(parts),{'parser':'python-docx-text-v1','paragraphs':len(document.paragraphs),'tables':len(document.tables),'images_extracted':False})
