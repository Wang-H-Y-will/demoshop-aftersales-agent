"""One owned transcript across AI and human service. No refund authority here."""
import hashlib
import json
import uuid
from .business import BusinessError,canonical

STAFF_ID="STAFF001"
STAFF_LABEL="人工客服001"


class ServiceChat:
    def __init__(self,store):self.store=store

    def migrate(self):
        with self.store.transaction() as c:
            c.execute("CREATE TABLE IF NOT EXISTS service_chat_sessions (conversation_id TEXT PRIMARY KEY REFERENCES conversations(conversation_id),owner_user_id TEXT NOT NULL,mode TEXT NOT NULL DEFAULT 'ai',ticket_id TEXT REFERENCES support_tickets(ticket_id),staff_id TEXT NOT NULL,imported INTEGER NOT NULL DEFAULT 0,generation INTEGER NOT NULL DEFAULT 0)")
            c.execute("CREATE TABLE IF NOT EXISTS service_chat_links (ticket_id TEXT PRIMARY KEY REFERENCES support_tickets(ticket_id),conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),staff_id TEXT NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS service_chat_events (seq INTEGER PRIMARY KEY AUTOINCREMENT,event_id TEXT NOT NULL UNIQUE,conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),role TEXT NOT NULL,author_id TEXT NOT NULL,body TEXT NOT NULL,created_at TEXT,source_key TEXT NOT NULL,UNIQUE(conversation_id,source_key))")
            c.execute("CREATE TABLE IF NOT EXISTS service_chat_turns (conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),nonce TEXT NOT NULL,payload_hash TEXT NOT NULL,response_json TEXT NOT NULL,status_code INTEGER NOT NULL,PRIMARY KEY(conversation_id,nonce))")

    @staticmethod
    def emit(c,cid,role,actor,body,now,key):
        c.execute("INSERT OR IGNORE INTO service_chat_events(event_id,conversation_id,role,author_id,body,created_at,source_key) VALUES (?,?,?,?,?,?,?)",(uuid.uuid4().hex,cid,role,actor,str(body),now,key))

    def _owned(self,c,owner,cid):
        if not c.execute("SELECT 1 FROM conversations WHERE conversation_id=? AND owner_user_id=?",(cid,owner)).fetchone():raise BusinessError("conversation_not_accessible",404)
        return c.execute("SELECT * FROM service_chat_sessions WHERE conversation_id=? AND owner_user_id=?",(cid,owner)).fetchone()

    def initialized(self,owner,cid):
        with self.store.transaction() as c:
            row=self._owned(c,owner,cid)
            return bool(row and row["imported"])

    def ensure(self,owner,cid,history=()):
        with self.store.transaction() as c:
            row=self._owned(c,owner,cid)
            if row and row["imported"]:return
            c.execute("INSERT OR IGNORE INTO service_chat_sessions(conversation_id,owner_user_id,staff_id) VALUES (?,?,?)",(cid,owner,STAFF_ID))
            for index,m in enumerate(history):
                kind=getattr(m,"type","")
                if kind not in {"human","ai"} or not m.content or getattr(m,"tool_calls",None):continue
                body=m.content if isinstance(m.content,str) else canonical(m.content)
                self.emit(c,cid,"customer" if kind=="human" else "ai",owner if kind=="human" else "ai",body,None,"legacy:"+(getattr(m,"id",None) or str(index)))
            c.execute("UPDATE service_chat_sessions SET imported=1 WHERE conversation_id=?",(cid,))

    def state(self,owner,cid):
        with self.store.transaction() as c:
            row=self._owned(c,owner,cid)
            if not row:raise BusinessError("chat_not_initialized",409)
            result=dict(row)
            ticket=c.execute("SELECT status FROM support_tickets WHERE ticket_id=?",(row["ticket_id"],)).fetchone() if row["ticket_id"] else None
            result.update(staff_label=STAFF_LABEL,ticket_status=ticket[0] if ticket else None)
            return result

    def timeline(self,owner,cid,after=0,limit=200):
        state=self.state(owner,cid)
        with self.store.transaction() as c:
            rows=c.execute("SELECT seq,event_id,role,author_id,body,created_at FROM service_chat_events WHERE conversation_id=? AND seq>? ORDER BY seq LIMIT ?",(cid,after,limit+1)).fetchall()
        return {"conversation_id":cid,"mode":state["mode"],"staff_id":state["staff_id"],"staff_label":STAFF_LABEL,"ticket_id":state["ticket_id"],"ticket_status":state["ticket_status"],"events":[dict(r) for r in rows[:limit]],"cursor":rows[min(len(rows),limit)-1]["seq"] if rows else after,"has_more":len(rows)>limit}

    def handoff(self,owner,cid,*,category="other",order_id=None,existing_ticket=None):
        from .support import CATEGORIES
        if category not in CATEGORIES:raise BusinessError("invalid_ticket_content",422)
        with self.store.transaction() as c:
            row=self._owned(c,owner,cid)
            if not row:raise BusinessError("chat_not_initialized")
            if row["mode"]=="human":
                if existing_ticket and existing_ticket!=row["ticket_id"]:raise BusinessError("another_human_chat_active")
                return
            if order_id is not None:self.store._order(c,owner,order_id)
            ticket=c.execute("SELECT * FROM support_tickets WHERE ticket_id=? AND owner_user_id=?",(existing_ticket,owner)).fetchone() if existing_ticket else c.execute("SELECT * FROM support_tickets WHERE owner_user_id=? AND conversation_id=? AND status!='closed' ORDER BY created_at DESC LIMIT 1",(owner,cid)).fetchone()
            if existing_ticket and not ticket:raise BusinessError("ticket_not_accessible",404)
            now=self.store.clock().isoformat();generation=row["generation"]+1
            if ticket:
                tid=ticket["ticket_id"]
                link=c.execute("SELECT conversation_id FROM service_chat_links WHERE ticket_id=?",(tid,)).fetchone()
                if link and link[0]!=cid:raise BusinessError("ticket_linked_to_another_conversation")
            else:
                tid=uuid.uuid4().hex;key=f"chat-handoff:{cid}:{generation}"
                c.execute("INSERT INTO support_tickets VALUES (?,?,?,?,?,?,?,?,?,?,?)",(tid,owner,category,order_id,cid,"与客服001的会话","open",now,now,key,hashlib.sha256(key.encode()).hexdigest()))
                c.execute("INSERT INTO support_audit(ticket_id,event,actor_id,created_at,details) VALUES (?,?,?,?,?)",(tid,"human_chat_requested",owner,now,canonical({"staff_id":STAFF_ID})))
            c.execute("INSERT OR IGNORE INTO service_chat_links VALUES (?,?,?)",(tid,cid,STAFF_ID))
            # Restore old consultation messages without rewriting their facts or authors.
            order = "created_at, message_id" if self.store.is_postgres else "rowid"
            for m in c.execute(f"SELECT * FROM support_messages WHERE ticket_id=? ORDER BY {order}",(tid,)).fetchall():
                self.emit(c,cid,m["author_role"],m["author_id"],m["body"],m["created_at"],"support:"+m["message_id"])
            closed=bool(ticket and ticket["status"]=="closed")
            c.execute("UPDATE service_chat_sessions SET mode=?,ticket_id=?,generation=? WHERE conversation_id=?",("ai" if closed else "human",tid,generation,cid))
            self.emit(c,cid,"system","system","已恢复这次已结束的人工会话记录。当前可继续向智能客服提问。" if closed else "已转接人工客服001，等待客服接待。请直接在这里发送问题，客服回复会显示在同一聊天框中。",now,f"handoff:{generation}")

    def locate(self,owner,tid):
        with self.store.transaction() as c:
            ticket=c.execute("SELECT * FROM support_tickets WHERE ticket_id=? AND owner_user_id=?",(tid,owner)).fetchone()
            if not ticket:raise BusinessError("ticket_not_accessible",404)
            link=c.execute("SELECT conversation_id FROM service_chat_links WHERE ticket_id=?",(tid,)).fetchone()
            cid=link[0] if link else ticket["conversation_id"]
        return cid or self.store.conversation(owner)["conversation_id"]

    @staticmethod
    def on_message(c,ticket,role,actor,body,now,message_id):
        link=c.execute("SELECT * FROM service_chat_links WHERE ticket_id=?",(ticket["ticket_id"],)).fetchone()
        if link:ServiceChat.emit(c,link["conversation_id"],role,actor,body,now,"support:"+message_id)

    @staticmethod
    def on_close(c,tid,now):
        row=c.execute("SELECT * FROM service_chat_sessions WHERE ticket_id=? AND mode='human'",(tid,)).fetchone()
        if row:
            c.execute("UPDATE service_chat_sessions SET mode='ai' WHERE conversation_id=?",(row["conversation_id"],))
            ServiceChat.emit(c,row["conversation_id"],"system","system","人工会话已结束，已切回智能客服。聊天记录仍保留在这里。",now,"end:"+str(row["generation"]))

    def end(self,owner,cid):
        from .support import SupportStore
        state=self.state(owner,cid)
        if state["mode"]=="human":SupportStore(self.store).close(owner,state["ticket_id"])

    def send(self,owner,cid,body,nonce):
        from .support import SupportStore
        state=self.state(owner,cid)
        if state["mode"]!="human":raise BusinessError("human_chat_not_active")
        return SupportStore(self.store).message(state["ticket_id"],actor_id=owner,owner=owner,body=body,nonce="chat:"+nonce)

    def cached(self,owner,cid,nonce,payload):
        digest=hashlib.sha256(canonical(payload).encode()).hexdigest()
        with self.store.transaction() as c:
            self._owned(c,owner,cid)
            row=c.execute("SELECT * FROM service_chat_turns WHERE conversation_id=? AND nonce=?",(cid,nonce)).fetchone()
            if row:
                if row["payload_hash"]!=digest:raise BusinessError("idempotency_content_conflict")
                return json.loads(row["response_json"]),row["status_code"]
        return None

    def finish(self,owner,cid,nonce,payload,response,status=200,*,ai=False):
        with self.store.transaction() as c:
            self._owned(c,owner,cid);now=self.store.clock().isoformat()
            if ai:
                self.emit(c,cid,"customer",owner,payload["message"],now,"turn:"+nonce+":user")
                for index,m in enumerate(response.get("messages",[])):
                    self.emit(c,cid,"ai","ai",m["content"],now,"turn:"+nonce+":ai:"+str(index))
                if status>=400:self.emit(c,cid,"system","system",response.get("message","本轮智能回复未能完成，您仍可查单或转人工。"),now,"turn:"+nonce+":error")
            c.execute("INSERT OR IGNORE INTO service_chat_turns VALUES (?,?,?,?,?)",(cid,nonce,hashlib.sha256(canonical(payload).encode()).hexdigest(),canonical(response),status))

    def clear(self,owner,cid):
        with self.store.transaction() as c:
            row=self._owned(c,owner,cid)
            if row and row["mode"]=="human":raise BusinessError("end_human_chat_before_clear")
            c.execute("DELETE FROM service_chat_events WHERE conversation_id=?",(cid,))
            c.execute("DELETE FROM service_chat_turns WHERE conversation_id=?",(cid,))

    def staff_transcript(self,tid,after=0):
        with self.store.transaction() as c:
            row=c.execute("SELECT l.conversation_id,t.owner_user_id FROM service_chat_links l JOIN support_tickets t ON l.ticket_id=t.ticket_id WHERE l.ticket_id=?",(tid,)).fetchone()
        return self.timeline(row["owner_user_id"],row["conversation_id"],after) if row else None

    def model_context(self,owner,cid,*,budget=6500):
        """Read owned human-service turns as quoted data, never as verified facts.

        Rebuilt from durable events on each model call, including after restart.
        Whole customer/reply groups are kept; exceptions are never string-sliced.
        Nothing is inserted into LangGraph history or back into business facts.
        """
        with self.store.transaction() as c:
            state=self._owned(c,owner,cid)
            if not state:return None
            rows=c.execute("SELECT e.seq,e.event_id,e.role,e.author_id,e.body,e.created_at,m.ticket_id,t.order_id FROM service_chat_events e JOIN support_messages m ON e.source_key='support:'||m.message_id JOIN support_tickets t ON t.ticket_id=m.ticket_id WHERE e.conversation_id=? AND t.owner_user_id=? ORDER BY e.seq DESC LIMIT 201",(cid,owner)).fetchall()
        if not rows:return None
        clipped=len(rows)>200;events=[dict(r) for r in reversed(rows[:200])]
        groups=[]
        for event in events:
            if not groups or event["role"]=="customer" or event["ticket_id"]!=groups[-1][-1]["ticket_id"]:groups.append([])
            groups[-1].append(event)
        result={"kind":"human_service_context","authority":"conversation_only_not_verified_order_facts_or_user_consent","conversation_id":cid,"mode":state["mode"],"events":[],"omitted_messages":len(events),"earlier_messages_not_loaded":clipped}
        for group in reversed(groups):
            candidate={**result,"events":group+result["events"],"omitted_messages":result["omitted_messages"]-len(group)}
            if len(canonical(candidate))>budget:break
            result=candidate
        result["truncated"]=bool(result["omitted_messages"] or clipped)
        # Tiny budgets must not silently present an older exchange as the latest.
        return result if len(canonical(result))<=budget else None
