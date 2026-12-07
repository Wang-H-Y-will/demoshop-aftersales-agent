"""Optional explicit rates; never fetch/infer prices or treat unknown as free."""
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
from functools import lru_cache
import json
from pathlib import Path

PATH=Path(__file__).resolve().parents[1]/"data/model_pricing.json"

@lru_cache(maxsize=4)
def rates(path=PATH):
    value=json.loads(path.read_text(encoding="utf-8"))
    if set(value)!={"schema_version","prices","notice"} or value["schema_version"]!=1:raise ValueError("Invalid pricing configuration")
    return value["prices"]

def snapshot(model,path=PATH):
    try:
        value=rates(path).get(model)
        if value is None:return None
        required={"currency","version","effective_from","input_per_million","cached_input_per_million","output_per_million"}
        if set(value)!=required or not all(isinstance(value[k],str) for k in required):raise ValueError()
        if datetime.fromisoformat(value["effective_from"]).date()>datetime.now(timezone.utc).date():return None
        for key in ("input_per_million","cached_input_per_million","output_per_million"):
            rate=Decimal(value[key])
            if not rate.is_finite() or rate<0:raise ValueError()
        return dict(value)
    except (OSError,ValueError,TypeError,InvalidOperation):return {"invalid":True}

def estimate(usage,price):
    if usage.get("usage_state")=="simulated":return {"cost_amount":None,"cost_state":"simulated"}
    if usage.get("usage_state")!="reported":return {"cost_amount":None,"cost_state":"unknown_usage"}
    if not price:return {"cost_amount":None,"cost_state":"unpriced"}
    if price.get("invalid"):return {"cost_amount":None,"cost_state":"invalid_price_configuration"}
    ins,outs,cached=(usage.get(k) for k in ("input_tokens","output_tokens","cached_input_tokens"))
    if cached is None:
        if price["input_per_million"]!=price["cached_input_per_million"]:return {"cost_amount":None,"cost_state":"unknown_cache_usage"}
        cached=0
    if cached>ins:return {"cost_amount":None,"cost_state":"invalid_cache_usage"}
    amount=((ins-cached)*Decimal(price["input_per_million"])+cached*Decimal(price["cached_input_per_million"])+outs*Decimal(price["output_per_million"]))/Decimal(1000000)
    return {"cost_amount":format(amount.normalize(),"f"),"cost_currency":price["currency"],"cost_state":"estimated","price_version":price["version"]}
