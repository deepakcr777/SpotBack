"""Private file storage with two backends: local disk (dev) and S3-compatible object storage (production).
Files are never reachable by a public URL; the app streams them after an authorisation check."""
import os, re, time, uuid
from io import BytesIO
from flask import current_app

IMAGES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
IMAGES_AND_PDF = {**IMAGES, "application/pdf": ".pdf"}
MIME_BY_EXT = {v: k for k, v in IMAGES_AND_PDF.items()}
KEY_RE = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|pdf)$")

class UploadError(ValueError):
    pass

def sniff(head):
    """Detect type from file content, never from filename or client-supplied MIME."""
    if head[:3] == b"\xff\xd8\xff": return "image/jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n": return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP": return "image/webp"
    if head[:5] == b"%PDF-": return "application/pdf"
    return None

def mime_for(key): return MIME_BY_EXT[os.path.splitext(key)[1]]
def _s3(): return current_app.config["STORAGE_BACKEND"] == "s3"

def _client():
    import boto3
    c = current_app.config
    return boto3.client("s3", region_name=c.get("S3_REGION") or None, endpoint_url=c.get("S3_ENDPOINT_URL") or None)

def _dir():
    d = os.path.abspath(current_app.config["PRIVATE_UPLOAD_DIR"]); os.makedirs(d, exist_ok=True); return d

def save_upload(fs, allowed=IMAGES, max_bytes=5 * 1024 * 1024):
    data = fs.read(max_bytes + 1)
    if not data: raise UploadError("Uploaded file is empty.")
    if len(data) > max_bytes: raise UploadError("Each file must be 5 MB or smaller.")
    mime = sniff(data[:16])
    if mime not in allowed: raise UploadError("Only JPEG, PNG or WEBP images are allowed." if allowed is IMAGES else "Only JPEG, PNG, WEBP or PDF files are allowed.")
    key = uuid.uuid4().hex + allowed[mime]
    if _s3(): _client().put_object(Bucket=current_app.config["S3_BUCKET"], Key=key, Body=data, ContentType=mime)
    else:
        with open(os.path.join(_dir(), key), "wb") as fh: fh.write(data)
    return key

def open_file(key):
    """Return a readable binary file object, or None. Rejects any key that isn't our own random format."""
    if not KEY_RE.match(key or ""): return None
    if _s3():
        try: return BytesIO(_client().get_object(Bucket=current_app.config["S3_BUCKET"], Key=key)["Body"].read())
        except Exception: return None
    p = os.path.join(_dir(), key)
    return open(p, "rb") if os.path.isfile(p) else None

def path_for(key):
    if not KEY_RE.match(key or "") or _s3(): return None
    p = os.path.join(_dir(), key); return p if os.path.isfile(p) else None

def delete(key):
    if not KEY_RE.match(key or ""): return
    if _s3(): _client().delete_object(Bucket=current_app.config["S3_BUCKET"], Key=key)
    elif path_for(key): os.remove(path_for(key))

def list_keys():
    """Yield (key, age_seconds) for stored files; used by the orphan-cleanup command."""
    now = time.time()
    if _s3():
        for page in _client().get_paginator("list_objects_v2").paginate(Bucket=current_app.config["S3_BUCKET"]):
            for o in page.get("Contents", []):
                if KEY_RE.match(o["Key"]): yield o["Key"], now - o["LastModified"].timestamp()
    else:
        for e in os.scandir(_dir()):
            if KEY_RE.match(e.name): yield e.name, now - e.stat().st_mtime
