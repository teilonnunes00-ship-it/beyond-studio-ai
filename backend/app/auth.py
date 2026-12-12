import hashlib, hmac, secrets
from fastapi import Header, HTTPException
from . import db

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return f"{salt}${dk.hex()}"

def check_password(password: str, stored: str) -> bool:
    try:
        salt, expected = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return hmac.compare_digest(dk.hex(), expected)

def create_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    db.insert("sessions", {"token": token, "user_id": user_id, "created_at": db.now()})
    return token

def current_user(authorization: str = Header(default="")):
    token = authorization.replace("Bearer ", "").strip()
    if not token:
        raise HTTPException(401, "Faça login para continuar")
    row = db.one("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?", (token,))
    if not row:
        raise HTTPException(401, "Sessão inválida")
    return row
