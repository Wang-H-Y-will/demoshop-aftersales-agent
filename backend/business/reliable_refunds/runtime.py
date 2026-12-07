"""DBOS workflows with a transactional outbox for start/decision gaps."""
from datetime import datetime
import logging
import threading
from dbos import DBOS, SetWorkflowID
from .business import Store
from .business_observation import observe_business

store: Store | None = None


@DBOS.step()
def begin_request(request_id):
    request=observe_business(store,request_id,"workflow_begin",lambda:store.advance(request_id))
    if request["status"]=="pending_approval":
        DBOS.logger.info(f"[Local demo review] request={request_id}; waiting for a decision in the customer-service approval workspace.")
    return request


@DBOS.step()
def resume_request(request_id):
    return observe_business(store,request_id,"workflow_resume",lambda:store.advance(request_id))


@DBOS.step()
def execute_request(request_id):
    return observe_business(store,request_id,"workflow_execute",lambda:store.execute(request_id))


@DBOS.workflow()
def refund_workflow(request_id):
    request = begin_request(request_id)
    if request["status"] == "pending_approval":
        remaining = max(0, (datetime.fromisoformat(request["approval_deadline"]) - store.clock()).total_seconds())
        DBOS.recv(topic="approval", timeout_seconds=remaining)
        request = resume_request(request_id)
    if request["status"] in {"approved", "processing"}:
        return execute_request(request_id)
    return request


def dispatch_once():
    """Start is repeatable with stable ID; decision commits before durable notification."""
    for item in store.outbox():
        request_id = item["request_id"]
        if item["status"] == "pending_approval":
            store.advance(request_id)  # expiry also works if no workflow is waiting
        if not item["workflow_started"]:
            with SetWorkflowID(item["workflow_id"]):
                DBOS.start_workflow(refund_workflow, request_id)
            store.mark_dispatched(request_id)
        if item["approval_decision"] and not item["decision_delivered"]:
            DBOS.send(item["workflow_id"], item["approval_decision"], topic="approval", idempotency_key="approval-" + request_id)
            store.mark_dispatched(request_id, decision=True)


def start_dispatcher():
    stop = threading.Event()
    def loop():
        while not stop.is_set():
            try:
                dispatch_once()
            except Exception:
                logging.getLogger(__name__).exception("Refund dispatch failed; persisted outbox retained for retry")
            stop.wait(1)
    thread = threading.Thread(target=loop, daemon=True, name="refund-outbox")
    thread.start()
    return stop, thread
