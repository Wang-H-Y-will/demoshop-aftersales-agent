from dataclasses import dataclass,field

class ParserError(ValueError):pass

@dataclass
class ParsedDocument:
    source_path:str
    document_id:str
    clause_id:str|None
    title:str
    body:str
    metadata:dict=field(default_factory=dict)
    raw_sha256:str=''
