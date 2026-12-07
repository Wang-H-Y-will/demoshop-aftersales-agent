"""Customer and staff routes use their existing, separate server identities."""
from urllib.parse import quote
import base64
import logging
import re
import time
import io
from PIL import Image, ImageOps
from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ConfigDict, ValidationError
from .attachments import Attachments
from .settings import get_settings

class UploadMetadata(BaseModel):
    model_config = ConfigDict(extra='forbid')
    conversation_id: str = Field(min_length=1, max_length=64)
    filename: str = Field(min_length=1, max_length=120)
    purpose: str = Field(pattern='^(defect|damage|label|receipt|other)$')
    note: str = Field(default='', max_length=1000)
    request_id: str | None = Field(default=None, max_length=64)


def download_response(meta, content):
    return Response(content, media_type=meta['content_type'], headers={
        'Content-Disposition': "attachment; filename*=UTF-8''" + quote(meta['filename'], safe=''),
        'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "sandbox; default-src 'none'", 'Cross-Origin-Resource-Policy': 'same-origin'})


def preview_response(meta,content):
    if not meta['content_type'].startswith('image/'):raise HTTPException(415,'attachment_preview_not_available')
    # Preserve original evidence; serve a derived, resized PNG without metadata.
    with Image.open(io.BytesIO(content)) as original:
        picture=ImageOps.exif_transpose(original).convert('RGB');picture.thumbnail((1600,1600))
        clean=Image.new('RGB',picture.size);clean.paste(picture);buffer=io.BytesIO();clean.save(buffer,format='PNG')
    return Response(buffer.getvalue(),media_type='image/png',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Cross-Origin-Resource-Policy':'same-origin','Content-Security-Policy':"sandbox; default-src 'none'",'X-Original-SHA256':meta['sha256']})


def customer_routes(app, get_store, identity, writes):
    @app.middleware('http')
    async def attachment_log(request,call_next):
        watched=bool(re.fullmatch(r'/orders/\d+/attachments|/attachments/[^/]+/content',request.url.path))
        if not watched:return await call_next(request)
        started=time.perf_counter()
        try:
            response=await call_next(request)
        except Exception as exc:
            logging.getLogger('demoshop.attachments').error('attachment_request exception_type=%s',type(exc).__name__)
            raise
        logging.getLogger('demoshop.attachments').info('attachment_request method=%s status=%d elapsed_ms=%.1f',request.method,response.status_code,1000*(time.perf_counter()-started))
        response.headers['Cache-Control']='no-store'
        return response

    @app.get('/orders/{order_id}/attachments')
    def listing(order_id: int, request_id: str | None=Query(default=None,max_length=64), owner=Depends(identity)):
        store=get_store();order=store.order(owner,order_id)
        related=store.request(owner,request_id) if request_id else next((r for r in store.requests(owner) if r['order_id']==order_id and r['status'] in {'accepted','pending_approval'}),None)
        if related and related['order_id']!=order_id:raise HTTPException(404,'attachment_target_not_accessible')
        allowed=related['status'] in {'accepted','pending_approval'} if related else order['order_status']=='PURCHASED'
        rows=Attachments(store).list(owner,order_id)
        return {'attachments': [r for r in rows if not request_id or r['request_id'] in {None,request_id}],
                'can_upload':allowed,'active_request_id':related['request_id'] if related and allowed else None,
                'max_bytes': get_settings().attachment_max_bytes,
                'max_per_order': get_settings().attachment_max_per_order}

    @app.post('/orders/{order_id}/attachments', status_code=201)
    async def upload(request: Request, order_id: int, owner=Depends(identity)):
        writes()
        if request.headers.get('origin') != str(request.base_url).rstrip('/') or request.headers.get('x-demoshop-upload') != '1' or request.headers.get('sec-fetch-site', 'same-origin') not in {'same-origin', 'none'}:
            raise HTTPException(403, '请从当前客户页面提交材料。')
        encoded = request.headers.get('x-attachment-metadata', '')
        try:
            if len(encoded) > 8192: raise ValueError()
            meta = UploadMetadata.model_validate_json(base64.b64decode(encoded, validate=True))
        except (ValueError, ValidationError): raise HTTPException(422, 'attachment_metadata_invalid') from None
        attachments = Attachments(get_store())
        await run_in_threadpool(attachments.authorize_upload,owner,order_id,meta.conversation_id,meta.request_id,request.headers.get('x-upload-nonce',''))
        limit = get_settings().attachment_max_bytes
        try:
            if int(request.headers.get('content-length', '0')) > limit: raise HTTPException(413, 'attachment_too_large')
        except ValueError: raise HTTPException(422, 'invalid_content_length') from None
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit: raise HTTPException(413, 'attachment_too_large')
            data.extend(chunk)
        return await run_in_threadpool(attachments.create, owner, order_id, meta.conversation_id, meta.filename, bytes(data), purpose=meta.purpose,
                                      note=meta.note, request_id=meta.request_id, nonce=request.headers.get('x-upload-nonce', ''))

    @app.get('/attachments/{attachment_id}/content')
    def download(attachment_id: str, owner=Depends(identity)):
        return download_response(*Attachments(get_store()).download(attachment_id, owner=owner))

    @app.get('/attachments/{attachment_id}/preview')
    def preview(attachment_id: str,owner=Depends(identity)):
        return preview_response(*Attachments(get_store()).download(attachment_id,owner=owner,preview=True))


def staff_routes(app, get_store, access):
    @app.get('/staff/refunds/{request_id}/attachments')
    def listing(request: Request, request_id: str):
        access.require(request); store = get_store(); detail = store.staff_detail(request_id)['request']
        return {'attachments': [r for r in Attachments(store).list(detail['owner_user_id'], detail['order_id']) if r['request_id'] in {None, request_id}]}

    @app.get('/staff/attachments/{attachment_id}/content')
    def download(request: Request, attachment_id: str):
        staff = access.require(request)
        return download_response(*Attachments(get_store()).download(attachment_id, staff_id=staff['staff_id']))

    @app.get('/staff/attachments/{attachment_id}/preview')
    def preview(request:Request,attachment_id:str):
        staff=access.require(request)
        return preview_response(*Attachments(get_store()).download(attachment_id,staff_id=staff['staff_id'],preview=True))
