import secrets
import time
from sqlalchemy import and_, or_, select, update
from .engine import extract, pack, unseal, unpack
from .models import Base, Document, Session, engine

def run_one():
    now = int(time.time())
    available = or_(Document.state=="queued",and_(Document.state=="extracting",Document.lease_until<now))
    lease = secrets.token_hex(16)
    with Session.begin() as db:
        index = db.scalar(select(Document.id).where(available).order_by(Document.id).limit(1))
        if index is None:
            return False
        claimed = db.execute(update(Document).where(Document.id==index,available).values(state="extracting",lease=lease,lease_until=now+4200))
        if not claimed.rowcount:
            return True
        doc = db.get(Document,index)
        suffix, raw = doc.suffix, unseal(doc.original)
    try:
        if suffix=="photos":
            import base64
            import json
            text = "\n".join(extract(base64.b64decode(page),"jpg")["text"] for page in json.loads(raw))
            from .engine import extract_fields
            result = extract_fields(text)
        else:
            result = extract(raw,suffix)
        values = dict(state="review",extracted=pack(result),error="")
    except Exception as exc:
        message = str(exc) if type(exc) is ValueError else "Файл не удалось прочитать. Проверьте формат и загрузите новую копию."
        values = dict(state="failed",error=message[:240])
    with Session.begin() as db:
        db.execute(update(Document).where(Document.id==index,Document.lease==lease).values(**values,lease=None))
    return True

if __name__ == "__main__":
    Base.metadata.create_all(engine)
    while True:
        if not run_one():
            time.sleep(0.8)
