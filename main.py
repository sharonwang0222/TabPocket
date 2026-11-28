import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, List, Optional

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if not DATABASE_URL:
    raise RuntimeError("請設定環境變數 DATABASE_URL（Supabase PostgreSQL 連線字串）")

BASE_DIR = Path(__file__).resolve().parent
INDEX_PATH = (
    BASE_DIR / "static" / "index.html"
    if (BASE_DIR / "static" / "index.html").exists()
    else BASE_DIR / "index.html"
)

app = FastAPI(title="TabPocket API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_conn():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, _ = stored_hash.split("$", 1)
        return secrets.compare_digest(hash_password(password, salt), stored_hash)
    except ValueError:
        return False


class AuthPayload(BaseModel):
    username: str = Field(..., min_length=1, max_length=50)
    password: str = Field(..., min_length=1, max_length=128)


class SongPayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    capo: int = Field(0, ge=0, le=12)
    mode: str = Field("tab")
    bopomofo_key: str = Field("其他", max_length=10)
    measures: List[Any] = Field(default_factory=list)
    chord_sheet: List[Any] = Field(default_factory=list)


def get_current_user(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="尚未登入")
    token = authorization.removeprefix("Bearer ").strip()
    now = datetime.now(timezone.utc)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.id, u.username
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = %s AND s.expires_at > %s
            """,
            (token, now),
        )
        user = cur.fetchone()
    if not user:
        raise HTTPException(status_code=401, detail="登入已過期，請重新登入")
    return user


def _issue_session(cur, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(days=14)
    cur.execute(
        "INSERT INTO sessions (token, user_id, expires_at) VALUES (%s, %s, %s)",
        (token, user_id, expires_at),
    )
    return token


@app.get("/")
def serve_index():
    if INDEX_PATH.exists():
        return FileResponse(INDEX_PATH)
    return {"status": "ok", "message": "TabPocket backend is running"}


@app.post("/api/auth/register")
def register(payload: AuthPayload):
    username = payload.username.strip()
    pw_hash = hash_password(payload.password)
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (username, password_hash) VALUES (%s, %s) RETURNING id, username",
                (username, pw_hash),
            )
            user = cur.fetchone()
            token = _issue_session(cur, user["id"])
            conn.commit()
        return {"access_token": token, "token": token, "user": user}
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=400, detail="此帳號名稱已被註冊")


@app.post("/api/auth/login")
def login(payload: AuthPayload):
    username = payload.username.strip()
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, username, password_hash FROM users WHERE username = %s", (username,))
        user = cur.fetchone()

        # 若使用一鍵體驗 Demo 帳號且資料庫尚無 demo 帳號，自動建立一次方便展示
        if not user and username == "demo" and payload.password == "1234":
            cur.execute(
                "INSERT INTO users (username, password_hash) VALUES (%s, %s) RETURNING id, username",
                ("demo", hash_password("1234")),
            )
            user = cur.fetchone()
            token = _issue_session(cur, user["id"])
            conn.commit()
            return {"access_token": token, "token": token, "user": user}

        if not user or not verify_password(payload.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="帳號或密碼錯誤")

        token = _issue_session(cur, user["id"])
        conn.commit()
    return {"access_token": token, "token": token, "user": {"id": user["id"], "username": user["username"]}}


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE token = %s", (token,))
            conn.commit()
    return {"ok": True}


@app.get("/api/songs")
def list_songs(sort: str = Query(default="updated_desc"), user: dict = Depends(get_current_user)):
    order_map = {
        "updated_desc": "updated_at DESC",
        "updated_asc": "updated_at ASC",
        "title_asc": "title ASC",
        "title_desc": "title DESC",
        "created_desc": "created_at DESC",
    }
    order_clause = order_map.get(sort, "updated_at DESC")
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT id, title, capo, mode, bopomofo_key, updated_at
            FROM songs
            WHERE user_id = %s
            ORDER BY {order_clause}
            """,
            (user["id"],),
        )
        rows = cur.fetchall()
    return {"songs": rows}


@app.get("/api/songs/{song_id}")
def get_song(song_id: int, user: dict = Depends(get_current_user)):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, title, capo, mode, bopomofo_key, measures, chord_sheet, updated_at
            FROM songs
            WHERE id = %s AND user_id = %s
            """,
            (song_id, user["id"]),
        )
        song = cur.fetchone()
    if not song:
        raise HTTPException(status_code=404, detail="找不到該首樂譜")
    return song


@app.post("/api/songs")
def create_song(payload: SongPayload, user: dict = Depends(get_current_user)):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO songs (user_id, title, capo, mode, bopomofo_key, measures, chord_sheet)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id, title, capo, mode, bopomofo_key, measures, chord_sheet, updated_at
            """,
            (
                user["id"],
                payload.title.strip(),
                payload.capo,
                payload.mode,
                payload.bopomofo_key,
                Jsonb(payload.measures),
                Jsonb(payload.chord_sheet),
            ),
        )
        song = cur.fetchone()
        conn.commit()
    return song


@app.put("/api/songs/{song_id}")
def update_song(song_id: int, payload: SongPayload, user: dict = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE songs
            SET title = %s,
                capo = %s,
                mode = %s,
                bopomofo_key = %s,
                measures = %s,
                chord_sheet = %s,
                updated_at = %s
            WHERE id = %s AND user_id = %s
            RETURNING id, title, capo, mode, bopomofo_key, measures, chord_sheet, updated_at
            """,
            (
                payload.title.strip(),
                payload.capo,
                payload.mode,
                payload.bopomofo_key,
                Jsonb(payload.measures),
                Jsonb(payload.chord_sheet),
                now,
                song_id,
                user["id"],
            ),
        )
        song = cur.fetchone()
        conn.commit()
    if not song:
        raise HTTPException(status_code=404, detail="找不到該首樂譜或無權限修改")
    return song


@app.delete("/api/songs/{song_id}")
def delete_song(song_id: int, user: dict = Depends(get_current_user)):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM songs WHERE id = %s AND user_id = %s RETURNING id", (song_id, user["id"]))
        deleted = cur.fetchone()
        conn.commit()
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到該首樂譜")
    return {"ok": True}