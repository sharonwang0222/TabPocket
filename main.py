import json
from fastapi import File, Form, UploadFile
from google import genai
from google.genai import types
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
import time
import asyncio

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

import asyncio

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_CLIENT = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
MAX_OCR_FILES = 2
MAX_SINGLE_IMAGE_BYTES = 4 * 1024 * 1024  # 4 MB


@app.post("/api/ocr/chord-sheet")
async def ocr_chord_sheet(
    files: List[UploadFile] = File(...),
    target_mode: str = Form("auto"),
):
    if not GEMINI_API_KEY or GEMINI_CLIENT is None:
        raise HTTPException(
            status_code=500,
            detail="尚未設定環境變數 GEMINI_API_KEY，請先在 Render Environment 設定金鑰",
        )
    if not files:
        raise HTTPException(status_code=400, detail="請至少上傳一張原譜圖片")
    if len(files) > MAX_OCR_FILES:
        raise HTTPException(status_code=400, detail=f"單次最多辨識 {MAX_OCR_FILES} 張圖片，請分批上傳")

    parts = []
    for f in files:
        raw_bytes = await f.read()
        if not raw_bytes:
            continue
        if len(raw_bytes) > MAX_SINGLE_IMAGE_BYTES:
            raise HTTPException(status_code=400, detail=f"圖片 {f.filename or ''} 超過 4MB 上限，請壓縮後再試")
        mime = f.content_type or "image/png"
        if mime not in ("image/png", "image/jpeg", "image/webp"):
            mime = "image/png"
        parts.append(types.Part.from_bytes(data=raw_bytes, mime_type=mime))

    if not parts:
        raise HTTPException(status_code=400, detail="上傳的圖片內容為空")

    prompt = f"""
你是一位專業吉他譜與彈唱譜轉錄助手。請仔細辨識附上的 {len(parts)} 張吉他譜／和弦譜圖片，並嚴格輸出 JSON（不要加任何 Markdown 標記）。
使用者指定的目標模式 target_mode = "{target_mode}"：
- 若 target_mode 為 "tab"，請盡力解析出六線譜小節放進 suggested_measures。
- 若 target_mode 為 "chord"，請解析出段落、和弦與逐字歌詞放進 chord_sheet（suggested_measures 給空陣列 []）。
- 若 target_mode 為 "auto"，請自動判斷圖片是「完整六線譜」或「純和弦歌詞譜」，並填入對應欄位。

JSON 必須完全符合以下結構：
{{
  "chord_sheet": [
    {{
      "section": "主歌 A",
      "lines": [
        {{
          "tokens": [
            {{"char": "字", "chord": "C"}},
            {{"char": "詞", "chord": ""}}
          ]
        }}
      ]
    }}
  ],
  "suggested_measures": [
    {{
      "chord": "Am7",
      "chordFrets": ["x", "0", "2", "0", "1", "0"],
      "voltaNumber": "",
      "voltaSpan": 1,
      "voltaClosed": true,
      "pmEnabled": false,
      "pmStartBeat": 1,
      "pmEndBeat": 4,
      "beats": [
        {{
          "duration": "4",
          "isRest": false,
          "special": "none",
          "beam": "",
          "action": "pluck",
          "arc": "",
          "strings": {{"5": "0", "3": "2"}},
          "lyric": "詞"
        }}
      ]
    }}
  ]
}}

規則補充：
1. strings 的鍵值必須是 "1" 到 "6"（"1" 為最細第1弦，"6" 為最粗第6弦），值為品位數字（如 "0", "2", "3"）或 "x"。
2. duration 可用值："1", "2", "4", "8", "16"。
3. chord_sheet 的 tokens 必須把歌詞拆成單一中文字或單一英文單字，和弦標在對應的起始字上，其餘字 chord 給 ""。
4. 若圖片中某項資料不存在，該陣列回傳 [] 即可。
"""

    models_to_try = ["gemini-2.5-flash", "gemini-2.0-flash"]
    response = None
    last_exc: Optional[Exception] = None

    try:
        for model_name in models_to_try:
            for attempt in range(2):
                try:
                    response = GEMINI_CLIENT.models.generate_content(
                        model=model_name,
                        contents=[prompt, *parts],
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            temperature=0.1,
                        ),
                    )
                    break
                except Exception as exc:
                    last_exc = exc
                    print(f"[OCR_TRY_FAIL] model={model_name} attempt={attempt+1} err={repr(exc)}", flush=True)
                    err_str = str(exc)
                    if ("503" in err_str or "429" in err_str) and attempt < 1:
                        await asyncio.sleep(1.2 * (attempt + 1))
                        continue
                    break
            if response is not None:
                break

        if response is None:
            raise last_exc or RuntimeError("所有模型皆未能成功回應")

        raw_text = (response.text or "").strip()
        if raw_text.startswith("```"):
            lines = raw_text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            raw_text = "\n".join(lines).strip()

        parsed = json.loads(raw_text or "{}")
    except HTTPException:
        raise
    except Exception as exc:
        print(f"[OCR_FINAL_ERROR] {repr(exc)}", flush=True)
        raise HTTPException(status_code=500, detail=f"Gemini 辨識失敗：{exc}")

    chord_sheet = parsed.get("chord_sheet") if isinstance(parsed.get("chord_sheet"), list) else []
    suggested_measures = (
        parsed.get("suggested_measures") if isinstance(parsed.get("suggested_measures"), list) else []
    )

    detected_text_count = sum(
        len(line.get("tokens", []))
        for sec in chord_sheet
        if isinstance(sec, dict)
        for line in sec.get("lines", [])
        if isinstance(line, dict)
    )
    if detected_text_count == 0:
        detected_text_count = sum(
            len(m.get("beats", [])) for m in suggested_measures if isinstance(m, dict)
        )

    return {
        "image_count": len(parts),
        "detected_text_count": detected_text_count,
        "chord_sheet": chord_sheet,
        "suggested_measures": suggested_measures,
    }