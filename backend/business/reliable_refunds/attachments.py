"""Private, bounded customer evidence. Bytes never enter prompts or policy storage.

SQLite BLOB and metadata commit atomically with ownership checks and audit events.
Downloads are attachments; PDF/video are not executed or rendered by the server.
"""
from __future__ import annotations
import hashlib
import io
import re
import struct
import uuid
import warnings
from PIL import Image
from .business import BusinessError, canonical

PURPOSES = {'defect', 'damage', 'label', 'receipt', 'other'}
TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
         '.webp': 'image/webp', '.pdf': 'application/pdf', '.mp4': 'video/mp4'}
META_COLUMNS = 'attachment_id,owner_user_id,order_id,conversation_id,request_id,purpose,note,filename,content_type,size_bytes,sha256,created_at,nonce,payload_hash'


def validate_file(filename, data):
    if not filename or len(filename) > 120 or re.search(r'[\\/<>:"|?*\x00-\x1f\x7f]', filename) or filename in {'.', '..'}:
        raise BusinessError('attachment_filename_invalid', 422)
    extension = '.' + filename.rsplit('.', 1)[-1].lower()
    kind = TYPES.get(extension)
    if not kind or not data:
        raise BusinessError('attachment_type_not_allowed', 415)
    if kind.startswith('image/'):
        formats = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG', '.webp': 'WEBP'}
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as image:
                    if image.format != formats[extension] or image.width * image.height > 16_000_000 or getattr(image, 'n_frames', 1) != 1:
                        raise ValueError('Image format, dimensions or animation rejected')
                    image.verify()
                with Image.open(io.BytesIO(data)) as image:
                    image.load()
        except Exception:
            raise BusinessError('attachment_content_invalid', 415) from None
    elif kind == 'application/pdf':
        if not re.match(rb'%PDF-1\.[0-7][\r\n]', data[:12]) or not data.rstrip().endswith(b'%%EOF') or b'/Encrypt' in data:
            raise BusinessError('attachment_content_invalid', 415)
    else:
        offset = 0; boxes = set()
        while offset < len(data):
            if len(data) - offset < 8:
                raise BusinessError('attachment_content_invalid', 415)
            size, box = struct.unpack('>I4s', data[offset:offset+8]); header = 8
            if size == 1:
                if len(data) - offset < 16: raise BusinessError('attachment_content_invalid', 415)
                size = struct.unpack('>Q', data[offset+8:offset+16])[0]; header = 16
            if size == 0: size = len(data) - offset
            if size < header or offset + size > len(data): raise BusinessError('attachment_content_invalid', 415)
            if offset == 0 and (box != b'ftyp' or data[offset+header:offset+header+4] not in {b'isom', b'iso2', b'mp41', b'mp42', b'avc1', b'M4V '}):
                raise BusinessError('attachment_content_invalid', 415)
            boxes.add(box); offset += size
        if not {b'ftyp', b'moov', b'mdat'} <= boxes:
            raise BusinessError('attachment_content_invalid', 415)
    return kind


class Attachments:
    def __init__(self, store): self.store = store

    def migrate(self):
        with self.store.transaction() as c:
            c.execute('CREATE TABLE IF NOT EXISTS customer_attachments (attachment_id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, order_id INTEGER NOT NULL REFERENCES purchases(order_id), conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id), request_id TEXT REFERENCES refund_requests(request_id), purpose TEXT NOT NULL, note TEXT NOT NULL, filename TEXT NOT NULL, content_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL, nonce TEXT NOT NULL, payload_hash TEXT NOT NULL, content BLOB NOT NULL, UNIQUE(owner_user_id,nonce))')
            c.execute('CREATE INDEX IF NOT EXISTS attachment_order_owner ON customer_attachments(order_id,owner_user_id)')
            c.execute('CREATE TABLE IF NOT EXISTS attachment_audit (id INTEGER PRIMARY KEY, attachment_id TEXT NOT NULL REFERENCES customer_attachments(attachment_id), actor_id TEXT NOT NULL, event TEXT NOT NULL, created_at TEXT NOT NULL)')

    def _target(self, c, owner, order_id, conversation_id, request_id=None):
        order = self.store._order(c, owner, order_id)
        if not c.execute('SELECT 1 FROM conversations WHERE conversation_id=? AND owner_user_id=?', (conversation_id, owner)).fetchone():
            raise BusinessError('attachment_target_not_accessible', 404)
        if request_id:
            row = c.execute('SELECT status FROM refund_requests WHERE request_id=? AND owner_user_id=? AND order_id=?', (request_id, owner, order_id)).fetchone()
            if not row: raise BusinessError('attachment_target_not_accessible', 404)
            if row['status'] not in {'accepted', 'pending_approval'}: raise BusinessError('attachment_review_closed', 409)
        elif order['order_status'] != 'PURCHASED':
            raise BusinessError('attachment_review_closed', 409)

    def authorize_upload(self, owner, order_id, conversation_id, request_id=None, nonce=''):
        with self.store.transaction() as c:
            self.store._order(c,owner,order_id)
            previous=c.execute('SELECT order_id,conversation_id,request_id FROM customer_attachments WHERE owner_user_id=? AND nonce=?',(owner,nonce)).fetchone()
            if previous and (previous['order_id'],previous['conversation_id'],previous['request_id'])==(order_id,conversation_id,request_id):return
            self._target(c, owner, order_id, conversation_id, request_id)

    def _meta(self, row):
        return {key: row[key] for key in ('attachment_id', 'order_id', 'conversation_id', 'request_id', 'purpose', 'note', 'filename', 'content_type', 'size_bytes', 'sha256', 'created_at')}

    def create(self, owner, order_id, conversation_id, filename, data, *, purpose, note='', request_id=None, nonce):
        from .settings import get_settings
        settings = get_settings()
        if len(data) > settings.attachment_max_bytes: raise BusinessError('attachment_too_large', 413)
        if purpose not in PURPOSES or len(note) > 1000 or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', nonce):
            raise BusinessError('attachment_metadata_invalid', 422)
        kind = validate_file(filename, data); sha = hashlib.sha256(data).hexdigest()
        payload = hashlib.sha256(canonical([order_id, conversation_id, request_id, purpose, note, filename, sha]).encode()).hexdigest()
        with self.store.transaction() as c:
            # Read-only retries remain valid after the review completes.
            self.store._order(c, owner, order_id)
            previous = c.execute('SELECT '+META_COLUMNS+' FROM customer_attachments WHERE owner_user_id=? AND nonce=?', (owner, nonce)).fetchone()
            if previous:
                if previous['payload_hash'] != payload: raise BusinessError('attachment_idempotency_conflict', 409)
                return self._meta(previous)
            self._target(c, owner, order_id, conversation_id, request_id)
            count, total = c.execute('SELECT COUNT(*),COALESCE(SUM(size_bytes),0) FROM customer_attachments WHERE owner_user_id=? AND order_id=?', (owner, order_id)).fetchone()
            owner_total = c.execute('SELECT COALESCE(SUM(size_bytes),0) FROM customer_attachments WHERE owner_user_id=?', (owner,)).fetchone()[0]
            if count >= settings.attachment_max_per_order or total + len(data) > settings.attachment_order_max_bytes or owner_total + len(data) > settings.attachment_owner_max_bytes:
                raise BusinessError('attachment_quota_exceeded', 413)
            aid = uuid.uuid4().hex; now = self.store.clock().isoformat()
            c.execute('INSERT INTO customer_attachments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (aid, owner, order_id, conversation_id, request_id, purpose, note, filename, kind, len(data), sha, now, nonce, payload, data))
            c.execute('INSERT INTO attachment_audit(attachment_id,actor_id,event,created_at) VALUES (?,?,?,?)', (aid, owner, 'uploaded', now))
            return self._meta(c.execute('SELECT * FROM customer_attachments WHERE attachment_id=?', (aid,)).fetchone())

    def list(self, owner, order_id):
        with self.store.transaction() as c:
            self.store._order(c, owner, order_id)
            return [self._meta(r) for r in c.execute('SELECT '+META_COLUMNS+' FROM customer_attachments WHERE owner_user_id=? AND order_id=? ORDER BY created_at,attachment_id', (owner, order_id))]

    def download(self, aid, *, owner=None, staff_id=None, preview=False):
        if not owner and not staff_id: raise BusinessError('attachment_not_accessible', 404)
        with self.store.transaction() as c:
            row = c.execute('SELECT * FROM customer_attachments WHERE attachment_id=?', (aid,)).fetchone()
            if not row or (owner and row['owner_user_id'] != owner): raise BusinessError('attachment_not_accessible', 404)
            self.store._order(c, row['owner_user_id'], row['order_id'])
            action=('staff_' if staff_id else 'customer_')+('previewed' if preview else 'downloaded')
            c.execute('INSERT INTO attachment_audit(attachment_id,actor_id,event,created_at) VALUES (?,?,?,?)', (aid, staff_id or owner, action, self.store.clock().isoformat()))
            return self._meta(row), bytes(row['content'])

    def validate_references(self, c, request, ids):
        if len(ids) > 10 or len(ids) != len(set(ids)): raise BusinessError('attachment_references_invalid', 422)
        result = []
        for aid in ids:
            row = c.execute('SELECT '+META_COLUMNS+' FROM customer_attachments WHERE attachment_id=? AND owner_user_id=? AND order_id=?', (aid, request['owner_user_id'], request['order_id'])).fetchone()
            if not row or row['request_id'] not in {None, request['request_id']}: raise BusinessError('attachment_reference_not_accessible', 404)
            result.append({'attachment_id': aid, 'sha256': row['sha256'], 'size_bytes': row['size_bytes']})
        return result
