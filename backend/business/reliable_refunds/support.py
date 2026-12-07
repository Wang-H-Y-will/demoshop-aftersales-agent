"""Owned service cases and public staff replies; never grant refund eligibility."""
import hashlib
import json
import uuid
from .business import BusinessError,canonical

CATEGORIES={"order":"订单咨询","refund":"退款咨询","verification":"订单信息核实","delivery":"物流问题咨询","exchange":"换货咨询","repair":"维修咨询","complaint":"投诉建议","other":"其他问题"}
STATUSES={"open":"等待客服回复","in_progress":"客服处理中","waiting_customer":"等待您补充","resolved":"已回复待确认","closed":"已关闭"}


class SupportStore:
    def __init__(self,store):self.store=store

    def migrate(self):
        with self.store.transaction() as c:
            c.execute("CREATE TABLE IF NOT EXISTS support_tickets (ticket_id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, category TEXT NOT NULL, order_id INTEGER REFERENCES purchases(order_id), conversation_id TEXT, subject TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, idempotency_key TEXT NOT NULL, payload_hash TEXT NOT NULL, UNIQUE(owner_user_id,idempotency_key))")
            c.execute("CREATE TABLE IF NOT EXISTS support_messages (message_id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES support_tickets(ticket_id), author_role TEXT NOT NULL, author_id TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL, client_nonce TEXT NOT NULL, UNIQUE(ticket_id,client_nonce))")
            c.execute("CREATE TABLE IF NOT EXISTS support_audit (id INTEGER PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES support_tickets(ticket_id), event TEXT NOT NULL, actor_id TEXT NOT NULL, created_at TEXT NOT NULL, details TEXT NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS notification_reads (owner_user_id TEXT NOT NULL, notification_id TEXT NOT NULL, read_at TEXT NOT NULL, PRIMARY KEY(owner_user_id,notification_id))")

    def _ticket(self,c,ticket_id,owner=None):
        row=c.execute("SELECT * FROM support_tickets WHERE ticket_id=?"+(" AND owner_user_id=?" if owner else ""),(ticket_id,owner) if owner else (ticket_id,)).fetchone()
        if not row:raise BusinessError("ticket_not_accessible",404)
        return dict(row)

    def _detail(self,c,row):
        order = "created_at, message_id" if self.store.is_postgres else "rowid"
        return {**row,"category_label":CATEGORIES[row["category"]],"status_label":STATUSES[row["status"]],
                "messages":[dict(m) for m in c.execute(f"SELECT message_id,author_role,author_id,body,created_at FROM support_messages WHERE ticket_id=? ORDER BY {order}",(row["ticket_id"],))]}

    def detail(self,ticket_id,owner=None):
        with self.store.transaction() as c:return self._detail(c,self._ticket(c,ticket_id,owner))

    def list(self,owner=None,queue="all"):
        if queue not in {"all","active","resolved"}:raise BusinessError("invalid_ticket_filter",422)
        with self.store.transaction() as c:
            rows=c.execute("SELECT t.*,(SELECT count(*) FROM support_messages m WHERE m.ticket_id=t.ticket_id) AS message_count FROM support_tickets t"+(" WHERE owner_user_id=?" if owner else "")+" ORDER BY updated_at DESC",(owner,) if owner else ()).fetchall()
            return [{**dict(r),"category_label":CATEGORIES[r["category"]],"status_label":STATUSES[r["status"]]} for r in rows if queue=="all" or (r["status"] not in {"resolved","closed"})==(queue=="active")][:200]

    def create(self,owner,*,category,subject,body,idempotency_key,order_id=None,conversation_id=None):
        subject,body=subject.strip(),body.strip()
        if category not in CATEGORIES or not 2<=len(subject)<=100 or not 5<=len(body)<=4000 or not 1<=len(idempotency_key)<=128:
            raise BusinessError("invalid_ticket_content",422)
        payload=canonical({"category":category,"subject":subject,"body":body,"order_id":order_id,"conversation_id":conversation_id})
        digest=hashlib.sha256(payload.encode()).hexdigest()
        if conversation_id:self.store.conversation(owner,conversation_id)
        with self.store.transaction() as c:
            if order_id is not None:self.store._order(c,owner,order_id)
            existing=c.execute("SELECT * FROM support_tickets WHERE owner_user_id=? AND idempotency_key=?",(owner,idempotency_key)).fetchone()
            if existing:
                if existing["payload_hash"]!=digest:raise BusinessError("idempotency_content_conflict")
                return self._detail(c,dict(existing))
            ticket_id=uuid.uuid4().hex;now=self.store.clock().isoformat()
            c.execute("INSERT INTO support_tickets VALUES (?,?,?,?,?,?,?,?,?,?,?)",(ticket_id,owner,category,order_id,conversation_id,subject,"open",now,now,idempotency_key,digest))
            c.execute("INSERT INTO support_messages VALUES (?,?,?,?,?,?,?)",(uuid.uuid4().hex,ticket_id,"customer",owner,body,now,"initial"))
            c.execute("INSERT INTO support_audit(ticket_id,event,actor_id,created_at,details) VALUES (?,?,?,?,?)",(ticket_id,"created",owner,now,"{}"))
            return self._detail(c,self._ticket(c,ticket_id,owner))

    def message(self,ticket_id,*,actor_id,body,nonce,owner=None,status="in_progress"):
        body=body.strip()
        if not 1<=len(body)<=4000 or not 1<=len(nonce)<=128:raise BusinessError("invalid_ticket_message",422)
        if owner is None and status not in {"in_progress","waiting_customer","resolved"}:raise BusinessError("invalid_ticket_status",422)
        with self.store.transaction() as c:
            row=self._ticket(c,ticket_id,owner)
            role="customer" if owner else "staff"
            previous=c.execute("SELECT * FROM support_messages WHERE ticket_id=? AND client_nonce=?",(ticket_id,nonce)).fetchone()
            if previous:
                if previous["body"]!=body or previous["author_role"]!=role or previous["author_id"]!=actor_id:raise BusinessError("idempotency_content_conflict")
                return self._detail(c,row)
            if row["status"]=="closed":raise BusinessError("ticket_closed")
            link=c.execute("SELECT staff_id FROM service_chat_links WHERE ticket_id=?",(ticket_id,)).fetchone()
            if link and owner is None and link["staff_id"]!=actor_id:raise BusinessError("staff_not_assigned",403)
            now=self.store.clock().isoformat();next_status="open" if owner else status
            message_id=uuid.uuid4().hex
            c.execute("INSERT INTO support_messages VALUES (?,?,?,?,?,?,?)",(message_id,ticket_id,role,actor_id,body,now,nonce))
            if owner and not c.execute("SELECT 1 FROM support_messages WHERE ticket_id=? AND message_id!=?",(ticket_id,message_id)).fetchone():
                c.execute("UPDATE support_tickets SET subject=? WHERE ticket_id=?",(body[:80],ticket_id))
            c.execute("UPDATE support_tickets SET status=?,updated_at=? WHERE ticket_id=?",(next_status,now,ticket_id))
            from .service_chat import ServiceChat
            ServiceChat.on_message(c,row,role,actor_id,body,now,message_id)
            c.execute("INSERT INTO support_audit(ticket_id,event,actor_id,created_at,details) VALUES (?,?,?,?,?)",(ticket_id,"customer_message" if owner else "staff_reply",actor_id,now,canonical({"status":next_status})))
            return self._detail(c,self._ticket(c,ticket_id,owner))

    def close(self,owner,ticket_id):
        with self.store.transaction() as c:
            row=self._ticket(c,ticket_id,owner)
            if row["status"]!="closed":
                now=self.store.clock().isoformat()
                c.execute("UPDATE support_tickets SET status='closed',updated_at=? WHERE ticket_id=?",(now,ticket_id))
                c.execute("INSERT INTO support_audit(ticket_id,event,actor_id,created_at,details) VALUES (?,?,?,?,?)",(ticket_id,"customer_closed",owner,now,"{}"))
                from .service_chat import ServiceChat
                ServiceChat.on_close(c,ticket_id,now)
            return self._detail(c,self._ticket(c,ticket_id,owner))

    def notifications(self,owner):
        result=[]
        for r in self.store.requests(owner):
            labels={"pending_approval":"申请等待客服审核","approved":"申请审核已通过，等待处理","completed":"模拟退款处理已完成","rejected":"退款申请未通过","expired":"申请已过期","failed":"申请需要进一步核查"}
            if r["status"] not in labels:continue
            result.append({"id":"refund:"+r["request_id"]+":"+r["status"],"type":"refund","target_id":r["request_id"],"title":"订单 #"+str(r["order_id"])+" · "+labels[r["status"]],"body":(r.get("approval") or {}).get("note") or "可在售后进度中查看详情。","created_at":r["decision_at"] or r["accepted_at"]})
        with self.store.transaction() as c:
            order = "m.created_at DESC, m.message_id DESC" if self.store.is_postgres else "m.rowid DESC"
            for m in c.execute(f"SELECT m.*,t.subject FROM support_messages m JOIN support_tickets t ON m.ticket_id=t.ticket_id WHERE t.owner_user_id=? AND m.author_role='staff' ORDER BY {order} LIMIT 100",(owner,)):
                result.append({"id":"ticket:"+m["message_id"],"type":"ticket","target_id":m["ticket_id"],"title":"客服回复 · "+m["subject"],"body":m["body"],"created_at":m["created_at"]})
            seen={r[0] for r in c.execute("SELECT notification_id FROM notification_reads WHERE owner_user_id=?",(owner,))}
        return [{**n,"read":n["id"] in seen} for n in sorted(result,key=lambda n:n["created_at"],reverse=True)[:100]]

    def mark_read(self,owner,notification_id):
        if notification_id not in {n["id"] for n in self.notifications(owner)}:raise BusinessError("notification_not_accessible",404)
        with self.store.transaction() as c:c.execute("INSERT OR IGNORE INTO notification_reads VALUES (?,?,?)",(owner,notification_id,self.store.clock().isoformat()))
        return {"read":True}
