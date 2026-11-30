import hashlib
import secrets
import time
from contextlib import asynccontextmanager
from typing import Annotated
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from .models import Base, Session, engine, User, Token, Document, Rule, Audit
from .engine import seal, unseal, pack, unpack, evaluate, render_pdf, validate_expr, FIELDS
from . import settings

@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(engine)
    yield

app = FastAPI(title="КАДРА",lifespan=lifespan)
passwords = PasswordHasher()

def database():
    with Session() as db:
        yield db

DB = Annotated[Session, Depends(database)]

def current(request: Request, db: DB):
    digest = hashlib.sha256(request.cookies.get("session","").encode()).hexdigest()
    token = db.get(Token,digest)
    if not token or token.kind != "session" or token.expires < time.time():
        raise HTTPException(401,"Войдите в аккаунт")
    return db.get(User,token.user)

Actor = Annotated[User,Depends(current)]

@app.middleware("http")
async def protect(request, call_next):
    if request.method not in ("GET","HEAD","OPTIONS") and request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
            return Response(status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response

def audit(db,user,action,target):
    db.add(Audit(actor=user.id,action=action,target=str(target),at=int(time.time())))

class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=10,max_length=200)

@app.post("/api/register")
def register(body: Credentials, db: DB):
    email = body.email.strip().lower()
    if "@" not in email or db.scalar(select(User).where(User.email==email)):
        raise HTTPException(400,"Проверьте адрес или войдите в существующий аккаунт")
    db.add(User(email=email,password=passwords.hash(body.password)))
    db.commit()
    return {"ok":True}

@app.post("/api/login")
def login(body: Credentials, response: Response, db: DB):
    user = db.scalar(select(User).where(User.email==body.email.strip().lower()))
    try:
        passwords.verify(user.password if user else passwords.hash("dummy-password"),body.password)
        if not user:
            raise ValueError()
    except (VerificationError,ValueError):
        raise HTTPException(401,"Неверный адрес или пароль")
    raw = secrets.token_urlsafe(32)
    db.add(Token(digest=hashlib.sha256(raw.encode()).hexdigest(),user=user.id,kind="session",expires=int(time.time())+86400))
    audit(db,user,"login",user.id)
    db.commit()
    response.set_cookie("session",raw,httponly=True,secure=not settings.LOCAL,samesite="strict",max_age=86400)
    return {"ok":True}

@app.post("/api/logout")
def logout(request: Request,response: Response,db: DB):
    token = db.get(Token,hashlib.sha256(request.cookies.get("session","").encode()).hexdigest())
    if token:
        db.delete(token)
        db.commit()
    response.delete_cookie("session")
    return {"ok":True}

@app.get("/api/me")
def me(user: Actor):
    return {"email":user.email,"role":user.role,"consent":user.consent,"profile":user.profile,"consent_version":settings.CONSENT_VERSION}

class IntakeBody(BaseModel):
    size: int = Field(ge=1,le=1000000)
    industry: str = Field(max_length=150)
    schedule: str = Field(max_length=150)
    has_remote: bool
    has_part_time: bool
    consent: bool

@app.post("/api/intake")
def intake(body: IntakeBody,user: Actor,db: DB):
    if not body.consent:
        raise HTTPException(400,"Нужно согласие до загрузки")
    user.profile = body.model_dump(exclude={"consent"})
    user.consent = settings.CONSENT_VERSION
    audit(db,user,"consent",settings.CONSENT_VERSION)
    db.commit()
    return {"ok":True}

@app.post("/api/documents")
async def upload(request: Request,user: Actor,db: DB):
    if user.consent != settings.CONSENT_VERSION or not user.profile:
        raise HTTPException(400,"Сначала заполните анкету и подтвердите согласие")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>20*1024**2:
            raise HTTPException(413,"Максимум 20 МБ")
    suffix = request.headers.get("x-file-extension","").lower()
    valid = (suffix=="pdf" and data.startswith(b"%PDF")) or (suffix=="docx" and data.startswith(b"PK")) or (suffix in ("jpg","jpeg","png") and (data.startswith(b"\xff\xd8") or data.startswith(b"\x89PNG")))
    if not valid:
        raise HTTPException(400,"Загрузите PDF, DOCX, JPEG или PNG")
    doc = Document(owner=user.id,name=seal(("Договор."+suffix).encode()),original=seal(bytes(data)),suffix=suffix,profile=user.profile)
    db.add(doc)
    db.flush()
    audit(db,user,"upload",doc.id)
    db.commit()
    return {"id":doc.id}

def owned(db,user,index):
    doc = db.get(Document,index)
    if not doc or doc.owner!=user.id:
        raise HTTPException(404,"Документ не найден")
    return doc

@app.get("/api/documents")
def listing(user: Actor,db: DB):
    return [{"id":d.id,"name":unseal(d.name).decode(),"state":d.state,"error":d.error} for d in db.scalars(select(Document).where(Document.owner==user.id).order_by(Document.id.desc()))]

@app.get("/api/documents/{index}")
def detail(index: int,user: Actor,db: DB):
    doc = owned(db,user,index)
    return {"id":doc.id,"state":doc.state,"error":doc.error,"extracted":unpack(doc.extracted) if doc.extracted else None,"report":unpack(doc.report) if doc.report else None}

class ReviewBody(BaseModel):
    text: str = Field(max_length=300000)
    fields: dict[str,str]
    uncertain: list[str] = []

@app.post("/api/documents/{index}/check")
def check(index: int,body: ReviewBody,user: Actor,db: DB):
    doc = db.scalar(select(Document).where(Document.id==index).with_for_update())
    if not doc or doc.owner!=user.id:
        raise HTTPException(404,"Документ не найден")
    if doc.state=="ready":
        return {"ok":True}
    if doc.state!="review" or set(body.fields)!=set(FIELDS):
        raise HTTPException(409,"Обновите состояние документа")
    rules = {}
    for rule in db.scalars(select(Rule).where(Rule.state=="published").order_by(Rule.version)):
        rules[rule.code] = rule
    result = evaluate(rules.values(),doc.profile,body.model_dump(),body.uncertain)
    doc.extracted = pack(body.model_dump())
    doc.report = pack(result)
    doc.state = "ready"
    audit(db,user,"check",index)
    db.commit()
    return {"ok":True}

@app.get("/api/documents/{index}/pdf")
def pdf(index: int,user: Actor,db: DB):
    doc = owned(db,user,index)
    if not doc.report:
        raise HTTPException(409,"Отчёт ещё не готов")
    audit(db,user,"download",index)
    db.commit()
    return Response(render_pdf(unpack(doc.report)),media_type="application/pdf",headers={"Content-Disposition":"attachment; filename=kadra-report.pdf"})

@app.delete("/api/documents/{index}")
def delete(index: int,user: Actor,db: DB):
    doc = owned(db,user,index)
    db.delete(doc)
    audit(db,user,"delete",index)
    db.commit()
    return {"ok":True}

class RuleBody(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    title: str = Field(max_length=200)
    severity: str = Field(pattern="^(high|medium|low)$")
    condition: dict = {}
    assertion: dict
    article: str
    source: str = Field(pattern=r"^https://")
    excerpt: str = Field(min_length=1,max_length=15000)
    consequence: str
    remedy: str

def lawyer(user):
    if user.role not in ("lawyer","admin"):
        raise HTTPException(403,"Нужна роль юриста")

@app.get("/api/rules")
def rules(user: Actor,db: DB):
    lawyer(user)
    return [{"id":r.id,**{k:getattr(r,k) for k in RuleBody.model_fields},"version":r.version,"state":r.state,"author":r.author} for r in db.scalars(select(Rule).order_by(Rule.id.desc()))]

@app.post("/api/rules")
def create_rule(body: RuleBody,user: Actor,db: DB):
    lawyer(user)
    try:
        validate_expr(body.condition,optional=True)
        validate_expr(body.assertion)
    except ValueError as exc:
        raise HTTPException(400,str(exc))
    old = db.scalar(select(Rule).where(Rule.code==body.code).order_by(Rule.version.desc()))
    rule = Rule(**body.model_dump(),version=old.version+1 if old else 1,author=user.id)
    db.add(rule)
    audit(db,user,"rule_create",body.code)
    db.commit()
    return {"id":rule.id}

@app.post("/api/rules/{index}/approve")
def approve(index:int,user:Actor,db:DB):
    lawyer(user)
    rule = db.get(Rule,index)
    if not rule:
        raise HTTPException(404,"Правило не найдено")
    if rule.author==user.id or rule.state!="review":
        raise HTTPException(409,"Нужна рецензия другого юриста")
    rule.reviewer,rule.state = user.id,"published"
    audit(db,user,"rule_publish",index)
    db.commit()
    return {"ok":True}

app.mount("/assets",StaticFiles(directory=settings.BASE/"frontend"),name="assets")

@app.get("/{path:path}")
def frontend(path:str):
    if path.startswith("api/"):
        raise HTTPException(404)
    return FileResponse(settings.BASE/"frontend"/"index.html")
