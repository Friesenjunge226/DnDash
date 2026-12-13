import hashlib
import inspect
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
import flet as ft
import sys
import subprocess

from core.database import get_conn, init_db
from core.theme import (
    BG_CANVAS,
    BG_ELEVATED,
    BORDER_SUBTLE,
    TEXT_MUTED,
    apply_theme,
    stat_pill,
    styled_card,
)
from modules.mod1_characters import CharactersModule
from modules.mod2_scene import SceneModule
from modules.mod3_quests import QuestsModule
from modules.mod4_notebooks import NotebooksModule
from modules.mod5_lore import LoreNpcModule
from modules.mod6_inventory import InventoryModule
from modules.mod7_srd import SrdRulebookModule
from modules.mod8_die import DiceTrayModule

BASE_DIR = Path(__file__).resolve().parent
MAPS_DIR = BASE_DIR / "maps"
MAPS_DIR.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class ModuleSpec:
    key: str
    state_key: str
    title: str
    icon: ft.IconData
    module_class: type
    topics: tuple[str, ...]


MODULE_SPECS: tuple[ModuleSpec, ...] = (
    ModuleSpec("characters", "chars_module", "Characters", ft.Icons.PERSON, CharactersModule, ("characters_updated",)),
    ModuleSpec("scene", "scene_module", "Maps & Scene", ft.Icons.MAP, SceneModule, ("scene_updated", "maps_updated")),
    ModuleSpec("quests", "quests_module", "Quests", ft.Icons.ASSIGNMENT, QuestsModule, ("quests_updated",)),
    ModuleSpec("notebooks", "notebooks_module", "Notebooks", ft.Icons.BOOK, NotebooksModule, ("notebooks_updated",)),
    ModuleSpec("lore", "lore_module", "Lore & NPCs", ft.Icons.AUTO_STORIES, LoreNpcModule, ("lore_updated", "npc_updated")),
    ModuleSpec("inventory", "inventory_module", "Inventory", ft.Icons.BACKPACK, InventoryModule, ("inventory_updated", "triage_updated")),
    ModuleSpec("srd", "srd_module", "SRD Rules", ft.Icons.MENU_BOOK, SrdRulebookModule, ("srd_updated",)),
    ModuleSpec("dice", "dice_module", "Dice Tray", ft.Icons.CASINO, DiceTrayModule, ("dice_updated",)),
)


def _hash_pin(pin: str, salt: str | None = None) -> tuple[str, str]:
    if not pin:
        return "", ""
    use_salt = salt or secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), use_salt.encode("utf-8"), 100_000).hex()
    return use_salt, digest


def _verify_pin(pin: str, stored_hash: str | None, salt: str | None) -> bool:
    if not stored_hash:
        return True
    if not pin:
        return False
    if salt:
        _, candidate = _hash_pin(pin, salt)
        return secrets.compare_digest(candidate, stored_hash)
    return secrets.compare_digest(pin, stored_hash)


def _ensure_users_schema() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                role TEXT NOT NULL DEFAULT 'player',
                pin_hash TEXT NOT NULL DEFAULT '',
                pin_salt TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "role" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'player'")
        if "pin_hash" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN pin_hash TEXT NOT NULL DEFAULT ''")
        if "pin_salt" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN pin_salt TEXT NOT NULL DEFAULT ''")


def _authenticate_or_register(username: str, secret: str, role_choice: str) -> tuple[dict | None, str]:
    uname = username.strip()
    if not uname:
        return None, "Please enter a username or character name."

    role_norm = "dm" if role_choice.strip().lower() == "dm" else "player"

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone()
        if row:
            user_dict = dict(row)
            pin_hash = user_dict.get("pin_hash") or ""
            pin_salt = user_dict.get("pin_salt") or ""
            if _verify_pin(secret, pin_hash, pin_salt):
                return user_dict, ""
            return None, "Incorrect Passphrase / PIN for this existing account."

        # Register new account
        salt, digest = _hash_pin(secret) if secret else ("", "")
        conn.execute(
            "INSERT INTO users (username, role, pin_hash, pin_salt) VALUES (?, ?, ?, ?)",
            (uname, role_norm, digest, salt),
        )
        created = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone()
        return (dict(created), "") if created else (None, "Could not create account.")


def _fetch_existing_accounts() -> list[dict]:
    try:
        with get_conn() as conn:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            role_expr = "role" if "role" in cols else "'player' AS role"
            rows = conn.execute(
                f"""
                SELECT id, username, {role_expr}
                FROM users
                ORDER BY CASE WHEN {role_expr} = 'dm' THEN 0 ELSE 1 END, username ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]
    except Exception:
        return []


def _resolve_target_state_keys(topic: str, state: dict) -> list[str]:
    if not topic:
        return []

    matched: list[str] = []
    for spec in MODULE_SPECS:
        if topic in spec.topics:
            matched.append(spec.state_key)

    if not matched:
        prefix = topic.removesuffix("_updated").removesuffix("_changed").removesuffix("_refresh")
        for key in state:
            if key.endswith("_module") and prefix and key.startswith(prefix):
                matched.append(key)

    return matched

def ensure_desktop_entry(app_id: str, app_name: str, icon_rel_path: str):
    if sys.platform != "linux":
        return

    os.environ["FLET_APP_ID"] = app_id

    base_dir = Path(__file__).resolve().parent
    icon_path = (base_dir / icon_rel_path).resolve()
    if not icon_path.exists():
        print(f"[Desktop Entry Warning] Icon not found at: {icon_path}")

    apps_dir = Path.home() / ".local" / "share" / "applications"
    desktop_file = apps_dir / f"{app_id}.desktop"

    # Always write/update so broken entries or moved paths self-heal
    apps_dir.mkdir(parents=True, exist_ok=True)
    exec_cmd = f'"{sys.executable}" "{Path(__file__).resolve()}"'
    desktop_file.write_text(
        f"[Desktop Entry]\n"
        f"Type=Application\n"
        f"Name={app_name}\n"
        f"Exec={exec_cmd}\n"
        f"Icon={icon_path}\n"
        f"StartupWMClass={app_id}\n"
        f"Terminal=false\n",
        encoding="utf-8",
    )

    subprocess.run(
        ["update-desktop-database", str(apps_dir)],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    

def main(page: ft.Page):
    page.title = "DnDash"
    init_db()
    _ensure_users_schema()

    theme_mode_box = {"mode": "slate_moss"}
    apply_theme(page)

    state: dict = {
        "user": None,
        "active_tab_index": 0,
    }
    for spec in MODULE_SPECS:
        state[spec.state_key] = None

    def _schedule_focus(ctrl: ft.Control):
        fn = getattr(ctrl, "focus", None)
        if callable(fn):
            res = fn()
            if inspect.isawaitable(res):
                async def _run():
                    await res

                page.run_task(_run)

    def _refresh_modules_for_topic(topic: str) -> bool:
        keys = _resolve_target_state_keys(topic, state)
        any_refreshed = False
        for key in keys:
            mod = state.get(key)
            if mod is None:
                continue
            refresh_fn = getattr(mod, "refresh", None)
            if callable(refresh_fn):
                refresh_fn()
                any_refreshed = True
        return any_refreshed

    def broadcast(msg: dict):
        if isinstance(msg, dict) and msg.get("topic"):
            _refresh_modules_for_topic(str(msg["topic"]))
        page.pubsub.send_all(msg)
        page.update()

    def on_pubsub_message(msg):
        if not isinstance(msg, dict):
            return
        topic = msg.get("topic")
        if topic == "theme_changed":
            new_mode = msg.get("mode") or theme_mode_box["mode"]
            theme_mode_box["mode"] = new_mode
            apply_theme(page)
            page.update()
            return

        if topic and _refresh_modules_for_topic(str(topic)):
            page.update()

    page.pubsub.subscribe(on_pubsub_message)

    def on_keyboard(e: ft.KeyboardEvent):
        if e.key.lower() == "t" and (e.ctrl or e.meta) and e.shift:
            next_mode = "obsidian" if theme_mode_box["mode"] == "slate_moss" else "slate_moss"
            theme_mode_box["mode"] = next_mode
            apply_theme(page)
            broadcast({"topic": "theme_changed", "mode": next_mode})

    page.on_keyboard_event = on_keyboard

    def show_login():
        state["user"] = None
        for spec in MODULE_SPECS:
            state[spec.state_key] = None

        error_banner = ft.Container(
            visible=False,
            bgcolor="#361b1b",
            border=ft.Border.all(1, "#a84444"),
            border_radius=8,
            padding=10,
            content=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.ERROR_OUTLINE, size=18, color="#f28b82"),
                    ft.Text("", size=12, color="#f28b82", expand=True),
                ],
            ),
        )

        user_tf = ft.TextField(
            label="Username or Character Name",
            value="dm",
            prefix_icon=ft.Icons.PERSON_OUTLINE,
            dense=True,
            autofocus=True,
        )
        pass_tf = ft.TextField(
            label="Passphrase / PIN",
            prefix_icon=ft.Icons.LOCK_OUTLINE,
            password=True,
            can_reveal_password=True,
            dense=True,
        )
        role_dd = ft.Dropdown(
            label="Role (when registering a new account)",
            value="Player",
            dense=True,
            options=[
                ft.dropdown.Option("Player", "Player"),
                ft.dropdown.Option("DM", "DM"),
            ],
        )

        def set_error(msg: str):
            lbl: ft.Text = error_banner.content.controls[1]  # type: ignore[union-attr]
            lbl.value = msg
            error_banner.visible = True
            page.update()

        def do_login(e=None):
            u_val = (user_tf.value or "").strip()
            p_val = (pass_tf.value or "").strip()
            r_val = (role_dd.value or "Player").strip()
            user_obj, err = _authenticate_or_register(u_val, p_val, r_val)
            if not user_obj:
                set_error(err or "Unable to sign in.")
                return
            error_banner.visible = False
            show_dashboard(user_obj)

        user_tf.on_submit = do_login
        pass_tf.on_submit = do_login

        def quick_fill(name: str, default_role: str | None = None):
            user_tf.value = name
            if default_role:
                role_dd.value = "DM" if default_role.lower() == "dm" else "Player"
            pass_tf.value = ""
            error_banner.visible = False
            page.update()
            _schedule_focus(pass_tf)

        quick_seat_bar = ft.Row(
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text("Quick seat:", size=11, color=TEXT_MUTED),
                ft.Button(
                    content="DM Seat",
                    bgcolor="#213825",
                    color="#84c48d",
                    on_click=lambda e: quick_fill("dm", "dm"),
                ),
                ft.OutlinedButton(
                    content="Player 1",
                    on_click=lambda e: quick_fill("player1", "player"),
                ),
                ft.OutlinedButton(
                    content="Player 2",
                    on_click=lambda e: quick_fill("player2", "player"),
                ),
            ],
        )

        accounts = _fetch_existing_accounts()
        account_items: list[ft.Control] = []
        if not accounts:
            account_items.append(
                ft.Text(
                    "No saved accounts yet — enter a name above and click Enter Table.",
                    size=11,
                    color=TEXT_MUTED,
                    italic=True,
                )
            )
        else:
            for acc in accounts:
                acc_role = (acc.get("role") or "player").lower()
                is_dm_acc = acc_role == "dm"
                account_items.append(
                    ft.Container(
                        bgcolor=BG_ELEVATED,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=6,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                        on_click=lambda e, uname=acc["username"], r=acc_role: quick_fill(uname, r),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Row(
                                    spacing=8,
                                    controls=[
                                        ft.Icon(
                                            ft.Icons.SHIELD if is_dm_acc else ft.Icons.PERSON,
                                            size=15,
                                            color="#84c48d" if is_dm_acc else TEXT_MUTED,
                                        ),
                                        ft.Text(acc["username"], size=12, weight=ft.FontWeight.BOLD),
                                    ],
                                ),
                                stat_pill(
                                    "DM" if is_dm_acc else "PLAYER",
                                    bgcolor="#213825" if is_dm_acc else BG_CANVAS,
                                    text_color="#84c48d" if is_dm_acc else TEXT_MUTED,
                                ),
                            ],
                        ),
                    )
                )

        existing_accounts_panel = ft.Container(
            bgcolor=BG_CANVAS,
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=8,
            padding=10,
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Existing Accounts", size=12, weight=ft.FontWeight.BOLD),
                            ft.Text("Click to select", size=11, color=TEXT_MUTED),
                        ],
                    ),
                    ft.Column(
                        spacing=6,
                        scroll=ft.ScrollMode.AUTO,
                        height=140,
                        controls=account_items,
                    ),
                ],
            ),
        )

        page.controls = [
            ft.Container(
                expand=True,
                alignment=ft.Alignment(0, 0),
                padding=24,
                content=styled_card(
                    width=450,
                    padding=24,
                    content=ft.Column(
                        spacing=12,
                        controls=[
                            ft.Row(
                                spacing=10,
                                controls=[
                                    ft.Icon(ft.Icons.CASINO, size=28, color="#84c48d"),
                                    ft.Column(
                                        spacing=2,
                                        controls=[
                                            ft.Text("Campaign Table", size=20, weight=ft.FontWeight.BOLD),
                                            ft.Text("Slate & Moss • Self-Hosted 5e Dashboard", size=12, color=TEXT_MUTED),
                                        ],
                                    ),
                                ],
                            ),
                            error_banner,
                            user_tf,
                            pass_tf,
                            role_dd,
                            ft.Button(
                                content="Enter Table",
                                icon=ft.Icons.LOGIN,
                                width=450,
                                on_click=do_login,
                            ),
                            ft.Divider(height=1, color=BORDER_SUBTLE),
                            quick_seat_bar,
                            existing_accounts_panel,
                        ],
                    ),
                ),
            )
        ]
        page.update()

    def show_dashboard(user: dict):
        state["user"] = user
        instances: dict[str, ft.Control] = {}
        for spec in MODULE_SPECS:
            inst = spec.module_class(page=page, current_user=user, broadcast_fn=broadcast)
            state[spec.state_key] = inst
            instances[spec.key] = inst

        tab_body_container = ft.Container(
            expand=True,
            padding=14,
            content=instances[MODULE_SPECS[state["active_tab_index"]].key],
        )

        nav_buttons: list[ft.Control] = []

        def select_tab(idx: int):
            state["active_tab_index"] = idx
            spec = MODULE_SPECS[idx]
            mod = instances[spec.key]
            refresh_fn = getattr(mod, "refresh", None)
            if callable(refresh_fn):
                refresh_fn()
            tab_body_container.content = mod
            for i, btn in enumerate(nav_buttons):
                if isinstance(btn, ft.Button):
                    active = i == idx
                    btn.bgcolor = "#3d7a47" if active else BG_ELEVATED
                    btn.color = "#ffffff" if active else TEXT_MUTED
            page.update()

        for idx, spec in enumerate(MODULE_SPECS):
            active = idx == state["active_tab_index"]
            nav_buttons.append(
                ft.Button(
                    content=spec.title,
                    icon=spec.icon,
                    bgcolor="#3d7a47" if active else BG_ELEVATED,
                    color="#ffffff" if active else TEXT_MUTED,
                    on_click=lambda e, tab_idx=idx: select_tab(tab_idx),
                )
            )

        top_bar = ft.Container(
            bgcolor=BG_ELEVATED,
            border=ft.Border.only(bottom=ft.BorderSide(1, BORDER_SUBTLE)),
            padding=ft.Padding.symmetric(horizontal=14, vertical=8),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                wrap=True,
                spacing=10,
                controls=[
                    ft.Row(spacing=6, wrap=True, controls=nav_buttons),
                    ft.Row(
                        spacing=8,
                        controls=[
                            stat_pill(
                                f"{user.get('username')} ({user.get('role', 'player').upper()})",
                                bgcolor="#213825",
                                text_color="#84c48d",
                            ),
                            ft.OutlinedButton(
                                content="Switch Seat",
                                icon=ft.Icons.LOGOUT,
                                on_click=lambda _: show_login(),
                            ),
                        ],
                    ),
                ],
            ),
        )

        main_column: ft.Column = ft.Column(
            expand=True,
            spacing=0,
            controls=[
                top_bar,
                tab_body_container,
            ],
        )
        page.controls = [main_column]
        page.update()

    show_login()


if __name__ == "__main__":
    ensure_desktop_entry(
        app_id="com.friesenjunge226.dndash",
        app_name="DnDash",
        icon_rel_path="assets/icon.svg",
    )
    ft.run(main, assets_dir=str(MAPS_DIR), port=int(os.environ.get("FLET_PORT", "8550")))