"""SQLite business transactions, consent, idempotency and durable dispatch outbox.

The local deployment uses the existing SQLite database. No reset migration is used.
All money is compared as Decimal and saved as integer cents on applications.
"""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
import uuid
from sqlalchemy import make_url
from .eligibility import evaluate, now_bj, POLICY_ID, POLICY_VERSION, RULE_VERSION

ROOT = Path(__file__).resolve().parents[1]
ACTIVE = ("accepted", "pending_approval", "approved", "processing", "completed", "failed")
NOT_FOUND = "未找到您可访问的订单记录，请核对订单编号。"
FACT_KEYS = ("order_id", "owner_user_id", "item", "price", "currency", "order_date", "receipt_date",
             "category", "customer_damage", "label_intact", "power_state", "defect_status", "data_version")
VERIFIABLE_FIELDS={"receipt_date","category","customer_damage","label_intact","power_state","defect_status"}

def application_allowed(decision):
    """Missing verifiable facts may enter review, never authorization to refund."""
    missing=set(decision["missing_fields"])-{"receipt_date_verification"}
    return decision["decision"]=="eligible" or (decision["decision"]=="need_more_info" and missing<=VERIFIABLE_FIELDS)

def saved_rule_supported(request):
    return request["policy_id"]==POLICY_ID and (request["policy_version"],request["rule_version"]) in {("1.0","demo-shop-python-1.0"),("1.1","demo-shop-python-1.1"),("1.2","demo-shop-python-1.1"),("1.3","demo-shop-python-1.1"),(POLICY_VERSION,RULE_VERSION)}


class BusinessError(Exception):
    def __init__(self, code: str, status: int = 409):
        super().__init__(code)
        self.code, self.status = code, status


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def facts(order):
    result = {k: order.get(k) for k in FACT_KEYS}
    result["price"] = str(Decimal(str(result["price"])).quantize(Decimal("0.01")))
    return result


class Store:
    def __init__(self, database_url: str, *, clock=now_bj):
        url = make_url(database_url)
        if url.get_backend_name() not in {"sqlite","postgresql"} or not url.database or url.database == ":memory:":
            raise ValueError("A persistent SQLite or PostgreSQL database is required")
        self.database_url = url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False) if url.get_backend_name()=="postgresql" else database_url
        self.is_postgres = url.get_backend_name()=="postgresql"
        self.path = None if self.is_postgres else Path(url.database).resolve()
        self.clock = clock

    @contextmanager
    def transaction(self):
        if self.is_postgres:
            from .database_backend import transaction
            with transaction(self.database_url) as connection:yield connection
            return
        connection = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def migrate(self, *, import_demo=False):
        """Transactional additive migration; existing orders/workflows are untouched."""
        fields = {"owner_user_id": "TEXT", "category": "TEXT", "receipt_date": "TEXT",
                  "customer_damage": "INTEGER", "label_intact": "INTEGER", "power_state": "TEXT",
                  "defect_status": "TEXT", "data_version": "TEXT", "currency": "TEXT"}
        with self.transaction() as c:
            c.execute("CREATE TABLE IF NOT EXISTS purchases (order_id INTEGER PRIMARY KEY, item TEXT NOT NULL, order_date TEXT NOT NULL, price NUMERIC NOT NULL, order_status TEXT NOT NULL)")
            present = {r[1] for r in c.execute("PRAGMA table_info(purchases)")}
            for field, kind in fields.items():
                if field not in present:
                    c.execute(f"ALTER TABLE purchases ADD COLUMN {field} {kind}")
            statements = [
                "CREATE TABLE IF NOT EXISTS demo_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS conversations (conversation_id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, created_at TEXT NOT NULL, context_order_id INTEGER, context_request_id TEXT)",
                "CREATE TABLE IF NOT EXISTS confirmations (confirmation_id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, conversation_id TEXT NOT NULL, order_id INTEGER NOT NULL, amount_cents INTEGER NOT NULL, facts_hash TEXT NOT NULL, policy_hash TEXT NOT NULL, expires_at TEXT NOT NULL, used_request_id TEXT)",
                "CREATE TABLE IF NOT EXISTS refund_requests (request_id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, order_id INTEGER NOT NULL REFERENCES purchases(order_id), amount_cents INTEGER NOT NULL, currency TEXT NOT NULL, status TEXT NOT NULL, idempotency_key TEXT NOT NULL, payload_hash TEXT NOT NULL, confirmation_id TEXT NOT NULL UNIQUE, policy_id TEXT NOT NULL, policy_version TEXT NOT NULL, rule_version TEXT NOT NULL, policy_hash TEXT NOT NULL, workflow_id TEXT NOT NULL UNIQUE, accepted_at TEXT NOT NULL, approval_deadline TEXT NOT NULL, facts_snapshot TEXT NOT NULL, approval_decision TEXT, decision_at TEXT, error_code TEXT, UNIQUE(owner_user_id,idempotency_key))",
                "CREATE UNIQUE INDEX IF NOT EXISTS one_active_refund ON refund_requests(order_id) WHERE status IN ('accepted','pending_approval','approved','processing','completed','failed')",
                "CREATE TABLE IF NOT EXISTS refund_outbox (request_id TEXT PRIMARY KEY REFERENCES refund_requests(request_id), workflow_started INTEGER NOT NULL DEFAULT 0, decision_delivered INTEGER NOT NULL DEFAULT 0)",
                "CREATE TABLE IF NOT EXISTS refund_executions (request_id TEXT PRIMARY KEY REFERENCES refund_requests(request_id), order_id INTEGER NOT NULL UNIQUE, amount_cents INTEGER NOT NULL, completed_at TEXT NOT NULL, result TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS business_audit (id INTEGER PRIMARY KEY, request_id TEXT, event TEXT NOT NULL, created_at TEXT NOT NULL, details TEXT NOT NULL)",
            ]
            for statement in statements:
                c.execute(statement)
            if "confirmed_at" not in {r[1] for r in c.execute("PRAGMA table_info(confirmations)")}:
                c.execute("ALTER TABLE confirmations ADD COLUMN confirmed_at TEXT")
            c.execute("INSERT OR IGNORE INTO demo_migrations VALUES (1,?)", (self.clock().isoformat(),))
            added = 0
            if import_demo:
                for order in json.loads((ROOT / "data/demo_orders_v1.json").read_text(encoding="utf-8"))["orders"]:
                    existing = c.execute("SELECT data_version FROM purchases WHERE order_id=?", (order["order_id"],)).fetchone()
                    if existing and existing[0] != "DEMO_ORDERS_V1":
                        raise BusinessError("seed_order_id_conflict")
                    columns = list(order)
                    result = c.execute(f"INSERT OR IGNORE INTO purchases ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", tuple(order[k] for k in columns))
                    added += result.rowcount
        from .support import SupportStore
        SupportStore(self).migrate()
        from .service_chat import ServiceChat
        ServiceChat(self).migrate()
        from .agent_tasks import TaskStore
        TaskStore(self).migrate()
        from .task_ledger import TaskLedger
        TaskLedger(self).migrate()
        from .attachments import Attachments
        Attachments(self).migrate()
        return {"migration": 1, "imported": added, "database": "postgresql" if self.is_postgres else str(self.path)}

    def _order(self, c, owner, order_id):
        row = c.execute("SELECT * FROM purchases WHERE order_id=? AND owner_user_id=?", (order_id, owner)).fetchone()
        if not row:
            raise BusinessError(NOT_FOUND, 404)
        result = dict(row)
        result["price"] = str(Decimal(str(result["price"])).quantize(Decimal("0.01")))
        return result

    def order(self, owner, order_id):
        with self.transaction() as c:
            return self._order(c, owner, order_id)

    def orders(self, owner):
        with self.transaction() as c:
            ids = [r[0] for r in c.execute("SELECT order_id FROM purchases WHERE owner_user_id=? ORDER BY order_id", (owner,))]
            return [self._order(c, owner, key) for key in ids]

    def _active(self, c, order_id):
        return c.execute("SELECT request_id FROM refund_requests WHERE order_id=? AND status IN ('accepted','pending_approval','approved','processing','completed','failed')", (order_id,)).fetchone() is not None

    def eligibility(self, owner, order_id):
        with self.transaction() as c:
            order = self._order(c, owner, order_id)
            return {"order": order, **evaluate(order, today=self.clock().date(), active_request=self._active(c, order_id))}

    def conversation(self, owner, conversation_id=None):
        with self.transaction() as c:
            if conversation_id:
                row = c.execute("SELECT * FROM conversations WHERE conversation_id=? AND owner_user_id=?", (conversation_id, owner)).fetchone()
                if not row:
                    raise BusinessError("conversation_not_accessible", 404)
                return dict(row)
            key = uuid.uuid4().hex
            c.execute("INSERT INTO conversations(conversation_id,owner_user_id,created_at) VALUES (?,?,?)", (key, owner, self.clock().isoformat()))
            return {"conversation_id": key, "owner_user_id": owner}

    def set_context(self, owner, conversation_id, order_id=None, request_id=None):
        self.conversation(owner, conversation_id)
        with self.transaction() as c:
            c.execute("UPDATE conversations SET context_order_id=?,context_request_id=? WHERE conversation_id=? AND owner_user_id=?", (order_id, request_id, conversation_id, owner))

    def prepare(self, owner, conversation_id, order_id, evidence):
        self.conversation(owner, conversation_id)
        manifest = json.loads((ROOT / "data/rule_manifest.json").read_text(encoding="utf-8"))
        required = {f"POL-{i:03}" for i in range(1, 8)}
        if self.order(owner,order_id)["category"] == "general":
            required.discard("POL-004")
        if (not evidence.get("evidence_complete") or evidence.get("policy_id") != POLICY_ID or evidence.get("policy_version") != POLICY_VERSION
                or evidence.get("source_sha256") != manifest["source_sha256"]
                or not required <= {d.get("clause_id") for d in evidence.get("results", [])}):
            raise BusinessError("policy_evidence_unverified", 503)
        with self.transaction() as c:
            order = self._order(c, owner, order_id)
            decision = evaluate(order, today=self.clock().date(), active_request=self._active(c, order_id))
            if not application_allowed(decision):
                raise BusinessError("refund_" + decision["decision"])
            token = uuid.uuid4().hex
            amount = int(Decimal(order["price"]) * 100)
            expires = (self.clock() + timedelta(minutes=15)).isoformat()
            c.execute("INSERT INTO confirmations(confirmation_id,owner_user_id,conversation_id,order_id,amount_cents,facts_hash,policy_hash,expires_at) VALUES (?,?,?,?,?,?,?,?)", (token, owner, conversation_id, order_id, amount, digest(facts(order)), manifest["source_sha256"], expires))
            return {"confirmation_id": token, "order": order, "amount_cents": amount, "currency": "CNY", "expires_at": expires,
                    "eligibility": decision, "verification_required":decision["decision"]=="need_more_info", "evidence": evidence, "action": "请核对订单与金额并确认提交申请；所有金额均须人工审批，待核实不代表资格通过。"}

    def confirm(self, owner, conversation_id, confirmation_id, order_id, amount_cents):
        """Only a deterministic user-action endpoint calls this; never an LLM tool."""
        self.conversation(owner, conversation_id)
        with self.transaction() as c:
            row = c.execute("SELECT * FROM confirmations WHERE confirmation_id=? AND owner_user_id=? AND conversation_id=? AND order_id=? AND amount_cents=?", (confirmation_id,owner,conversation_id,order_id,amount_cents)).fetchone()
            if not row:
                raise BusinessError("confirmation_invalid_or_expired")
            if row["used_request_id"]:
                return {"confirmed":True,"confirmation_id":confirmation_id,"request_id":row["used_request_id"]}
            if self.clock() >= datetime.fromisoformat(row["expires_at"]):
                raise BusinessError("confirmation_invalid_or_expired")
            order = self._order(c,owner,order_id)
            if digest(facts(order)) != row["facts_hash"]:
                raise BusinessError("order_facts_changed")
            c.execute("UPDATE confirmations SET confirmed_at=? WHERE confirmation_id=?", (self.clock().isoformat(),confirmation_id))
        return {"confirmed": True, "confirmation_id": confirmation_id}

    def submit(self, owner, conversation_id, order_id, confirmation_id, idempotency_key, reason=""):
        self.conversation(owner, conversation_id)
        payload_hash = digest({"conversation_id": conversation_id, "order_id": order_id, "confirmation_id": confirmation_id, "reason": reason})
        with self.transaction() as c:
            previous = c.execute("SELECT * FROM refund_requests WHERE owner_user_id=? AND idempotency_key=?", (owner, idempotency_key)).fetchone()
            if previous:
                if previous["payload_hash"] != payload_hash:
                    raise BusinessError("idempotency_content_conflict")
                return dict(previous)
            order = self._order(c, owner, order_id)
            consent = c.execute("SELECT * FROM confirmations WHERE confirmation_id=? AND owner_user_id=? AND conversation_id=? AND order_id=?", (confirmation_id, owner, conversation_id, order_id)).fetchone()
            if not consent or consent["used_request_id"]:
                raise BusinessError("confirmation_invalid")
            if not consent["confirmed_at"]:
                raise BusinessError("explicit_user_confirmation_required")
            if self.clock() >= datetime.fromisoformat(consent["expires_at"]):
                raise BusinessError("confirmation_expired")
            manifest = json.loads((ROOT / "data/rule_manifest.json").read_text(encoding="utf-8"))
            if consent["policy_hash"] != manifest["source_sha256"]:
                raise BusinessError("policy_version_changed")
            if consent["facts_hash"] != digest(facts(order)):
                raise BusinessError("order_facts_changed")
            decision = evaluate(order, today=self.clock().date(), active_request=self._active(c, order_id))
            if not application_allowed(decision):
                raise BusinessError("refund_" + decision["decision"])
            request_id = uuid.uuid4().hex
            accepted = self.clock()
            row = {"request_id": request_id, "owner_user_id": owner, "order_id": order_id,
                   "amount_cents": consent["amount_cents"], "currency": "CNY", "status": "accepted",
                   "idempotency_key": idempotency_key, "payload_hash": payload_hash, "confirmation_id": confirmation_id,
                   "policy_id": POLICY_ID, "policy_version": POLICY_VERSION, "rule_version": RULE_VERSION,
                   "policy_hash": consent["policy_hash"], "workflow_id": "refund-" + request_id,
                   "accepted_at": accepted.isoformat(), "approval_deadline": (accepted + timedelta(days=7)).isoformat(),
                   "facts_snapshot": canonical(facts(order))}
            columns = list(row)
            c.execute(f"INSERT INTO refund_requests ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", tuple(row[k] for k in columns))
            c.execute("UPDATE confirmations SET used_request_id=? WHERE confirmation_id=?", (request_id, confirmation_id))
            c.execute("UPDATE purchases SET order_status='PENDING_REFUND' WHERE order_id=?", (order_id,))
            c.execute("INSERT INTO refund_outbox(request_id) VALUES (?)", (request_id,))
            self._audit(c, request_id, "accepted", {"route":"manual","verification_required":decision["decision"]=="need_more_info","missing_fields":decision["missing_fields"],"reason":reason[:1000]})
            return row

    def request(self, owner, request_id):
        with self.transaction() as c:
            row = c.execute("SELECT * FROM refund_requests WHERE request_id=? AND owner_user_id=?", (request_id, owner)).fetchone()
            if not row:
                raise BusinessError("request_not_accessible", 404)
            return self._request_view(c,row)

    def requests(self, owner):
        with self.transaction() as c:
            rows=c.execute("SELECT * FROM refund_requests WHERE owner_user_id=? ORDER BY accepted_at DESC", (owner,)).fetchall()
            return [self._request_view(c,r) for r in rows]

    def internal_request(self, request_id):
        with self.transaction() as c:
            row = c.execute("SELECT * FROM refund_requests WHERE request_id=?", (request_id,)).fetchone()
            if not row:
                raise BusinessError("request_missing", 404)
            return self._request_view(c,row)

    def _request_view(self,c,row):
        result=dict(row)
        result["approval"]=None
        accepted=c.execute("SELECT details FROM business_audit WHERE request_id=? AND event='accepted' ORDER BY id LIMIT 1",(result["request_id"],)).fetchone()
        result["reason"]=(json.loads(accepted[0]).get("reason","") if accepted else "")
        review_facts=self._accepted_facts(c,result)
        missing=evaluate({**review_facts,"order_status":"PURCHASED"},today=datetime.fromisoformat(result["accepted_at"]).date())["missing_fields"]
        result["verification_required"]=bool(missing)
        result["missing_fields"]=missing
        if result.get("approval_decision"):
            audit=c.execute("SELECT details FROM business_audit WHERE request_id=? AND event IN ('approved','rejected') ORDER BY id DESC LIMIT 1",(result["request_id"],)).fetchone()
            details=json.loads(audit["details"]) if audit else {}
            result["approval"]={"decision":result["approval_decision"],"decided_at":result["decision_at"],
                                "actor_id":details.get("actor_id"),"note":details.get("note","")}
        return result

    def _accepted_facts(self,c,request):
        original=json.loads(request["facts_snapshot"])
        record=c.execute("SELECT details FROM business_audit WHERE request_id=? AND event='facts_verified' ORDER BY id DESC LIMIT 1",(request["request_id"],)).fetchone()
        if not record:return original
        details=json.loads(record[0])
        if details.get("original_facts_hash")!=digest(original):raise BusinessError("verification_record_invalid")
        return details["reviewed_facts"]

    def _review(self,c,request):
        order=self._order(c,request["owner_user_id"],request["order_id"])
        saved=self._accepted_facts(c,request)
        current=facts(order)
        changed=[k for k in FACT_KEYS if current.get(k)!=saved.get(k)]
        evaluated=evaluate({**order,"order_status":"PURCHASED"},today=datetime.fromisoformat(request["accepted_at"]).date())
        blockers=[]
        if changed:blockers.append("facts_changed")
        if evaluated["decision"]!="eligible":blockers.append("qualification_changed")
        if order["order_status"]!="PENDING_REFUND":blockers.append("order_state_changed")
        if not saved_rule_supported(request):
            blockers.append("saved_rule_unsupported")
        if request["status"]!="pending_approval":blockers.append("not_pending")
        if self.clock()>=datetime.fromisoformat(request["approval_deadline"]):blockers.append("deadline_elapsed")
        return {"order":order,"accepted_facts":json.loads(request["facts_snapshot"]),"reviewed_facts":saved,"facts_hash":digest(current),"verifiable_fields":sorted((set(evaluated["missing_fields"])&VERIFIABLE_FIELDS)|({"receipt_date"} if "receipt_date_verification" in evaluated["missing_fields"] else set())),"changed_fields":changed,"qualification_at_acceptance":evaluated,
                "can_approve":not blockers,"can_reject":request["status"]=="pending_approval" and "deadline_elapsed" not in blockers,
                "approval_blockers":blockers}

    def staff_requests(self,queue="pending"):
        if queue not in {"pending","processed","all"}:raise BusinessError("invalid_review_filter",422)
        with self.transaction() as c:
            rows=c.execute("SELECT * FROM refund_requests ORDER BY accepted_at DESC").fetchall()
            counts={"pending":sum(r["status"] in {"accepted","pending_approval"} for r in rows),
                    "approved":sum(r["approval_decision"]=="approve" for r in rows),
                    "rejected":sum(r["approval_decision"]=="reject" for r in rows),"expired":sum(r["status"]=="expired" for r in rows)}
            selected=[r for r in rows if queue=="all" or (r["status"] in {"accepted","pending_approval"})==(queue=="pending")]
            return {"requests":[{k:r[k] for k in ("request_id","owner_user_id","order_id","amount_cents","currency","status","accepted_at","approval_deadline","approval_decision","decision_at")} for r in selected[:200]],
                    "counts":counts,"total":len(selected),"server_time":self.clock().isoformat()}

    def staff_detail(self,request_id):
        with self.transaction() as c:
            row=c.execute("SELECT * FROM refund_requests WHERE request_id=?",(request_id,)).fetchone()
            if not row:raise BusinessError("request_missing",404)
            request=self._request_view(c,row)
            review=self._review(c,request)
            audit=[{"event":r["event"],"created_at":r["created_at"],"details":json.loads(r["details"])} for r in c.execute("SELECT event,created_at,details FROM business_audit WHERE request_id=? ORDER BY id",(request_id,))]
            from .attachments import Attachments,META_COLUMNS
            materials=[Attachments(self)._meta(r) for r in c.execute('SELECT '+META_COLUMNS+' FROM customer_attachments WHERE order_id=? AND owner_user_id=? AND (request_id IS NULL OR request_id=?) ORDER BY created_at,attachment_id',(request['order_id'],request['owner_user_id'],request_id))]
            return {"request":request,"review":review,"audit":audit,"attachments":materials,"server_time":self.clock().isoformat()}

    def _audit(self, c, request_id, event, details=None):
        c.execute("INSERT INTO business_audit(request_id,event,created_at,details) VALUES (?,?,?,?)", (request_id, event, self.clock().isoformat(), canonical(details or {})))

    def verify_facts(self,request_id,values,*,actor_id,note,expected_facts_hash,attachment_ids=()):
        if not values or set(values)-VERIFIABLE_FIELDS or not actor_id or not 2<=len(note.strip())<=1000:raise BusinessError("invalid_verification",422)
        payload=digest({"values":values,"actor":actor_id,"note":note.strip(),"expected":expected_facts_hash,**({"attachment_ids":attachment_ids} if attachment_ids else {})})
        with self.transaction() as c:
            row=c.execute("SELECT * FROM refund_requests WHERE request_id=?",(request_id,)).fetchone()
            if not row:raise BusinessError("request_missing",404)
            r=dict(row)
            from .attachments import Attachments
            material_refs=Attachments(self).validate_references(c,r,attachment_ids)
            previous=c.execute("SELECT details FROM business_audit WHERE request_id=? AND event='facts_verified' ORDER BY id DESC LIMIT 1",(request_id,)).fetchone()
            if previous and json.loads(previous[0]).get("payload_hash")==payload:return {"verified":True,"idempotent":True}
            review=self._review(c,r)
            if r["status"]!="pending_approval" or r["approval_decision"] or self.clock()>=datetime.fromisoformat(r["approval_deadline"]):raise BusinessError("approval_not_pending_or_expired")
            if review["changed_fields"] or review["facts_hash"]!=expected_facts_hash:raise BusinessError("order_facts_changed")
            if set(values)-set(review["verifiable_fields"]):raise BusinessError("verification_field_not_missing",422)
            for key,value in values.items():
                valid=(key in {"customer_damage","label_intact"} and type(value) is bool or type(value) is str and (key=="category" and value in {"electronics","general"} or key=="power_state" and value in {"on","off"} or key=="defect_status" and value in {"confirmed","none"}))
                if key=="receipt_date":
                    from datetime import date
                    try:date.fromisoformat(value);valid=True
                    except (ValueError,TypeError):valid=False
                if not valid:raise BusinessError("invalid_verification_value",422)
                c.execute('UPDATE purchases SET '+key+'=? WHERE order_id=?',(value,r["order_id"]))
            updated=self._order(c,r["owner_user_id"],r["order_id"])
            self._audit(c,request_id,"facts_verified",{"actor_id":actor_id,"note":note.strip(),"values":values,"original_facts_hash":digest(json.loads(r["facts_snapshot"])),"reviewed_facts":facts(updated),"payload_hash":payload,"attachment_refs":material_refs})
            return {"verified":True,"qualification":evaluate({**updated,"order_status":"PURCHASED"},today=datetime.fromisoformat(r["accepted_at"]).date())}

    def advance(self, request_id):
        with self.transaction() as c:
            row = c.execute("SELECT * FROM refund_requests WHERE request_id=?", (request_id,)).fetchone()
            if not row:
                raise BusinessError("request_missing", 404)
            r = dict(row)
            if r["status"] == "accepted":
                state = "pending_approval"
                c.execute("UPDATE refund_requests SET status=? WHERE request_id=? AND status='accepted'", (state, request_id))
                self._audit(c, request_id, state)
                r["status"] = state
            if r["status"] in {"approved","processing"} and r["approval_decision"]!="approve":
                c.execute("UPDATE refund_requests SET status='pending_approval' WHERE request_id=?",(request_id,))
                self._audit(c,request_id,"manual_review_required",{"reason":"all_amounts_require_human_approval"})
                r["status"]="pending_approval"
            if r["status"] == "pending_approval" and self.clock() >= datetime.fromisoformat(r["approval_deadline"]):
                c.execute("UPDATE refund_requests SET status='expired' WHERE request_id=? AND status='pending_approval'", (request_id,))
                c.execute("UPDATE purchases SET order_status='PURCHASED' WHERE order_id=? AND order_status='PENDING_REFUND'", (r["order_id"],))
                self._audit(c, request_id, "expired")
                r["status"] = "expired"
            return r

    def decide(self, request_id, decision, *, actor_id="local_operator",note="",require_note=False,attachment_ids=()):
        if decision not in {"approve", "reject"}:
            raise BusinessError("invalid_approval_decision", 422)
        note=note.strip()
        if len(note)>1000 or (require_note and len(note)<2):raise BusinessError("approval_note_required",422)
        # Expiry commits before a stale decision is rejected.
        self.advance(request_id)
        with self.transaction() as c:
            r = dict(c.execute("SELECT * FROM refund_requests WHERE request_id=?", (request_id,)).fetchone())
            from .attachments import Attachments
            material_refs=Attachments(self).validate_references(c,r,attachment_ids)
            if r["approval_decision"]:
                if r["approval_decision"] == decision:
                    return self._request_view(c,r)
                raise BusinessError("approval_decision_conflict")
            if r["status"] != "pending_approval" or self.clock() >= datetime.fromisoformat(r["approval_deadline"]):
                raise BusinessError("approval_not_pending_or_expired")
            if decision=="approve" and not self._review(c,r)["can_approve"]:
                raise BusinessError("approval_facts_or_qualification_changed")
            state = "approved" if decision == "approve" else "rejected"
            c.execute("UPDATE refund_requests SET status=?,approval_decision=?,decision_at=? WHERE request_id=? AND status='pending_approval'", (state, decision, self.clock().isoformat(), request_id))
            if state == "rejected":
                c.execute("UPDATE purchases SET order_status='REFUND_REJECTED' WHERE order_id=? AND order_status='PENDING_REFUND'", (r["order_id"],))
            c.execute("UPDATE refund_outbox SET decision_delivered=0 WHERE request_id=?", (request_id,))
            self._audit(c, request_id, state, {"decision": decision,"actor_id":actor_id,"note":note,"attachment_refs":material_refs})
            return self._request_view(c,c.execute("SELECT * FROM refund_requests WHERE request_id=?", (request_id,)).fetchone())

    def execute(self, request_id):
        """One atomic local simulation result; no payment/email/network calls."""
        with self.transaction() as c:
            row = c.execute("SELECT * FROM refund_requests WHERE request_id=?", (request_id,)).fetchone()
            if not row:
                raise BusinessError("request_missing", 404)
            r = dict(row)
            if r["status"] == "completed":
                return r
            if r["status"] not in {"approved", "processing"}:
                raise BusinessError("request_not_executable")
            if r["approval_decision"]!="approve":raise BusinessError("human_approval_required")
            if not saved_rule_supported(r):
                raise BusinessError("unsupported_saved_rule")
            order = self._order(c, r["owner_user_id"], r["order_id"])
            # Re-evaluate at acceptance date, never today after a valid approval wait.
            accepted_order = {**order, "order_status": "PURCHASED"}
            decision = evaluate(accepted_order, today=datetime.fromisoformat(r["accepted_at"]).date())
            if digest(facts(order)) != digest(self._accepted_facts(c,r)) or decision["decision"] != "eligible" or order["order_status"] != "PENDING_REFUND":
                c.execute("UPDATE refund_requests SET status='failed',error_code='facts_or_status_changed' WHERE request_id=?", (request_id,))
                self._audit(c, request_id, "failed", {"reason": "facts_or_status_changed"})
                return dict(c.execute("SELECT * FROM refund_requests WHERE request_id=?", (request_id,)).fetchone())
            c.execute("UPDATE refund_requests SET status='processing' WHERE request_id=?", (request_id,))
            changed = c.execute("UPDATE purchases SET order_status='REFUNDED' WHERE order_id=? AND order_status='PENDING_REFUND'", (r["order_id"],)).rowcount
            if changed != 1:
                raise BusinessError("execution_state_conflict")
            c.execute("INSERT INTO refund_executions VALUES (?,?,?,?,?)", (request_id, r["order_id"], r["amount_cents"], self.clock().isoformat(), "simulated_refund_saved"))
            c.execute("UPDATE refund_requests SET status='completed' WHERE request_id=?", (request_id,))
            self._audit(c, request_id, "completed", {"simulated": True})
            return dict(c.execute("SELECT * FROM refund_requests WHERE request_id=?", (request_id,)).fetchone())

    def outbox(self):
        with self.transaction() as c:
            return [dict(r) for r in c.execute("SELECT o.*,r.workflow_id,r.status,r.approval_decision FROM refund_outbox o JOIN refund_requests r USING(request_id) WHERE o.workflow_started=0 OR (r.approval_decision IS NOT NULL AND o.decision_delivered=0) OR r.status IN ('accepted','pending_approval','approved','processing')")]

    def mark_dispatched(self, request_id, *, decision=False):
        with self.transaction() as c:
            field = "decision_delivered" if decision else "workflow_started"
            c.execute(f"UPDATE refund_outbox SET {field}=1 WHERE request_id=?", (request_id,))


if __name__ == "__main__":
    import argparse
    import os
    from .local_config import database_url
    parser = argparse.ArgumentParser(description="Additive DemoShop migration only")
    parser.add_argument("--database-url", default=database_url())
    parser.add_argument("--import-demo", action="store_true")
    options = parser.parse_args()
    print(canonical(Store(options.database_url).migrate(import_demo=options.import_demo)))
