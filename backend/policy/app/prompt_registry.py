"""Local, immutable prompt releases. No remote editing or silent fallback."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from string import Formatter


class PromptConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class Prompt:
    id: str
    version: str
    sha256: str
    text: str
    variables: tuple[str,...]

    def render(self,**values):
        if set(values)!=set(self.variables):
            raise PromptConfigurationError("Prompt variable contract mismatch: "+self.id)
        return self.text.format(**values) if self.variables else self.text

    def metadata(self):
        return {"id":self.id,"version":self.version,"sha256":self.sha256}


class PromptRegistry:
    def __init__(self,root):
        self.root=Path(root).resolve();self.releases={}
        try:
            spec=json.loads((self.root/"manifest.json").read_text(encoding="utf-8"))
            if set(spec)!={"schema_version","active","releases"} or spec["schema_version"]!=1:raise ValueError()
            if not isinstance(spec["active"],dict) or not spec["active"]:raise ValueError()
            for release in spec["releases"]:
                if set(release)!={"id","version","path","sha256","variables"}:raise ValueError()
                name,version=release["id"],release["version"]
                if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}",name) or not re.fullmatch(r"\d+\.\d+\.\d+",version):raise ValueError()
                relative=Path(release["path"]);path=(self.root/relative).resolve()
                if relative.is_absolute() or not path.is_relative_to(self.root):raise ValueError()
                raw=path.read_bytes();sha=hashlib.sha256(raw).hexdigest()
                if sha!=release["sha256"]:raise ValueError()
                text=raw.decode("utf-8");fields=[]
                for _,field,format_spec,conversion in Formatter().parse(text):
                    if field is not None:
                        if not field.isidentifier() or format_spec or conversion:raise ValueError()
                        fields.append(field)
                variables=release["variables"]
                if not isinstance(variables,list) or any(not isinstance(v,str) for v in variables) or len(variables)!=len(set(variables)) or set(fields)!=set(variables):raise ValueError()
                if (name,version) in self.releases:raise ValueError()
                self.releases[name,version]=Prompt(name,version,sha,text,tuple(variables))
            self.active={name:self.releases[name,version] for name,version in spec["active"].items()}
        except (OSError,ValueError,TypeError,KeyError,UnicodeError):
            raise PromptConfigurationError("Invalid prompt manifest, resource, hash or variable contract") from None

    def get(self,name,version=None):
        try:return self.active[name] if version is None else self.releases[name,version]
        except KeyError:raise PromptConfigurationError("Unregistered prompt role/version") from None

    def snapshot(self):
        roles=[self.active[name].metadata() for name in sorted(self.active)]
        sha=hashlib.sha256(json.dumps(roles,sort_keys=True).encode()).hexdigest()
        return {"bundle_sha256":sha,"roles":roles}


@lru_cache(maxsize=1)
def registry():
    return PromptRegistry(Path(__file__).resolve().parent/"prompts")
