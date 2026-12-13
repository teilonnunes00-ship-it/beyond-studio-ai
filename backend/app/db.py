"""Camada de dados do MVP (SQLite). Interface isolada para migrar a PostgreSQL."""
import json, sqlite3, threading, uuid
from datetime import datetime, timezone
from .config import DB_PATH

_lock = threading.Lock()

def now():
    return datetime.now(timezone.utc).isoformat()

def uid():
    return uuid.uuid4().hex[:16]

def conn():
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    return c

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT,
 password_hash TEXT NOT NULL, created_at TEXT);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS projects(
 id TEXT PRIMARY KEY, owner_id TEXT, title TEXT, idea TEXT, style TEXT,
 aspect TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS characters(
 id TEXT PRIMARY KEY, project_id TEXT, name TEXT, role TEXT, age_visual TEXT,
 appearance TEXT, hair TEXT, wardrobe TEXT, traits TEXT, personality TEXT,
 voice TEXT, reference_notes TEXT, seed INTEGER, color TEXT, created_at TEXT,
 reference_image TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS productions(
 id TEXT PRIMARY KEY, project_id TEXT, owner_id TEXT, title TEXT, idea TEXT,
 script TEXT, style TEXT, aspect TEXT, duration_seconds INTEGER, engine TEXT,
 status TEXT, progress INTEGER DEFAULT 0, stage TEXT, bible_json TEXT,
 output_path TEXT, srt_path TEXT, qc_json TEXT, error TEXT,
 created_at TEXT, updated_at TEXT, preset TEXT DEFAULT 'profissional',
 gpu TEXT DEFAULT 'rtx4090_community', use_keyframe INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS scenes(
 id TEXT PRIMARY KEY, production_id TEXT, idx INTEGER, sequence_name TEXT,
 title TEXT, location TEXT, action TEXT, narration TEXT, dialogue TEXT,
 camera TEXT, prompt TEXT, negative_prompt TEXT, duration_seconds REAL,
 character_names TEXT, continuity TEXT, status TEXT, clip_path TEXT,
 keyframe_path TEXT, seed INTEGER, error TEXT);
CREATE TABLE IF NOT EXISTS events(
 id TEXT PRIMARY KEY, production_id TEXT, agent TEXT, message TEXT, created_at TEXT);
"""

def init():
    with _lock, conn() as c:
        c.executescript(SCHEMA)
        # Migrações aditivas (bancos antigos continuam funcionando).
        migrations = {
            "productions": {"preset": "TEXT DEFAULT 'profissional'",
                            "gpu": "TEXT DEFAULT 'rtx4090_community'",
                            "use_keyframe": "INTEGER DEFAULT 0",
                            # Legendas animadas + textos na tela editáveis
                            "subtitle_style_json": "TEXT",
                            "screen_texts_json": "TEXT",
                            "opening_title": "TEXT DEFAULT ''",
                            "final_cta": "TEXT DEFAULT ''"},
            "characters": {"reference_image": "TEXT DEFAULT ''"},
            # Editor de timeline: origem da cena + backup p/ desfazer troca
            "scenes": {"origin": "TEXT DEFAULT 'generated'",
                       "origin_meta": "TEXT",
                       "backup_clip_path": "TEXT",
                       "backup_duration": "REAL",
                       "backup_origin": "TEXT"},
        }
        for table, columns in migrations.items():
            existing = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            for col, decl in columns.items():
                if col not in existing:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")

def q(sql, args=()):
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]

def one(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None

def run(sql, args=()):
    with _lock, conn() as c:
        c.execute(sql, args)

def insert(table, data):
    cols = ",".join(data.keys())
    marks = ",".join("?" * len(data))
    run(f"INSERT INTO {table}({cols}) VALUES({marks})", tuple(data.values()))
    return data

def update(table, row_id, data):
    sets = ",".join(f"{k}=?" for k in data)
    run(f"UPDATE {table} SET {sets} WHERE id=?", tuple(data.values()) + (row_id,))

def event(production_id, agent, message):
    insert("events", {"id": uid(), "production_id": production_id,
                      "agent": agent, "message": message, "created_at": now()})

def dumps(obj):
    return json.dumps(obj, ensure_ascii=False)

def loads(text, default=None):
    try:
        return json.loads(text) if text else default
    except Exception:
        return default
