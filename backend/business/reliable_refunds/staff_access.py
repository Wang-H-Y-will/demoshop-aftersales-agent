"""Explicit loopback-only staff demo sessions, separate from customer identity.

This is a controlled local role demo, not production employee authentication.
No provider key or legacy operator token is exposed to browser JavaScript.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import secrets
import threading
import time
from fastapi import HTTPException,Request,Response
from .local_config import CONFIG_PATH

COOKIE="demoshop_staff_session"


def settings():
    from .settings import local_settings
    return local_settings(CONFIG_PATH).staff_demo.model_dump()


class StaffAccess:
    def __init__(self,clock=time.time):
        self.clock=clock
        self.sessions={}
        self.lock=threading.Lock()

    def local(self,request:Request):
        host=request.client.host if request.client else ""
        allowed={"127.0.0.1","::1"}
        is_test=host=="testclient" and request.url.hostname=="testserver"
        if not is_test and (host not in allowed or request.url.hostname not in {"127.0.0.1","localhost","::1"}):
            raise HTTPException(403,"客服演示入口仅允许本机访问。")
        if not settings()["enabled"]:
            raise HTTPException(403,"本地客服演示未启用。")

    def same_origin(self,request:Request):
        self.local(request)
        origin=request.headers.get("origin","")
        expected=str(request.base_url).rstrip("/")
        if origin!=expected or request.headers.get("sec-fetch-site", "same-origin") not in {"same-origin","none"}:
            raise HTTPException(403,"审批操作必须从当前售后平台页面发起。")

    def _find(self,request):
        token=request.cookies.get(COOKIE,"")
        if not token:return None
        key=hashlib.sha256(token.encode()).hexdigest()
        with self.lock:
            session=self.sessions.get(key)
            if session and session["expires_at"]<=self.clock():
                self.sessions.pop(key,None);session=None
            return dict(session) if session else None

    def status(self,request):
        self.local(request)
        session=self._find(request)
        if not session:
            return {"active":False,"mode":"local_demo","available":True}
        return {"active":True,"mode":"local_demo","staff_id":session["staff_id"],
                "staff_label":session["staff_label"],"csrf_token":session["csrf_token"],"expires_at":session["expires_at"]}

    def enter(self,request:Request,response:Response):
        self.same_origin(request)
        if request.headers.get("x-demoshop-staff-entry")!="1":
            raise HTTPException(403,"请点击页面中的进入客服工作台按钮。")
        previous=self._find(request)
        if previous:return self.status(request)
        config=settings();token=secrets.token_urlsafe(32)
        session={"staff_id":config["staff_id"],"staff_label":config["staff_label"],
                 "csrf_token":secrets.token_urlsafe(32),"expires_at":self.clock()+config["session_hours"]*3600}
        with self.lock:
            now=self.clock()
            self.sessions={k:v for k,v in self.sessions.items() if v["expires_at"]>now}
            if len(self.sessions)>=64:raise HTTPException(429,"本地客服会话过多，请稍后再试。")
            self.sessions[hashlib.sha256(token.encode()).hexdigest()]=session
        response.set_cookie(COOKIE,token,max_age=config["session_hours"]*3600,httponly=True,
                            secure=request.url.scheme=="https",samesite="strict",path="/staff")
        return {"active":True,"mode":"local_demo","staff_id":session["staff_id"],
                "staff_label":session["staff_label"],"csrf_token":session["csrf_token"],"expires_at":session["expires_at"]}

    def require(self,request:Request):
        self.local(request)
        session=self._find(request)
        if not session:raise HTTPException(401,"请先进入客服工作台，再查看或审批申请。")
        return session

    def write(self,request:Request):
        self.same_origin(request)
        session=self.require(request)
        if not hmac.compare_digest(request.headers.get("x-csrf-token",""),session["csrf_token"]):
            raise HTTPException(403,"客服会话校验失败，请重新进入客服工作台。")
        return session

    def leave(self,request:Request,response:Response):
        self.write(request)
        token=request.cookies.get(COOKIE,"")
        with self.lock:self.sessions.pop(hashlib.sha256(token.encode()).hexdigest(),None)
        response.delete_cookie(COOKIE,path="/staff",httponly=True,samesite="strict")
        return {"active":False,"mode":"local_demo"}
