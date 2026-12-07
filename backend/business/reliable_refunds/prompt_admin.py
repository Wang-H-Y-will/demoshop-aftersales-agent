"""Local reviewed version selection. Release content and business rules untouched."""
import json
from pathlib import Path
from .prompt_registry import PromptRegistry

def activate(root,name,version):
    root=Path(root).resolve();before=PromptRegistry(root)
    before.get(name,version)  # Validate registered target before any file write.
    path=root/"manifest.json";spec=json.loads(path.read_text(encoding="utf-8"))
    if spec["active"].get(name)==version:return {"changed":False,"restart_required":False}
    (root/"manifest.previous.json").write_bytes(path.read_bytes())
    spec["active"][name]=version;pending=root/"manifest.pending.json"
    pending.write_text(json.dumps(spec,ensure_ascii=False,indent=2),encoding="utf-8")
    pending.replace(path)
    return {"changed":True,"restart_required":True,"active":PromptRegistry(root).snapshot()}
