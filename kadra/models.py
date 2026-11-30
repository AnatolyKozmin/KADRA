from sqlalchemy import Boolean, Column, ForeignKey, Integer, JSON, LargeBinary, String, Text, UniqueConstraint, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from .settings import DATABASE_URL

engine = create_engine(DATABASE_URL,connect_args={"check_same_thread":False,"timeout":20} if DATABASE_URL.startswith("sqlite") else {})
Session = sessionmaker(engine,expire_on_commit=False)
Base = declarative_base()

class User(Base):
    __tablename__ = "users"
    id = Column(Integer,primary_key=True)
    email = Column(String(254),unique=True,nullable=False)
    password = Column(Text,nullable=False)
    role = Column(String(16),default="client")
    consent = Column(Text)
    profile = Column(JSON)

class Token(Base):
    __tablename__ = "tokens"
    digest = Column(String(64),primary_key=True)
    user = Column(ForeignKey("users.id"),nullable=False)
    kind = Column(String(12))
    expires = Column(Integer)

class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer,primary_key=True)
    owner = Column(ForeignKey("users.id"),index=True)
    name = Column(LargeBinary)
    original = Column(LargeBinary)
    suffix = Column(String(10))
    profile = Column(JSON)
    state = Column(String(20),default="queued")
    lease = Column(String(64))
    lease_until = Column(Integer,default=0)
    extracted = Column(LargeBinary)
    report = Column(LargeBinary)
    error = Column(Text,default="")

class Rule(Base):
    __tablename__ = "rules"
    __table_args__ = (UniqueConstraint("code","version"),)
    id = Column(Integer,primary_key=True)
    code = Column(String(64))
    version = Column(Integer)
    title = Column(Text)
    severity = Column(String(12))
    condition = Column(JSON)
    assertion = Column(JSON)
    article = Column(Text)
    source = Column(Text)
    excerpt = Column(Text)
    consequence = Column(Text)
    remedy = Column(Text)
    author = Column(ForeignKey("users.id"))
    reviewer = Column(ForeignKey("users.id"))
    state = Column(String(16),default="review")

class Lead(Base):
    __tablename__ = "leads"
    id = Column(Integer,primary_key=True)
    kind = Column(String(40))
    contact = Column(LargeBinary)
    score = Column(Integer,nullable=True)

class Audit(Base):
    __tablename__ = "audit"
    id = Column(Integer,primary_key=True)
    actor = Column(Integer,nullable=True)
    action = Column(String(80))
    target = Column(String(80))
    at = Column(Integer)
