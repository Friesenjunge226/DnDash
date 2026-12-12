from contextlib import contextmanager
from pathlib import Path
import sqlite3

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "campaign_data.db"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def get_conn():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_db_ready() -> None:
    """Create and migrate core SQLite tables safely on startup."""
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'player'
            )
            """
        )
        user_cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "role" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'player'")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS characters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                name TEXT NOT NULL,
                species TEXT NOT NULL DEFAULT 'Human',
                class_name TEXT NOT NULL DEFAULT 'Fighter',
                subclass TEXT NOT NULL DEFAULT '',
                level INTEGER NOT NULL DEFAULT 1,
                hp_current INTEGER NOT NULL DEFAULT 10,
                hp_max INTEGER NOT NULL DEFAULT 10,
                ac INTEGER NOT NULL DEFAULT 10,
                speed INTEGER NOT NULL DEFAULT 30,
                str_score INTEGER NOT NULL DEFAULT 10,
                dex_score INTEGER NOT NULL DEFAULT 10,
                con_score INTEGER NOT NULL DEFAULT 10,
                int_score INTEGER NOT NULL DEFAULT 10,
                wis_score INTEGER NOT NULL DEFAULT 10,
                cha_score INTEGER NOT NULL DEFAULT 10,
                background TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active'
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scenes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                map_file TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 0
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS quests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                dm_notes TEXT NOT NULL DEFAULT '',
                revealed INTEGER NOT NULL DEFAULT 1
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notebooks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tier TEXT NOT NULL DEFAULT 'personal',
                user_id INTEGER,
                title TEXT NOT NULL DEFAULT 'Untitled Tab',
                style TEXT NOT NULL DEFAULT 'Normal Text',
                tags TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL DEFAULT '',
                tab_order INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL DEFAULT ''
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lore_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL DEFAULT 'Untitled Lore',
                category TEXT NOT NULL DEFAULT 'lore',
                lore_type TEXT NOT NULL DEFAULT 'Premise',
                tags TEXT NOT NULL DEFAULT '',
                public_body TEXT NOT NULL DEFAULT '',
                dm_secret TEXT NOT NULL DEFAULT '',
                revealed INTEGER NOT NULL DEFAULT 0
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS npc_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL DEFAULT 'Unnamed NPC',
                role_title TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                disposition TEXT NOT NULL DEFAULT 'Neutral',
                tags TEXT NOT NULL DEFAULT '',
                public_bio TEXT NOT NULL DEFAULT '',
                dm_secret TEXT NOT NULL DEFAULT '',
                revealed INTEGER NOT NULL DEFAULT 0
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventory_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Gear',
                quantity INTEGER NOT NULL DEFAULT 1,
                weight_lb REAL NOT NULL DEFAULT 0.0,
                owner_key TEXT NOT NULL DEFAULT 'stash',
                owner_char_id INTEGER,
                is_stash INTEGER NOT NULL DEFAULT 1,
                triaged INTEGER NOT NULL DEFAULT 1,
                equipped INTEGER NOT NULL DEFAULT 0,
                votes_json TEXT NOT NULL DEFAULT '{}',
                tags TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT ''
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventory_purses (
                holder_key TEXT PRIMARY KEY,
                gp INTEGER NOT NULL DEFAULT 0,
                sp INTEGER NOT NULL DEFAULT 0,
                cp INTEGER NOT NULL DEFAULT 0
            )
            """
        )


init_db = ensure_db_ready