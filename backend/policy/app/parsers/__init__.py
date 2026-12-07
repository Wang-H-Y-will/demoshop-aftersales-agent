from pathlib import Path
import hashlib
from .base import ParsedDocument,ParserError

def parse_file(path):
    path=Path(path).resolve()
    try:
        if not path.is_file() or not 0<path.stat().st_size<=10_000_000:raise ParserError('Missing, empty or oversized text document')
        if path.suffix.lower()=='.md':from .markdown import parse
        elif path.suffix.lower()=='.pdf':from .pdf import parse
        elif path.suffix.lower()=='.docx':from .docx import parse
        else:raise ParserError('Only Markdown, text PDF and DOCX are accepted')
        value=parse(path)
        if not value.body.strip() or len(value.body)>200_000 or value.body.count('\ufffd')/max(len(value.body),1)>.02:
            raise ParserError('Empty or low quality extracted text; OCR is not enabled')
        value.raw_sha256=hashlib.sha256(path.read_bytes()).hexdigest()
        return value
    except ParserError:raise
    except Exception as exc:raise ParserError('Document parsing failed: '+type(exc).__name__) from None
