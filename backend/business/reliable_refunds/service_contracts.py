from pydantic import BaseModel,Field

class TicketCreate(BaseModel):
    model_config={"extra":"forbid","str_strip_whitespace":True}
    category:str
    subject:str=Field(min_length=2,max_length=100)
    body:str=Field(min_length=5,max_length=4000)
    idempotency_key:str=Field(min_length=1,max_length=128)
    order_id:int|None=None
    conversation_id:str|None=None
    explicit_confirm:bool=False

class TicketMessage(BaseModel):
    model_config={"extra":"forbid","str_strip_whitespace":True}
    body:str=Field(min_length=2,max_length=4000)
    nonce:str=Field(min_length=1,max_length=128)

class ReadNotification(BaseModel):notification_id:str=Field(min_length=1,max_length=200)
class SelectOrder(BaseModel):order_id:int
