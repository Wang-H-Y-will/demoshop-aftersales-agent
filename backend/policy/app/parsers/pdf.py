from .base import ParsedDocument,ParserError

def parse(path):
    from pypdf import PdfReader
    reader=PdfReader(path,strict=True)
    if reader.is_encrypted or len(reader.pages)>100:raise ParserError('Encrypted/oversized PDF is not accepted')
    values=[]
    for page in reader.pages:
        # Bound decompressed content before text extraction; no image/OCR path.
        stream=page.get_contents()
        if stream and len(stream.get_data())>5_000_000:raise ParserError('PDF page content exceeds text extraction budget')
        values.append(page.extract_text() or '')
    return ParsedDocument(str(path),path.stem,None,path.stem,'\n\n'.join(values),
                          {'parser':'pypdf-text-v1','pages':len(values),'layout_requires_review':True,'ocr':False})
