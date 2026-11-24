import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "guitar_tabs.db"
STATIC_DIR = BASE_DIR / "static"

BOPO_ORDER = [
    "ㄅ", "ㄆ", "ㄇ", "ㄈ", "ㄉ", "ㄊ", "ㄋ", "ㄌ", "ㄍ", "ㄎ", "ㄏ",
    "ㄐ", "ㄑ", "ㄒ", "ㄓ", "ㄔ", "ㄕ", "ㄖ", "ㄗ", "ㄘ", "ㄙ",
    "ㄧ", "ㄨ", "ㄩ", "ㄚ", "ㄛ", "ㄜ", "ㄝ", "ㄞ", "ㄟ", "ㄠ", "ㄡ",
    "ㄢ", "ㄣ", "ㄤ", "ㄥ", "ㄦ", "英數", "其他"
]
BOPO_RANK = {k: idx for idx, k in enumerate(BOPO_ORDER)}

CHAR_BOPO_MAP = {
    "八": "ㄅ", "把": "ㄅ", "百": "ㄅ", "白": "ㄅ", "半": "ㄅ", "幫": "ㄅ", "寶": "ㄅ", "抱": "ㄅ",
    "北": "ㄅ", "背": "ㄅ", "本": "ㄅ", "比": "ㄅ", "邊": "ㄅ", "變": "ㄅ", "別": "ㄅ", "冰": "ㄅ", "不": "ㄅ",
    "怕": "ㄆ", "拍": "ㄆ", "牌": "ㄆ", "旁": "ㄆ", "跑": "ㄆ", "泡": "ㄆ", "配": "ㄆ", "朋": "ㄆ",
    "片": "ㄆ", "漂": "ㄆ", "票": "ㄆ", "平": "ㄆ", "破": "ㄆ",
    "媽": "ㄇ", "麻": "ㄇ", "馬": "ㄇ", "買": "ㄇ", "滿": "ㄇ", "慢": "ㄇ", "毛": "ㄇ", "沒": "ㄇ",
    "每": "ㄇ", "美": "ㄇ", "妹": "ㄇ", "門": "ㄇ", "夢": "ㄇ", "迷": "ㄇ", "面": "ㄇ", "明": "ㄇ", "命": "ㄇ",
    "發": "ㄈ", "法": "ㄈ", "反": "ㄈ", "飯": "ㄈ", "方": "ㄈ", "放": "ㄈ", "飛": "ㄈ", "非": "ㄈ",
    "分": "ㄈ", "風": "ㄈ", "鳳": "ㄈ", "佛": "ㄈ",
    "大": "ㄉ", "代": "ㄉ", "帶": "ㄉ", "單": "ㄉ", "但": "ㄉ", "當": "ㄉ", "刀": "ㄉ", "倒": "ㄉ",
    "道": "ㄉ", "得": "ㄉ", "燈": "ㄉ", "等": "ㄉ", "低": "ㄉ", "地": "ㄉ", "點": "ㄉ", "掉": "ㄉ",
    "定": "ㄉ", "東": "ㄉ", "冬": "ㄉ", "懂": "ㄉ", "都": "ㄉ", "獨": "ㄉ", "對": "ㄉ", "多": "ㄉ",
    "他": "ㄊ", "她": "ㄊ", "它": "ㄊ", "台": "ㄊ", "太": "ㄊ", "談": "ㄊ", "湯": "ㄊ", "糖": "ㄊ",
    "逃": "ㄊ", "天": "ㄊ", "甜": "ㄊ", "跳": "ㄊ", "聽": "ㄊ", "停": "ㄊ", "通": "ㄊ", "同": "ㄊ",
    "頭": "ㄊ", "圖": "ㄊ", "退": "ㄊ",
    "那": "ㄋ", "哪": "ㄋ", "男": "ㄋ", "南": "ㄋ", "難": "ㄋ", "鬧": "ㄋ", "內": "ㄋ", "能": "ㄋ",
    "你": "ㄋ", "年": "ㄋ", "念": "ㄋ", "娘": "ㄋ", "鳥": "ㄋ", "您": "ㄋ", "牛": "ㄋ", "暖": "ㄋ",
    "拉": "ㄌ", "來": "ㄌ", "藍": "ㄌ", "蘭": "ㄌ", "懶": "ㄌ", "浪": "ㄌ", "老": "ㄌ", "樂": "ㄌ",
    "雷": "ㄌ", "累": "ㄌ", "冷": "ㄌ", "離": "ㄌ", "力": "ㄌ", "裡": "ㄌ", "連": "ㄌ", "戀": "ㄌ",
    "亮": "ㄌ", "聊": "ㄌ", "了": "ㄌ", "林": "ㄌ", "靈": "ㄌ", "流": "ㄌ", "留": "ㄌ", "龍": "ㄌ",
    "路": "ㄌ", "綠": "ㄌ", "亂": "ㄌ",
    "該": "ㄍ", "敢": "ㄍ", "感": "ㄍ", "剛": "ㄍ", "高": "ㄍ", "告": "ㄍ", "歌": "ㄍ", "跟": "ㄍ",
    "更": "ㄍ", "公": "ㄍ", "共": "ㄍ", "狗": "ㄍ", "孤": "ㄍ", "姑": "ㄍ", "古": "ㄍ", "故": "ㄍ",
    "關": "ㄍ", "光": "ㄍ", "廣": "ㄍ", "鬼": "ㄍ", "貴": "ㄍ", "過": "ㄍ",
    "開": "ㄎ", "看": "ㄎ", "康": "ㄎ", "靠": "ㄎ", "可": "ㄎ", "刻": "ㄎ", "客": "ㄎ", "肯": "ㄎ",
    "空": "ㄎ", "口": "ㄎ", "苦": "ㄎ", "快": "ㄎ", "塊": "ㄎ",
    "哈": "ㄏ", "海": "ㄏ", "還": "ㄏ", "喊": "ㄏ", "好": "ㄏ", "號": "ㄏ", "喝": "ㄏ", "河": "ㄏ",
    "和": "ㄏ", "黑": "ㄏ", "很": "ㄏ", "恨": "ㄏ", "紅": "ㄏ", "後": "ㄏ", "湖": "ㄏ", "花": "ㄏ",
    "滑": "ㄏ", "畫": "ㄏ", "話": "ㄏ", "懷": "ㄏ", "歡": "ㄏ", "黃": "ㄏ", "回": "ㄏ", "會": "ㄏ", "火": "ㄏ",
    "家": "ㄐ", "假": "ㄐ", "尖": "ㄐ", "間": "ㄐ", "江": "ㄐ", "交": "ㄐ", "驕": "ㄐ", "腳": "ㄐ",
    "叫": "ㄐ", "接": "ㄐ", "街": "ㄐ", "節": "ㄐ", "結": "ㄐ", "解": "ㄐ", "今": "ㄐ", "金": "ㄐ",
    "緊": "ㄐ", "進": "ㄐ", "近": "ㄐ", "京": "ㄐ", "經": "ㄐ", "精": "ㄐ", "九": "ㄐ", "久": "ㄐ",
    "酒": "ㄐ", "舊": "ㄐ", "就": "ㄐ", "居": "ㄐ", "舉": "ㄐ", "句": "ㄐ", "絕": "ㄐ", "軍": "ㄐ",
    "七": "ㄑ", "起": "ㄑ", "氣": "ㄑ", "千": "ㄑ", "前": "ㄑ", "淺": "ㄑ", "牽": "ㄑ", "欠": "ㄑ",
    "強": "ㄑ", "橋": "ㄑ", "切": "ㄑ", "親": "ㄑ", "青": "ㄑ", "輕": "ㄑ", "情": "ㄑ", "晴": "ㄑ",
    "秋": "ㄑ", "求": "ㄑ", "球": "ㄑ", "去": "ㄑ", "全": "ㄑ", "缺": "ㄑ",
    "西": "ㄒ", "希": "ㄒ", "惜": "ㄒ", "喜": "ㄒ", "戲": "ㄒ", "下": "ㄒ", "夏": "ㄒ", "先": "ㄒ",
    "鮮": "ㄒ", "想": "ㄒ", "向": "ㄒ", "像": "ㄒ", "消": "ㄒ", "小": "ㄒ", "笑": "ㄒ", "寫": "ㄒ",
    "心": "ㄒ", "新": "ㄒ", "星": "ㄒ", "行": "ㄒ", "醒": "ㄒ", "姓": "ㄒ", "修": "ㄒ", "休": "ㄒ",
    "需": "ㄒ", "許": "ㄒ", "雪": "ㄒ", "尋": "ㄒ",
    "知": "ㄓ", "只": "ㄓ", "支": "ㄓ", "直": "ㄓ", "止": "ㄓ", "指": "ㄓ", "至": "ㄓ", "志": "ㄓ",
    "中": "ㄓ", "終": "ㄓ", "鐘": "ㄓ", "種": "ㄓ", "重": "ㄓ", "周": "ㄓ", "豬": "ㄓ", "主": "ㄓ",
    "住": "ㄓ", "祝": "ㄓ", "追": "ㄓ", "準": "ㄓ", "桌": "ㄓ", "著": "ㄓ", "自": "ㄓ", "字": "ㄓ",
    "總": "ㄓ", "走": "ㄓ",
    "昌": "ㄔ", "長": "ㄔ", "常": "ㄔ", "唱": "ㄔ", "超": "ㄔ", "朝": "ㄔ", "車": "ㄔ", "塵": "ㄔ",
    "成": "ㄔ", "城": "ㄔ", "吃": "ㄔ", "尺": "ㄔ", "充": "ㄔ", "出": "ㄔ", "初": "ㄔ", "春": "ㄔ", "純": "ㄔ",
    "十": "ㄕ", "石": "ㄕ", "時": "ㄕ", "什": "ㄕ", "失": "ㄕ", "詩": "ㄕ", "始": "ㄕ", "世": "ㄕ",
    "是": "ㄕ", "室": "ㄕ", "手": "ㄕ", "守": "ㄕ", "首": "ㄕ", "受": "ㄕ", "書": "ㄕ", "舒": "ㄕ",
    "樹": "ㄕ", "雙": "ㄕ", "誰": "ㄕ", "水": "ㄕ", "睡": "ㄕ", "順": "ㄕ", "說": "ㄕ", "思": "ㄕ",
    "死": "ㄕ", "四": "ㄕ", "送": "ㄕ", "松": "ㄕ", "所": "ㄕ",
    "日": "ㄖ", "入": "ㄖ", "如": "ㄖ", "若": "ㄖ", "熱": "ㄖ", "人": "ㄖ", "認": "ㄖ", "容": "ㄖ",
    "柔": "ㄖ", "肉": "ㄖ",
    "在": "ㄗ", "再": "ㄗ", "早": "ㄗ", "怎": "ㄗ", "租": "ㄗ", "足": "ㄗ", "最": "ㄗ", "醉": "ㄗ",
    "尊": "ㄗ", "昨": "ㄗ", "左": "ㄗ", "作": "ㄗ", "坐": "ㄗ", "做": "ㄗ",
    "猜": "ㄘ", "才": "ㄘ", "菜": "ㄘ", "殘": "ㄘ", "草": "ㄘ", "側": "ㄘ", "曾": "ㄘ", "茶": "ㄘ",
    "差": "ㄘ", "拆": "ㄘ", "此": "ㄘ", "次": "ㄘ", "從": "ㄘ", "湊": "ㄘ", "粗": "ㄘ", "吹": "ㄘ",
    "詞": "ㄘ", "辭": "ㄘ", "錯": "ㄘ",
    "三": "ㄙ", "散": "ㄙ", "色": "ㄙ", "森": "ㄙ", "殺": "ㄙ", "山": "ㄙ", "傷": "ㄙ", "少": "ㄙ",
    "深": "ㄙ", "生": "ㄙ", "聲": "ㄙ", "碎": "ㄙ", "歲": "ㄙ",
    "一": "ㄧ", "衣": "ㄧ", "依": "ㄧ", "以": "ㄧ", "已": "ㄧ", "意": "ㄧ", "憶": "ㄧ", "因": "ㄧ",
    "陰": "ㄧ", "銀": "ㄧ", "印": "ㄧ", "英": "ㄧ", "櫻": "ㄧ", "影": "ㄧ", "硬": "ㄧ", "擁": "ㄧ",
    "勇": "ㄧ", "用": "ㄧ", "優": "ㄧ", "憂": "ㄧ", "由": "ㄧ", "油": "ㄧ", "遊": "ㄧ", "友": "ㄧ",
    "有": "ㄧ", "又": "ㄧ",
    "五": "ㄨ", "午": "ㄨ", "舞": "ㄨ", "物": "ㄨ", "霧": "ㄨ", "我": "ㄨ", "無": "ㄨ", "屋": "ㄨ",
    "烏": "ㄨ", "忘": "ㄨ", "望": "ㄨ", "往": "ㄨ", "微": "ㄨ", "為": "ㄨ", "維": "ㄨ", "尾": "ㄨ",
    "未": "ㄨ", "位": "ㄨ", "溫": "ㄨ", "文": "ㄨ", "問": "ㄨ", "握": "ㄨ",
    "魚": "ㄩ", "雨": "ㄩ", "語": "ㄩ", "玉": "ㄩ", "遇": "ㄩ", "遠": "ㄩ", "願": "ㄩ", "月": "ㄩ",
    "越": "ㄩ", "雲": "ㄩ", "運": "ㄩ",
    "啊": "ㄚ", "阿": "ㄚ", "愛": "ㄚ", "安": "ㄚ", "暗": "ㄚ", "昂": "ㄚ",
    "哦": "ㄛ", "歐": "ㄛ",
    "鵝": "ㄜ", "惡": "ㄜ", "恩": "ㄜ",
    "哎": "ㄞ", "哀": "ㄞ",
    "凹": "ㄠ", "熬": "ㄠ", "傲": "ㄠ",
    "偶": "ㄡ",
    "兒": "ㄦ", "耳": "ㄦ", "二": "ㄦ",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def guess_bopomofo_key(title: str) -> str:
    trimmed = (title or "").strip()
    if not trimmed:
        return "其他"
    first = trimmed[0]
    if first in CHAR_BOPO_MAP:
        return CHAR_BOPO_MAP[first]
    if first.isascii() and first.isalnum():
        return "英數"
    return "其他"


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    actual_hash = hash_password(password, salt)
    return hmac.compare_digest(actual_hash, stored_hash)


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username VARCHAR(50) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token VARCHAR(128) PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS songs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title VARCHAR(120) NOT NULL,
                bopomofo_key VARCHAR(10) NOT NULL DEFAULT '其他',
                measures_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_songs_user_id ON songs(user_id);
            """
        )


def seed_demo_data() -> None:
    with get_db() as conn:
        row = conn.execute("SELECT id FROM users WHERE username = 'demo'").fetchone()
        if row:
            return
        ts = now_iso()
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
            ("demo", hash_password("1234"), ts),
        )
        demo_uid = cur.lastrowid
        sample_songs = [
            (
                "晴天（前奏範例）",
                "ㄑ",
                [
                    {
                        "chord": "G",
                        "chordFrets": ["3", "2", "0", "0", "0", "3"],
                        "beats": [
                            {"strings": {"1": "3", "2": None, "3": "0", "4": "0", "5": None, "6": "3"}, "lyric": "刮"},
                            {"strings": {"1": None, "2": "0", "3": None, "4": None, "5": None, "6": None}, "lyric": "風"},
                            {"strings": {"1": None, "2": None, "3": "0", "4": None, "5": None, "6": None}, "lyric": "這"},
                            {"strings": {"1": None, "2": "3", "3": None, "4": None, "5": None, "6": None}, "lyric": "天"},
                        ],
                    }
                ],
            ),
            (
                "小幸運（副歌範例）",
                "ㄒ",
                [
                    {
                        "chord": "C",
                        "chordFrets": ["x", "3", "2", "0", "1", "0"],
                        "beats": [
                            {"strings": {"1": None, "2": "1", "3": "0", "4": "2", "5": "3", "6": None}, "lyric": "原"},
                            {"strings": {"1": "0", "2": None, "3": None, "4": None, "5": None, "6": None}, "lyric": "來"},
                            {"strings": {"1": None, "2": "1", "3": None, "4": None, "5": None, "6": None}, "lyric": "你"},
                            {"strings": {"1": None, "2": None, "3": "0", "4": None, "5": None, "6": None}, "lyric": "是"},
                        ],
                    }
                ],
            ),
            (
                "Am 分解練習",
                "英數",
                [
                    {
                        "chord": "Am",
                        "chordFrets": ["x", "0", "2", "2", "1", "0"],
                        "beats": [
                            {"strings": {"1": "5", "2": "5", "3": "5", "4": "7", "5": "0", "6": None}, "lyric": "0"},
                            {"strings": {"1": None, "2": None, "3": None, "4": "7", "5": "0", "6": None}, "lyric": ""},
                            {"strings": {"1": None, "2": None, "3": None, "4": "7", "5": "0", "6": None}, "lyric": "0"},
                            {"strings": {"1": "7", "2": "5", "3": None, "4": None, "5": None, "6": None}, "lyric": ""},
                        ],
                    }
                ],
            ),
        ]
        for title, bopo, m in sample_songs:
            conn.execute(
                "INSERT INTO songs (user_id, title, bopomofo_key, measures_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (demo_uid, title, bopo, json.dumps(m, ensure_ascii=False), ts, ts),
            )
        conn.commit()


class AuthRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=50)
    password: str = Field(..., min_length=4, max_length=128)


class SongCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    bopomofo_key: Optional[str] = None
    measures: list[dict[str, Any]] = Field(default_factory=list)


class SongUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=120)
    bopomofo_key: Optional[str] = None
    measures: Optional[list[dict[str, Any]]] = None


def get_current_user(authorization: Optional[str] = Header(default=None)) -> sqlite3.Row:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="請先登入（缺少 Bearer Token）",
        )
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="無效的 Token")

    with get_db() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()

        if not row:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登入已失效，請重新登入")

        expires_at = datetime.fromisoformat(row["expires_at"])
        if expires_at < datetime.now(timezone.utc):
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登入已過期，請重新登入")

        return row


app = FastAPI(title="吉他譜整合網站後端 API", version="1.0.0")


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    seed_demo_data()
    STATIC_DIR.mkdir(parents=True, exist_ok=True)


@app.get("/", response_class=HTMLResponse)
def index_page():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return HTMLResponse(
        "<h2>吉他譜後端已啟動</h2><p>請前往 <a href='/docs'>/docs</a> 測試 API，或將前端檔案放入 <code>static/index.html</code>。</p>"
    )


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: AuthRequest):
    username = payload.username.strip()
    if not username:
        raise HTTPException(status_code=400, detail="帳號不能為空白")

    pwd_hash = hash_password(payload.password)
    ts = now_iso()

    try:
        with get_db() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                (username, pwd_hash, ts),
            )
            conn.commit()
            user_id = cur.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="此帳號已被註冊")

    return {"id": user_id, "username": username, "message": "註冊成功"}


@app.post("/api/auth/login")
def login(payload: AuthRequest):
    username = payload.username.strip()
    with get_db() as conn:
        user = conn.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if not user or not verify_password(payload.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="帳號或密碼錯誤")

        token = secrets.token_urlsafe(32)
        expires_at = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
            (token, user["id"], expires_at),
        )
        conn.commit()

    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_at": expires_at,
        "user": {"id": user["id"], "username": user["username"]},
    }


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        with get_db() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
    return {"message": "已登出"}


@app.get("/api/songs")
def list_my_songs(
    q: str = Query(default="", description="搜尋歌名關鍵字"),
    sort: str = Query(default="bopomofo", description="bopomofo 或 updated_desc"),
    current_user: sqlite3.Row = Depends(get_current_user),
):
    keyword = q.strip().lower()
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, user_id, title, bopomofo_key, measures_json, created_at, updated_at
            FROM songs
            WHERE user_id = ?
            """,
            (current_user["id"],),
        ).fetchall()

    items = []
    for r in rows:
        if keyword and keyword not in r["title"].lower():
            continue
        measures_list = json.loads(r["measures_json"])
        items.append(
            {
                "id": r["id"],
                "title": r["title"],
                "bopomofo_key": r["bopomofo_key"],
                "measure_count": len(measures_list),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
        )

    if sort == "updated_desc":
        items.sort(key=lambda x: x["updated_at"], reverse=True)
    else:
        items.sort(
            key=lambda x: (
                BOPO_RANK.get(x["bopomofo_key"], len(BOPO_ORDER)),
                x["title"],
            )
        )

    return {"user": current_user["username"], "songs": items}


@app.post("/api/songs", status_code=status.HTTP_201_CREATED)
def create_my_song(
    payload: SongCreateRequest,
    current_user: sqlite3.Row = Depends(get_current_user),
):
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="歌名不能為空白")

    bopo_key = (
        payload.bopomofo_key
        if payload.bopomofo_key in BOPO_RANK
        else guess_bopomofo_key(title)
    )
    ts = now_iso()
    measures_str = json.dumps(payload.measures, ensure_ascii=False)

    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO songs (user_id, title, bopomofo_key, measures_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (current_user["id"], title, bopo_key, measures_str, ts, ts),
        )
        conn.commit()
        song_id = cur.lastrowid

    return {
        "id": song_id,
        "title": title,
        "bopomofo_key": bopo_key,
        "measures": payload.measures,
        "created_at": ts,
        "updated_at": ts,
    }


@app.get("/api/songs/{song_id}")
def get_my_song(
    song_id: int,
    current_user: sqlite3.Row = Depends(get_current_user),
):
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT id, user_id, title, bopomofo_key, measures_json, created_at, updated_at
            FROM songs
            WHERE id = ? AND user_id = ?
            """,
            (song_id, current_user["id"]),
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="找不到此歌譜或無權限存取")

    return {
        "id": row["id"],
        "title": row["title"],
        "bopomofo_key": row["bopomofo_key"],
        "measures": json.loads(row["measures_json"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@app.put("/api/songs/{song_id}")
def update_my_song(
    song_id: int,
    payload: SongUpdateRequest,
    current_user: sqlite3.Row = Depends(get_current_user),
):
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, title, bopomofo_key, measures_json FROM songs WHERE id = ? AND user_id = ?",
            (song_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="找不到此歌譜或無權限修改")

        new_title = payload.title.strip() if payload.title is not None else row["title"]
        if not new_title:
            raise HTTPException(status_code=400, detail="歌名不能為空白")

        if payload.bopomofo_key in BOPO_RANK:
            new_bopo = payload.bopomofo_key
        elif payload.title is not None:
            new_bopo = guess_bopomofo_key(new_title)
        else:
            new_bopo = row["bopomofo_key"]

        new_measures_str = (
            json.dumps(payload.measures, ensure_ascii=False)
            if payload.measures is not None
            else row["measures_json"]
        )
        ts = now_iso()

        conn.execute(
            """
            UPDATE songs
            SET title = ?, bopomofo_key = ?, measures_json = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (new_title, new_bopo, new_measures_str, ts, song_id, current_user["id"]),
        )
        conn.commit()

    return {
        "id": song_id,
        "title": new_title,
        "bopomofo_key": new_bopo,
        "measures": json.loads(new_measures_str),
        "updated_at": ts,
    }


@app.delete("/api/songs/{song_id}")
def delete_my_song(
    song_id: int,
    current_user: sqlite3.Row = Depends(get_current_user),
):
    with get_db() as conn:
        cur = conn.execute(
            "DELETE FROM songs WHERE id = ? AND user_id = ?",
            (song_id, current_user["id"]),
        )
        conn.commit()

    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="找不到此歌譜或無權限刪除")

    return {"message": "已刪除歌譜", "id": song_id}


if os.path.exists(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")