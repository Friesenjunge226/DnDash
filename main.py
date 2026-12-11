from dataclasses import dataclass, field
import hashlib
import importlib
import inspect
import pkgutil
import socket
import flet as ft

from core.database import ensure_db_ready, get_conn
from core.theme import (
    ACCENT_MOSS,
    BG_CANVAS,
    BG_ELEVATED,
    BORDER_SUBTLE,
    TEXT_MUTED,
    apply_theme,
    stat_pill,
    styled_card,
)
from modules.mod1_characters import CharactersModule
from modules.mod5_lore import LoreNpcModule
from modules.mod6_inventory import InventoryModule


@dataclass
class ModuleSpec:
    key: str
    title: str
    icon: str
    module_class: type
    order: int = 100
    dm_only: bool = False
    pubsub_topics: tuple[str, ...] = ()


def _hash_password(password: str, salt: str = "dnd_salt_v1") -> str:
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


def _ensure_users_table() -> None:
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
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "role" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'player'")


def _optional_import(module_path: str, attr_name: str):
    try:
        mod = importlib.import_module(module_path)
        return getattr(mod, attr_name, None)
    except Exception:
        return None


def discover_modules() -> list[ModuleSpec]:
    """
    Combines explicit core/known module specs with any extra modules found under
    `modules/` that declare `MODULE_SPEC`, `register_module()`, or a `*Module` class.
    """
    specs_by_key: dict[str, ModuleSpec] = {}

    # 1. Explicit baseline specs (order 1..6)
    baseline: list[ModuleSpec] = [
        ModuleSpec(
            key="characters",
            title="Characters",
            icon=ft.Icons.GROUPS,
            module_class=CharactersModule,
            order=10,
            pubsub_topics=("characters_updated",),
        ),
    ]

    # Optional Modules 2, 3, 4 if already present in `modules/`
    env_cls = _optional_import("modules.mod2_environment", "EnvironmentModule")
    if env_cls:
        baseline.append(
            ModuleSpec(
                key="environment",
                title="Environment & Maps",
                icon=ft.Icons.MAP,
                module_class=env_cls,
                order=20,
                pubsub_topics=("environment_updated", "maps_updated", "scenes_updated"),
            )
        )

    quests_cls = _optional_import("modules.mod3_quests", "QuestsModule")
    if quests_cls:
        baseline.append(
            ModuleSpec(
                key="quests",
                title="Quests",
                icon=ft.Icons.ASSIGNMENT,
                module_class=quests_cls,
                order=30,
                pubsub_topics=("quests_updated",),
            )
        )

    notebooks_cls = _optional_import("modules.mod4_notebooks", "NotebooksModule")
    if notebooks_cls:
        baseline.append(
            ModuleSpec(
                key="notebooks",
                title="Notebooks",
                icon=ft.Icons.EDIT_NOTE,
                module_class=notebooks_cls,
                order=40,
                pubsub_topics=("notebooks_updated",),
            )
        )

    baseline.extend(
        [
            ModuleSpec(
                key="lore",
                title="Lore & NPCs",
                icon=ft.Icons.AUTO_STORIES,
                module_class=LoreNpcModule,
                order=50,
                pubsub_topics=("lore_updated", "npcs_updated"),
            ),
            ModuleSpec(
                key="inventory",
                title="Inventory & Loot",
                icon=ft.Icons.BACKPACK,
                module_class=InventoryModule,
                order=60,
                pubsub_topics=("inventory_updated", "loot_updated"),
            ),
        ]
    )

    for spec in baseline:
        specs_by_key[spec.key] = spec

    # 2. Auto-discover any additional modules in `modules/` (e.g., mod7_srd.py, mod8_dice.py, mod9_addons.py)
    import modules as modules_pkg

    for _, name, is_pkg in pkgutil.iter_modules(modules_pkg.__path__):
        if is_pkg or name.startswith("_"):
            continue
        full_name = f"modules.{name}"
        try:
            py_mod = importlib.import_module(full_name)
        except Exception:
            continue

        discovered: ModuleSpec | None = None
        if hasattr(py_mod, "register_module") and callable(py_mod.register_module):
            res = py_mod.register_module()
            if isinstance(res, ModuleSpec):
                discovered = res
            elif isinstance(res, dict) and res.get("module_class"):
                discovered = ModuleSpec(
                    key=res.get("key", name),
                    title=res.get("title", name.replace("_", " ").title()),
                    icon=res.get("icon", ft.Icons.EXTENSION),
                    module_class=res["module_class"],
                    order=int(res.get("order", 90)),
                    dm_only=bool(res.get("dm_only", False)),
                    pubsub_topics=tuple(res.get("pubsub_topics", ())),
                )
        elif hasattr(py_mod, "MODULE_SPEC") and isinstance(py_mod.MODULE_SPEC, ModuleSpec):
            discovered = py_mod.MODULE_SPEC
        else:
            for attr_name, obj in inspect.getmembers(py_mod, inspect.isclass):
                if attr_name.endswith("Module") and obj.__module__ == full_name:
                    meta = getattr(py_mod, "MODULE_META", {}) or {}
                    mod_key = meta.get("key") or name.removeprefix("mod").split("_", 1)[-1]
                    discovered = ModuleSpec(
                        key=mod_key,
                        title=meta.get("title") or attr_name.removesuffix("Module"),
                        icon=meta.get("icon") or ft.Icons.EXTENSION,
                        module_class=obj,
                        order=int(meta.get("order", 90)),
                        dm_only=bool(meta.get("dm_only", False)),
                        pubsub_topics=tuple(meta.get("pubsub_topics", (f"{mod_key}_updated",))),
                    )
                    break

        if discovered and discovered.key not in specs_by_key:
            specs_by_key[discovered.key] = discovered

    return sorted(specs_by_key.values(), key=lambda s: (s.order, s.title))


def _is_port_in_use(host: str, port: int) -> bool:
    check_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex((check_host, port)) == 0


def main(page: ft.Page):
    page.title = "D&D 5e Campaign Dashboard — Slate & Moss"
    apply_theme(page)
    ensure_db_ready()
    _ensure_users_table()

    specs = discover_modules()

    state: dict = {
        "user": None,
        "specs": specs,
        "instances": {s.key: None for s in specs},
    }

    def broadcast(payload: dict):
        page.pubsub.send_all(payload)

    def on_pubsub_message(message):
        if not isinstance(message, dict):
            return
        topic = message.get("topic")
        if not topic:
            return

        updated = False
        for spec in state["specs"]:
            inst = state["instances"].get(spec.key)
            if inst is None:
                continue
            matched = topic in spec.pubsub_topics or topic == f"{spec.key}_updated"
            if matched and hasattr(inst, "refresh") and callable(inst.refresh):
                inst.refresh()
                updated = True

        if updated:
            page.update()

    page.pubsub.subscribe(on_pubsub_message)

    def on_keyboard(e: ft.KeyboardEvent):
        if e.ctrl and e.shift and (e.key or "").upper() == "T":
            apply_theme(page)
            for inst in state["instances"].values():
                if inst is not None and hasattr(inst, "refresh") and callable(inst.refresh):
                    inst.refresh()
            page.update()

    page.on_keyboard_event = on_keyboard

    def show_dashboard(user: dict):
        state["user"] = user
        is_dm = user.get("role") == "dm"
        active_specs = [s for s in state["specs"] if not (s.dm_only and not is_dm)]
        state["instances"] = {s.key: None for s in state["specs"]}

        tabs: list[ft.Tab] = []
        tab_views: list[ft.Control] = []

        for spec in active_specs:
            try:
                inst = spec.module_class(page=page, current_user=user, broadcast_fn=broadcast)
            except TypeError:
                inst = spec.module_class(page, user, broadcast)
            state["instances"][spec.key] = inst

            tabs.append(ft.Tab(label=spec.title, icon=spec.icon))
            tab_views.append(
                ft.Container(
                    content=inst,
                    expand=True,
                    padding=ft.Padding.only(top=10),
                )
            )

        def logout(e):
            state["user"] = None
            state["instances"] = {s.key: None for s in state["specs"]}
            show_login()

        top_header = ft.Container(
            bgcolor=BG_ELEVATED,
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=10,
            padding=ft.Padding.symmetric(horizontal=16, vertical=10),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                wrap=True,
                controls=[
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.Icon(ft.Icons.FOREST, color=ACCENT_MOSS, size=24),
                            ft.Text("Campaign Command", size=18, weight=ft.FontWeight.BOLD),
                            stat_pill(f"{user['username']} ({user['role'].upper()})", bgcolor="#213825", text_color="#84c48d"),
                        ],
                    ),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Text("Ctrl+Shift+T: Theme Reload", size=11, color=TEXT_MUTED),
                            ft.OutlinedButton(
                                content="Logout",
                                icon=ft.Icons.LOGOUT,
                                on_click=logout,
                            ),
                        ],
                    ),
                ],
            ),
        )

        tab_bar = ft.TabBar(tabs=tabs, scrollable=True)
        tab_view = ft.TabBarView(expand=True, controls=tab_views)

        tabs_container = ft.Tabs(
            expand=True,
            length=len(tabs),
            selected_index=0,
            content=ft.Column(
                expand=True,
                spacing=0,
                controls=[tab_bar, tab_view],
            ),
        )

        page.controls.clear()
        page.add(
            ft.Container(
                expand=True,
                bgcolor=BG_CANVAS,
                padding=14,
                content=ft.Column(
                    expand=True,
                    spacing=10,
                    controls=[top_header, tabs_container],
                ),
            )
        )
        page.update()

    def show_login():
        user_tf = ft.TextField(label="Username", autofocus=True, dense=True)
        pass_tf = ft.TextField(
            label="Password",
            password=True,
            can_reveal_password=True,
            dense=True,
        )
        role_dd = ft.Dropdown(
            label="Role (when registering a new account)",
            value="player",
            dense=True,
            options=[
                ft.dropdown.Option("player", "Player"),
                ft.dropdown.Option("dm", "Dungeon Master (DM)"),
            ],
        )
        err_lbl = ft.Text("", size=12, color="#f28b82")

        def do_login(e):
            uname = (user_tf.value or "").strip()
            pwd = pass_tf.value or ""
            if not uname or not pwd:
                err_lbl.value = "Enter both username and password."
                page.update()
                return

            pw_hash = _hash_password(pwd)
            with get_conn() as conn:
                row = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
                if row is None:
                    # First-ever user becomes DM automatically; subsequent new users get chosen role
                    existing_count = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
                    chosen_role = "dm" if existing_count == 0 else (role_dd.value or "player")
                    conn.execute(
                        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                        (uname, pw_hash, chosen_role),
                    )
                    row = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
                else:
                    if row["password_hash"] != pw_hash:
                        err_lbl.value = "Invalid password."
                        page.update()
                        return

            show_dashboard(dict(row))

        pass_tf.on_submit = do_login

        card = styled_card(
            width=400,
            padding=24,
            content=ft.Column(
                spacing=12,
                controls=[
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.FOREST, color=ACCENT_MOSS, size=28),
                            ft.Text("Slate & Moss D&D", size=22, weight=ft.FontWeight.BOLD),
                        ],
                    ),
                    ft.Text(
                        "Sign in or create a local campaign account (first account defaults to DM).",
                        size=12,
                        color=TEXT_MUTED,
                    ),
                    user_tf,
                    pass_tf,
                    role_dd,
                    err_lbl,
                    ft.Button(
                        content="Enter Campaign",
                        icon=ft.Icons.LOGIN,
                        on_click=do_login,
                    ),
                ],
            ),
        )

        page.controls.clear()
        page.add(
            ft.Container(
                expand=True,
                bgcolor=BG_CANVAS,
                alignment=ft.Alignment(0, 0),
                content=card,
            )
        )
        page.update()

    show_login()


if __name__ == "__main__":
    host = "0.0.0.0"
    port = 8550
    if _is_port_in_use(host, port):
        print(f"[warn] Port {port} is already in use. Stop the existing process or run on another port.")
    ft.run(
        main,
        host=host,
        port=port,
        assets_dir="maps",
    )