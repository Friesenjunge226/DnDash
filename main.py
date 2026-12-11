import importlib
import flet as ft
import core.theme as theme_mod
from core.database import get_conn, init_db
from modules.mod1_characters import CharactersModule
from modules.mod2_scene import SceneModule


def get_setting(key: str, default: str = "") -> str:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))


def get_active_scene_summary() -> str:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT title, location, time_of_day, weather FROM scenes WHERE is_active = 1 LIMIT 1"
        ).fetchone()
    if not row:
        return "Scene: Unset"
    return f"{row['title']} ({row['location']}) • {row['time_of_day']}, {row['weather']}"


def main(page: ft.Page):
    init_db()
    page.title = "Campaign Command — D&D 5e Dashboard"
    page.bgcolor = theme_mod.BG_CANVAS
    page.theme_mode = ft.ThemeMode.DARK
    page.theme = theme_mod.build_theme("#3d7a47")
    page.padding = 14

    state = {
        "user": None,
        "char_module": None,
        "scene_module": None,
        "scene_pill_text": None,
        "last_username": None,
    }

    def reload_theme_live(e=None):
        importlib.reload(theme_mod)
        accent = (state["user"] or {}).get("accent_color") or "#3d7a47"
        page.bgcolor = theme_mod.BG_CANVAS
        page.theme = theme_mod.build_theme(accent)
        if state["char_module"]:
            state["char_module"].refresh()
        if state["scene_module"]:
            state["scene_module"].refresh()
        page.update()

    def on_keyboard(e: ft.KeyboardEvent):
        if e.key.lower() == "t" and e.ctrl and e.shift:
            reload_theme_live()

    page.on_keyboard_event = on_keyboard

    def broadcast(msg: dict):
        page.pubsub.send_all(msg)

    def on_pubsub_message(msg: dict):
        topic = msg.get("topic")
        updated = False
        if topic in ("characters_updated", "ruleset_changed") and state["char_module"]:
            state["char_module"].refresh()
            updated = True
        if topic == "scene_updated":
            if state["scene_module"]:
                state["scene_module"].refresh()
            if state["scene_pill_text"]:
                state["scene_pill_text"].value = get_active_scene_summary()
            updated = True
        if updated:
            page.update()

    page.pubsub.subscribe(on_pubsub_message)

    # --- Dashboard View (Post-Login) ---
    def show_dashboard(user: dict):
        importlib.reload(theme_mod)
        state["user"] = user
        state["last_username"] = user["username"]
        accent = user.get("accent_color") or "#3d7a47"
        page.bgcolor = theme_mod.BG_CANVAS
        page.theme = theme_mod.build_theme(accent)
        page.controls.clear()

        current_ruleset = get_setting("ruleset", "2024")
        scene_pill_text = ft.Text(
            get_active_scene_summary(),
            size=12,
            weight=ft.FontWeight.BOLD,
            color="#84c48d",
        )
        state["scene_pill_text"] = scene_pill_text

        def on_ruleset_change(new_rs: str):
            set_setting("ruleset", new_rs)
            broadcast({"topic": "ruleset_changed", "ruleset": new_rs})

        def on_accent_change(e):
            hex_code = e.control.value
            with get_conn() as conn:
                conn.execute("UPDATE users SET accent_color = ? WHERE id = ?", (hex_code, user["id"]))
            user["accent_color"] = hex_code
            page.theme = theme_mod.build_theme(hex_code)
            page.update()

        ruleset_switch = ft.SegmentedButton(
            selected=[current_ruleset],
            allow_multiple_selection=False,
            segments=[
                ft.Segment(value="2024", label=ft.Text("5e 2024")),
                ft.Segment(value="2014", label=ft.Text("5e 2014")),
            ],
            on_change=lambda e: on_ruleset_change(list(e.control.selected)[0]),
        )

        accent_dd = ft.Dropdown(
            value=accent,
            width=155,
            dense=True,
            label="Accent",
            options=[ft.dropdown.Option(hex_val, name) for name, hex_val in theme_mod.ACCENT_PRESETS.items()],
            on_select=on_accent_change,
        )

        scene_badge = ft.Container(
            content=ft.Row(
                spacing=6,
                controls=[
                    ft.Icon(ft.Icons.LANDSCAPE, size=15, color="#68b573"),
                    scene_pill_text,
                ],
            ),
            bgcolor=theme_mod.BG_ELEVATED,
            border=ft.Border.all(1, theme_mod.BORDER_SUBTLE),
            padding=ft.Padding.symmetric(horizontal=10, vertical=5),
            border_radius=6,
        )

        header_bar = theme_mod.styled_card(
            padding=10,
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                wrap=True,
                run_spacing=8,
                controls=[
                    ft.Row(
                        spacing=10,
                        wrap=True,
                        controls=[
                            ft.Icon(ft.Icons.SHIELD_MOON, size=22, color="#68b573"),
                            ft.Text("Campaign Command", size=17, weight=ft.FontWeight.BOLD),
                            theme_mod.stat_pill(f"{user['username']} • {user['role'].upper()}"),
                            scene_badge,
                        ],
                    ),
                    ft.Row(
                        spacing=8,
                        wrap=True,
                        controls=[
                            ruleset_switch,
                            accent_dd,
                            ft.OutlinedButton(
                                content="Reload Theme",
                                icon=ft.Icons.COLOR_LENS,
                                tooltip="Hot-reload core/theme.py (Ctrl+Shift+T)",
                                on_click=reload_theme_live,
                            ),
                            ft.OutlinedButton(
                                content="Switch User",
                                icon=ft.Icons.LOGOUT,
                                on_click=lambda e: show_login(),
                            ),
                        ],
                    ),
                ],
            ),
        )

        char_mod = CharactersModule(
            page=page,
            current_user=user,
            get_ruleset_fn=lambda: get_setting("ruleset", "2024"),
            broadcast_fn=broadcast,
        )
        scene_mod = SceneModule(
            page=page,
            current_user=user,
            broadcast_fn=broadcast,
        )
        state["char_module"] = char_mod
        state["scene_module"] = scene_mod

        def coming_soon(title: str, desc: str) -> ft.Container:
            return theme_mod.styled_card(
                expand=True,
                padding=24,
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Text(title, size=18, weight=ft.FontWeight.BOLD),
                        ft.Text(desc, color=theme_mod.TEXT_MUTED),
                    ],
                ),
            )

        tabs = ft.Tabs(
            selected_index=0,
            length=6,
            expand=True,
            content=ft.Column(
                expand=True,
                controls=[
                    ft.TabBar(
                        tabs=[
                            ft.Tab(label="Party & Characters", icon=ft.Icons.PEOPLE),
                            ft.Tab(label="Scene & Quests", icon=ft.Icons.MAP),
                            ft.Tab(label="Notebooks", icon=ft.Icons.EDIT_NOTE),
                            ft.Tab(label="Lore & NPCs", icon=ft.Icons.MENU_BOOK),
                            ft.Tab(label="Inventory & Loot", icon=ft.Icons.INVENTORY_2),
                            ft.Tab(label="SRD & Dice", icon=ft.Icons.CASINO),
                        ]
                    ),
                    ft.TabBarView(
                        expand=True,
                        controls=[
                            ft.Container(content=char_mod, expand=True, padding=ft.Padding.only(top=10)),
                            ft.Container(content=scene_mod, expand=True, padding=ft.Padding.only(top=10)),
                            coming_soon("Module 4: Three-Tier Writable Notebooks", "Personal, Party-Only (No DM), and Shared."),
                            coming_soon("Module 5: Lore Wiki & NPC Overview", "DM reveal toggles and secret notes."),
                            coming_soon("Module 6: Inventory & Mandatory Loot Triage", "Loot distribution lock."),
                            coming_soon("Module 7 & 8: SRD Rulebook & Live Dice Tray", "2024/2014 lookup and client-synced rolls."),
                        ],
                    ),
                ],
            ),
        )

        page.add(ft.Column(expand=True, spacing=10, controls=[header_bar, tabs]))
        page.update()

    # --- Login & Player Registration View ---
    def show_login():
        state["user"] = None
        state["char_module"] = None
        state["scene_module"] = None
        state["scene_pill_text"] = None
        page.controls.clear()

        with get_conn() as conn:
            users = [dict(r) for r in conn.execute("SELECT * FROM users ORDER BY role DESC, username ASC").fetchall()]

        default_user_id = str(users[0]["id"]) if users else None
        if state["last_username"]:
            match = next((u for u in users if u["username"] == state["last_username"]), None)
            if match:
                default_user_id = str(match["id"])

        user_dd = ft.Dropdown(
            label="Select Account",
            width=280,
            options=[ft.dropdown.Option(str(u["id"]), f"{u['username']} ({u['role'].upper()})") for u in users],
            value=default_user_id,
        )
        pin_input = ft.TextField(
            label="PIN (Default DM: 1234)",
            password=True,
            can_reveal_password=True,
            width=280,
        )
        login_err = ft.Text("", color="#d9534f", size=12)

        def do_login(e=None):
            if not user_dd.value:
                return
            with get_conn() as conn:
                u = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_dd.value),)).fetchone()
            if u and u["pin"] == (pin_input.value or "").strip():
                show_dashboard(dict(u))
            else:
                login_err.value = "Incorrect PIN."
                page.update()

        pin_input.on_submit = do_login

        new_user_input = ft.TextField(label="New Player Name", width=280)
        new_pin_input = ft.TextField(label="Create PIN", password=True, width=280)
        reg_err = ft.Text("", color="#d9534f", size=12)

        def do_register(e=None):
            uname = (new_user_input.value or "").strip()
            upin = (new_pin_input.value or "").strip()
            if not uname or not upin:
                reg_err.value = "Username and PIN are required."
                page.update()
                return
            try:
                with get_conn() as conn:
                    cur = conn.execute(
                        "INSERT INTO users (username, role, pin) VALUES (?, 'player', ?)",
                        (uname, upin),
                    )
                    new_u = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
                show_dashboard(dict(new_u))
            except Exception:
                reg_err.value = "That username already exists."
                page.update()

        new_pin_input.on_submit = do_register

        login_card = theme_mod.styled_card(
            padding=24,
            content=ft.Row(
                spacing=32,
                wrap=True,
                vertical_alignment=ft.CrossAxisAlignment.START,
                controls=[
                    ft.Column(
                        spacing=12,
                        controls=[
                            ft.Text("Sign In to Campaign", size=18, weight=ft.FontWeight.BOLD),
                            user_dd,
                            pin_input,
                            login_err,
                            ft.Button(content="Enter Dashboard", icon=ft.Icons.LOGIN, on_click=do_login),
                        ],
                    ),
                    ft.VerticalDivider(width=1, color=theme_mod.BORDER_SUBTLE),
                    ft.Column(
                        spacing=12,
                        controls=[
                            ft.Text("New Player Join", size=18, weight=ft.FontWeight.BOLD),
                            new_user_input,
                            new_pin_input,
                            reg_err,
                            ft.OutlinedButton(
                                content="Create Player Account",
                                icon=ft.Icons.PERSON_ADD,
                                on_click=do_register,
                            ),
                        ],
                    ),
                ],
            ),
        )

        page.add(
            ft.Container(
                expand=True,
                alignment=ft.Alignment.CENTER,
                content=login_card,
            )
        )
        page.update()

    show_login()


if __name__ == "__main__":
    ft.run(main, view=ft.AppView.WEB_BROWSER, host="0.0.0.0", port=8550)