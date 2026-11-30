import os
from pathlib import Path
from cryptography.fernet import Fernet

BASE = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("KADRA_DATA", BASE / "var"))
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA / 'kadra.db'}")
LOCAL = os.getenv("KADRA_LOCAL","1") == "1"
FILE_KEY = os.getenv("KADRA_FILE_KEY")
if not FILE_KEY:
    if not LOCAL:
        raise RuntimeError("Задайте KADRA_FILE_KEY в окружении сервера.")
    key = DATA / "files.key"
    if not key.exists():
        tmp = DATA / f"key-{os.getpid()}.tmp"
        with open(os.open(tmp, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600),"wb") as out:
            out.write(Fernet.generate_key())
        try:
            os.link(tmp,key)
        except FileExistsError:
            pass
        finally:
            tmp.unlink()
    FILE_KEY = key.read_bytes()
CONSENT_VERSION = os.getenv("KADRA_CONSENT_VERSION","local-demo-v1")
MODEL_URL = os.getenv("KADRA_MODEL_URL","")
MODEL_NAME = os.getenv("KADRA_MODEL_NAME","")
