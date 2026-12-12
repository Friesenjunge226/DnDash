import flet as ft
from core.database import get_conn
from core.theme import (
    BG_CANVAS,
    BG_ELEVATED,
    BORDER_SUBTLE,
    TEXT_MUTED,
    stat_pill,
    styled_card,
)

# Standard D&D 5e 27-Point Buy cost table (scores 8 through 15)
POINT_BUY_COSTS: dict[int, int] = {
    8: 0,
    9: 1,
    10: 2,
    11: 3,
    12: 4,
    13: 5,
    14: 7,
    15: 9,
}

MAX_POINT_BUY_BUDGET = 27

DND_CLASSES: list[str] = [
    "Artificer",
    "Barbarian",
    "Bard",
    "Cleric",
    "Druid",
    "Fighter",
    "Monk",
    "Paladin",
    "Ranger",
    "Rogue",
    "Sorcerer",
    "Warlock",
    "Wizard",
]

DND_SPECIES: list[str] = [
    "Human",
    "Elf",
    "Dwarf",
    "Halfling",
    "Gnome",
    "Dragonborn",
    "Tiefling",
    "Orc",
    "Goliath",
    "Aasimar",
]


def _ability_mod(score: int) -> int:
    return (int(score) - 10) // 2


def _fmt_mod(score: int) -> str:
    m = _ability_mod(score)
    return f"+{m}" if m >= 0 else str(m)


def _calc_point_buy_spent(scores: dict[str, int]) -> int:
    return sum(POINT_BUY_COSTS.get(max(8, min(15, int(v))), 0) for v in scores.values())


def _ensure_characters_schema() -> None:
    with get_conn() as conn:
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
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(characters)").fetchall()}
        migrations = {
            "user_id": "ALTER TABLE characters ADD COLUMN user_id INTEGER",
            "species": "ALTER TABLE characters ADD COLUMN species TEXT NOT NULL DEFAULT 'Human'",
            "class_name": "ALTER TABLE characters ADD COLUMN class_name TEXT NOT NULL DEFAULT 'Fighter'",
            "subclass": "ALTER TABLE characters ADD COLUMN subclass TEXT NOT NULL DEFAULT ''",
            "level": "ALTER TABLE characters ADD COLUMN level INTEGER NOT NULL DEFAULT 1",
            "hp_current": "ALTER TABLE characters ADD COLUMN hp_current INTEGER NOT NULL DEFAULT 10",
            "hp_max": "ALTER TABLE characters ADD COLUMN hp_max INTEGER NOT NULL DEFAULT 10",
            "ac": "ALTER TABLE characters ADD COLUMN ac INTEGER NOT NULL DEFAULT 10",
            "speed": "ALTER TABLE characters ADD COLUMN speed INTEGER NOT NULL DEFAULT 30",
            "str_score": "ALTER TABLE characters ADD COLUMN str_score INTEGER NOT NULL DEFAULT 10",
            "dex_score": "ALTER TABLE characters ADD COLUMN dex_score INTEGER NOT NULL DEFAULT 10",
            "con_score": "ALTER TABLE characters ADD COLUMN con_score INTEGER NOT NULL DEFAULT 10",
            "int_score": "ALTER TABLE characters ADD COLUMN int_score INTEGER NOT NULL DEFAULT 10",
            "wis_score": "ALTER TABLE characters ADD COLUMN wis_score INTEGER NOT NULL DEFAULT 10",
            "cha_score": "ALTER TABLE characters ADD COLUMN cha_score INTEGER NOT NULL DEFAULT 10",
            "background": "ALTER TABLE characters ADD COLUMN background TEXT NOT NULL DEFAULT ''",
            "notes": "ALTER TABLE characters ADD COLUMN notes TEXT NOT NULL DEFAULT ''",
            "status": "ALTER TABLE characters ADD COLUMN status TEXT NOT NULL DEFAULT 'active'",
        }
        for col_name, sql in migrations.items():
            if col_name not in cols:
                conn.execute(sql)

        if "class" in cols:
            conn.execute(
                """
                UPDATE characters
                SET class_name = COALESCE(NULLIF(class_name, ''), "class", 'Fighter')
                WHERE class_name IS NULL OR class_name = ''
                """
            )


class CharactersModule(ft.Column):
    def __init__(self, page: ft.Page, current_user: dict, broadcast_fn):
        super().__init__(expand=True, spacing=12)
        self.app_page = page
        self.user = current_user
        self.broadcast = broadcast_fn
        _ensure_characters_schema()

        self.mode = "roster"
        self.selected_char_id: int | None = None
        self.editing_char_id: int | None = None

        self.forge_scores: dict[str, int] = {
            "str": 8,
            "dex": 8,
            "con": 8,
            "int": 8,
            "wis": 8,
            "cha": 8,
        }

        self.mode_switch = ft.SegmentedButton(
            selected=[self.mode],
            allow_multiple_selection=False,
            segments=[
                ft.Segment(value="roster", label=ft.Text("Party Roster"), icon=ft.Icon(ft.Icons.GROUPS)),
                ft.Segment(value="forge", label=ft.Text("Point-Buy Forge (27 pts)"), icon=ft.Icon(ft.Icons.AUTO_FIX_HIGH)),
            ],
            on_change=lambda e: self._switch_mode(list(e.control.selected)[0]),
        )

        self.body_container: ft.Container = ft.Container(expand=True)
        self.controls = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                wrap=True,
                controls=[
                    self.mode_switch,
                    stat_pill(
                        f"Signed in as {self.user.get('username', 'Adventurer')} ({self.user.get('role', 'player').upper()})",
                        bgcolor="#213825",
                        text_color="#84c48d",
                    ),
                ],
            ),
            self.body_container,
        ]
        self.refresh()

    def _switch_mode(self, new_mode: str):
        self.mode = new_mode
        self.editing_char_id = None
        self.refresh()
        self.app_page.update()

    def _fetch_users(self) -> list[dict]:
        with get_conn() as conn:
            rows = conn.execute("SELECT id, username, role FROM users ORDER BY username ASC").fetchall()
            return [dict(r) for r in rows]

    def _fetch_characters(self) -> list[dict]:
        with get_conn() as conn:
            rows = conn.execute(
                """
                SELECT c.*, u.username AS owner_username
                FROM characters c
                LEFT JOIN users u ON c.user_id = u.id
                WHERE COALESCE(c.status, 'active') != 'deleted'
                ORDER BY c.id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def _can_edit_char(self, char: dict) -> bool:
        if self.user.get("role") == "dm":
            return True
        return char.get("user_id") == self.user.get("id")

    def _adjust_hp(self, char_id: int, delta: int):
        with get_conn() as conn:
            row = conn.execute("SELECT hp_current, hp_max FROM characters WHERE id = ?", (char_id,)).fetchone()
            if not row:
                return
            hp_max = max(1, int(row["hp_max"] or 1))
            new_hp = max(0, min(hp_max, int(row["hp_current"] or 0) + delta))
            conn.execute("UPDATE characters SET hp_current = ? WHERE id = ?", (new_hp, char_id))
        self.broadcast({"topic": "characters_updated"})

    def _delete_char(self, char_id: int):
        with get_conn() as conn:
            conn.execute("UPDATE characters SET status = 'deleted' WHERE id = ?", (char_id,))
        if self.selected_char_id == char_id:
            self.selected_char_id = None
        if self.editing_char_id == char_id:
            self.editing_char_id = None
        self.broadcast({"topic": "characters_updated"})

    def _assign_owner(self, char_id: int, user_id_str: str):
        if self.user.get("role") != "dm":
            return
        uid = None if user_id_str == "unassigned" else int(user_id_str)
        with get_conn() as conn:
            conn.execute("UPDATE characters SET user_id = ? WHERE id = ?", (uid, char_id))
        self.broadcast({"topic": "characters_updated"})

    def refresh(self):
        self.mode_switch.selected = [self.mode]
        if self.mode == "forge":
            self.body_container.content = self._build_forge_view()
        else:
            self.body_container.content = self._build_roster_view()

    def _build_roster_view(self) -> ft.Control:
        chars = self._fetch_characters()
        users = self._fetch_users()
        is_dm = self.user.get("role") == "dm"

        if self.selected_char_id is None or not any(c["id"] == self.selected_char_id for c in chars):
            mine = [c for c in chars if c.get("user_id") == self.user.get("id")]
            self.selected_char_id = mine[0]["id"] if mine else (chars[0]["id"] if chars else None)

        roster_cards: list[ft.Control] = []
        if not chars:
            roster_cards.append(
                ft.Container(
                    padding=20,
                    content=ft.Column(
                        spacing=8,
                        controls=[
                            ft.Text("No characters forged yet.", size=14, weight=ft.FontWeight.BOLD),
                            ft.Text("Switch to Point-Buy Forge to create your first hero.", size=12, color=TEXT_MUTED),
                            ft.Button(
                                content="Open Point-Buy Forge",
                                icon=ft.Icons.ADD,
                                on_click=lambda e: self._switch_mode("forge"),
                            ),
                        ],
                    ),
                )
            )
        else:
            for c in chars:
                is_sel = c["id"] == self.selected_char_id
                is_mine = c.get("user_id") == self.user.get("id")
                hp_cur = int(c.get("hp_current") or 0)
                hp_max = max(1, int(c.get("hp_max") or 1))
                hp_ratio = max(0.0, min(1.0, hp_cur / hp_max))
                hp_color = "#68b573" if hp_ratio > 0.5 else ("#ffcc80" if hp_ratio > 0.25 else "#f28b82")

                pills: list[ft.Control] = [
                    stat_pill(f"Lvl {c.get('level', 1)} {c.get('class_name', 'Fighter')}", bgcolor="#213825", text_color="#84c48d"),
                    stat_pill(f"AC {c.get('ac', 10)}"),
                    stat_pill(f"HP {hp_cur}/{hp_max}"),
                ]
                if is_mine:
                    pills.append(stat_pill("YOUR HERO", bgcolor="#1a2b3c", text_color="#64b5f6"))
                elif c.get("owner_username"):
                    pills.append(stat_pill(f"Player: {c['owner_username']}"))

                roster_cards.append(
                    ft.Container(
                        bgcolor="#213825" if is_sel else BG_ELEVATED,
                        border=ft.Border.all(1, "#68b573" if is_sel else BORDER_SUBTLE),
                        border_radius=8,
                        padding=12,
                        on_click=lambda e, cid=c["id"]: self._select_char(cid),
                        content=ft.Column(
                            spacing=6,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Text(c["name"], size=15, weight=ft.FontWeight.BOLD),
                                        ft.Text(c.get("species") or "Human", size=12, color=TEXT_MUTED),
                                    ],
                                ),
                                ft.Row(spacing=6, wrap=True, controls=pills),
                                ft.ProgressBar(value=hp_ratio, color=hp_color, bgcolor=BG_CANVAS, height=5),
                            ],
                        ),
                    )
                )

        left_pane = styled_card(
            expand=True,
            padding=14,
            content=ft.Column(
                expand=True,
                spacing=10,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(f"Active Party ({len(chars)})", size=16, weight=ft.FontWeight.BOLD),
                            ft.Button(
                                content="New Hero",
                                icon=ft.Icons.PERSON_ADD,
                                on_click=lambda e: self._switch_mode("forge"),
                            ),
                        ],
                    ),
                    ft.Column(expand=True, spacing=8, scroll=ft.ScrollMode.AUTO, controls=roster_cards),
                ],
            ),
        )

        selected = next((c for c in chars if c["id"] == self.selected_char_id), None)
        if not selected:
            right_pane: ft.Control = styled_card(
                expand=True,
                padding=24,
                content=ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.CENTER,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.SHIELD, size=44, color=TEXT_MUTED),
                        ft.Text("No Character Selected", size=18, weight=ft.FontWeight.BOLD),
                        ft.Text("Select a hero from the Party Roster or forge a new one.", color=TEXT_MUTED),
                    ],
                ),
            )
        elif self.editing_char_id == selected["id"] and self._can_edit_char(selected):
            right_pane = self._build_edit_sheet(selected, users, is_dm)
        else:
            right_pane = self._build_character_sheet(selected, users, is_dm)

        return ft.Row(
            expand=True,
            spacing=14,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[
                ft.Container(content=left_pane, expand=2),
                ft.Container(content=right_pane, expand=4),
            ],
        )

    def _select_char(self, char_id: int):
        self.selected_char_id = char_id
        if self.editing_char_id != char_id:
            self.editing_char_id = None
        self.refresh()
        self.app_page.update()

    def _build_character_sheet(self, c: dict, users: list[dict], is_dm: bool) -> ft.Container:
        can_edit = self._can_edit_char(c)
        hp_cur = int(c.get("hp_current") or 0)
        hp_max = max(1, int(c.get("hp_max") or 1))
        prof_bonus = 2 + (max(1, int(c.get("level") or 1)) - 1) // 4

        abilities = [
            ("STR", int(c.get("str_score") or 10)),
            ("DEX", int(c.get("dex_score") or 10)),
            ("CON", int(c.get("con_score") or 10)),
            ("INT", int(c.get("int_score") or 10)),
            ("WIS", int(c.get("wis_score") or 10)),
            ("CHA", int(c.get("cha_score") or 10)),
        ]

        stat_boxes: list[ft.Control] = []
        for abbr, val in abilities:
            stat_boxes.append(
                ft.Container(
                    width=102,
                    bgcolor=BG_ELEVATED,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=10,
                    padding=10,
                    content=ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=2,
                        controls=[
                            ft.Text(abbr, size=11, weight=ft.FontWeight.BOLD, color=TEXT_MUTED),
                            ft.Text(_fmt_mod(val), size=20, weight=ft.FontWeight.BOLD, color="#84c48d"),
                            stat_pill(f"Score {val}"),
                        ],
                    ),
                )
            )

        header_actions: list[ft.Control] = []
        if is_dm:
            owner_opts = [ft.dropdown.Option("unassigned", "Unassigned")] + [
                ft.dropdown.Option(str(u["id"]), f"Player: {u['username']}") for u in users
            ]
            current_owner_val = str(c["user_id"]) if c.get("user_id") is not None else "unassigned"
            header_actions.append(
                ft.Dropdown(
                    value=current_owner_val,
                    width=185,
                    dense=True,
                    tooltip="Assign character to player",
                    options=owner_opts,
                    on_select=lambda e, cid=c["id"]: self._assign_owner(cid, e.control.value or "unassigned"),
                )
            )
        if can_edit:
            header_actions.append(
                ft.OutlinedButton(
                    content="Edit Sheet",
                    icon=ft.Icons.EDIT,
                    on_click=lambda e, cid=c["id"]: self._start_edit_char(cid),
                )
            )
            header_actions.append(
                ft.IconButton(
                    icon=ft.Icons.DELETE_OUTLINE,
                    tooltip="Retire / Delete Character",
                    on_click=lambda e, cid=c["id"]: self._delete_char(cid),
                )
            )

        hp_controls: list[ft.Control] = [
            stat_pill(f"HP: {hp_cur} / {hp_max}", bgcolor="#213825", text_color="#84c48d"),
            stat_pill(f"AC: {c.get('ac', 10)}"),
            stat_pill(f"Speed: {c.get('speed', 30)} ft"),
            stat_pill(f"Proficiency: +{prof_bonus}"),
        ]
        if can_edit:
            hp_controls.extend(
                [
                    ft.IconButton(
                        icon=ft.Icons.REMOVE_CIRCLE_OUTLINE,
                        tooltip="-1 HP",
                        on_click=lambda e, cid=c["id"]: self._adjust_hp(cid, -1),
                    ),
                    ft.IconButton(
                        icon=ft.Icons.ADD_CIRCLE_OUTLINE,
                        tooltip="+1 HP",
                        on_click=lambda e, cid=c["id"]: self._adjust_hp(cid, 1),
                    ),
                    ft.IconButton(
                        icon=ft.Icons.LOCAL_FIRE_DEPARTMENT,
                        tooltip="-5 HP",
                        on_click=lambda e, cid=c["id"]: self._adjust_hp(cid, -5),
                    ),
                    ft.IconButton(
                        icon=ft.Icons.HEALING,
                        tooltip="+5 HP",
                        on_click=lambda e, cid=c["id"]: self._adjust_hp(cid, 5),
                    ),
                ]
            )

        sub_line = f"Level {c.get('level', 1)} {c.get('species', 'Human')} {c.get('class_name', 'Fighter')}"
        if c.get("subclass"):
            sub_line += f" ({c['subclass']})"
        if c.get("background"):
            sub_line += f" • {c['background']}"

        return styled_card(
            expand=True,
            padding=18,
            content=ft.Column(
                expand=True,
                scroll=ft.ScrollMode.AUTO,
                spacing=14,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        wrap=True,
                        controls=[
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text(c["name"], size=24, weight=ft.FontWeight.BOLD),
                                    ft.Text(sub_line, size=13, color=TEXT_MUTED),
                                ],
                            ),
                            ft.Row(spacing=8, wrap=True, controls=header_actions),
                        ],
                    ),
                    ft.Row(spacing=8, wrap=True, controls=hp_controls),
                    ft.Divider(height=1, color=BORDER_SUBTLE),
                    ft.Text("Ability Scores", size=14, weight=ft.FontWeight.BOLD),
                    ft.Row(spacing=10, wrap=True, controls=stat_boxes),
                    ft.Divider(height=1, color=BORDER_SUBTLE),
                    ft.Text("Features, Proficiencies & Notes", size=14, weight=ft.FontWeight.BOLD),
                    ft.Container(
                        bgcolor=BG_CANVAS,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=8,
                        padding=14,
                        content=ft.Markdown(
                            c.get("notes") or "*No features or backstory notes recorded yet.*",
                            selectable=True,
                        ),
                    ),
                ],
            ),
        )

    def _start_edit_char(self, char_id: int):
        self.editing_char_id = char_id
        self.refresh()
        self.app_page.update()

    def _cancel_edit_char(self):
        self.editing_char_id = None
        self.refresh()
        self.app_page.update()

    def _build_edit_sheet(self, c: dict, users: list[dict], is_dm: bool) -> ft.Container:
        name_tf = ft.TextField(label="Character Name", value=c["name"], dense=True)
        species_tf = ft.TextField(label="Species", value=c.get("species") or "Human", dense=True)
        class_tf = ft.TextField(label="Class", value=c.get("class_name") or "Fighter", dense=True)
        subclass_tf = ft.TextField(label="Subclass", value=c.get("subclass") or "", dense=True)
        bg_tf = ft.TextField(label="Background", value=c.get("background") or "", dense=True)

        lvl_tf = ft.TextField(label="Level", value=str(c.get("level", 1)), width=95, dense=True)
        hp_cur_tf = ft.TextField(label="Current HP", value=str(c.get("hp_current", 10)), width=110, dense=True)
        hp_max_tf = ft.TextField(label="Max HP", value=str(c.get("hp_max", 10)), width=110, dense=True)
        ac_tf = ft.TextField(label="AC", value=str(c.get("ac", 10)), width=95, dense=True)
        spd_tf = ft.TextField(label="Speed", value=str(c.get("speed", 30)), width=95, dense=True)

        stat_tfs = {
            "str": ft.TextField(label="STR", value=str(c.get("str_score", 10)), width=85, dense=True),
            "dex": ft.TextField(label="DEX", value=str(c.get("dex_score", 10)), width=85, dense=True),
            "con": ft.TextField(label="CON", value=str(c.get("con_score", 10)), width=85, dense=True),
            "int": ft.TextField(label="INT", value=str(c.get("int_score", 10)), width=85, dense=True),
            "wis": ft.TextField(label="WIS", value=str(c.get("wis_score", 10)), width=85, dense=True),
            "cha": ft.TextField(label="CHA", value=str(c.get("cha_score", 10)), width=85, dense=True),
        }

        notes_tf = ft.TextField(
            label="Features, Spells & Backstory (Markdown)",
            value=c.get("notes") or "",
            multiline=True,
            min_lines=5,
            max_lines=10,
        )

        def _int_or(val: str | None, fallback: int) -> int:
            try:
                return int((val or "").strip())
            except ValueError:
                return fallback

        def save_sheet(e):
            clean_name = (name_tf.value or "").strip()
            if not clean_name:
                return
            with get_conn() as conn:
                conn.execute(
                    """
                    UPDATE characters
                    SET name = ?, species = ?, class_name = ?, subclass = ?, background = ?,
                        level = ?, hp_current = ?, hp_max = ?, ac = ?, speed = ?,
                        str_score = ?, dex_score = ?, con_score = ?, int_score = ?, wis_score = ?, cha_score = ?,
                        notes = ?
                    WHERE id = ?
                    """,
                    (
                        clean_name,
                        (species_tf.value or "Human").strip(),
                        (class_tf.value or "Fighter").strip(),
                        (subclass_tf.value or "").strip(),
                        (bg_tf.value or "").strip(),
                        max(1, min(20, _int_or(lvl_tf.value, 1))),
                        max(0, _int_or(hp_cur_tf.value, 10)),
                        max(1, _int_or(hp_max_tf.value, 10)),
                        max(1, _int_or(ac_tf.value, 10)),
                        max(0, _int_or(spd_tf.value, 30)),
                        max(1, min(30, _int_or(stat_tfs["str"].value, 10))),
                        max(1, min(30, _int_or(stat_tfs["dex"].value, 10))),
                        max(1, min(30, _int_or(stat_tfs["con"].value, 10))),
                        max(1, min(30, _int_or(stat_tfs["int"].value, 10))),
                        max(1, min(30, _int_or(stat_tfs["wis"].value, 10))),
                        max(1, min(30, _int_or(stat_tfs["cha"].value, 10))),
                        (notes_tf.value or "").strip(),
                        c["id"],
                    ),
                )
            self.editing_char_id = None
            self.broadcast({"topic": "characters_updated"})

        return styled_card(
            expand=True,
            padding=18,
            content=ft.Column(
                expand=True,
                scroll=ft.ScrollMode.AUTO,
                spacing=10,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Edit Character Sheet", size=18, weight=ft.FontWeight.BOLD),
                            ft.Row(
                                spacing=8,
                                controls=[
                                    ft.OutlinedButton(content="Cancel", on_click=lambda e: self._cancel_edit_char()),
                                    ft.Button(content="Save Sheet", icon=ft.Icons.SAVE, on_click=save_sheet),
                                ],
                            ),
                        ],
                    ),
                    ft.Row(spacing=10, wrap=True, controls=[name_tf, species_tf, class_tf]),
                    ft.Row(spacing=10, wrap=True, controls=[subclass_tf, bg_tf]),
                    ft.Row(spacing=10, wrap=True, controls=[lvl_tf, hp_cur_tf, hp_max_tf, ac_tf, spd_tf]),
                    ft.Row(spacing=8, wrap=True, controls=list(stat_tfs.values())),
                    notes_tf,
                ],
            ),
        )

    def _step_forge_stat(self, key: str, delta: int):
        cur = self.forge_scores.get(key, 8)
        nxt = cur + delta
        if nxt < 8 or nxt > 15:
            return
        trial = dict(self.forge_scores)
        trial[key] = nxt
        if _calc_point_buy_spent(trial) > MAX_POINT_BUY_BUDGET:
            return
        self.forge_scores = trial
        self.refresh()
        self.app_page.update()

    def _reset_forge(self):
        self.forge_scores = {"str": 8, "dex": 8, "con": 8, "int": 8, "wis": 8, "cha": 8}
        self.refresh()
        self.app_page.update()

    def _build_forge_view(self) -> ft.Control:
        spent = _calc_point_buy_spent(self.forge_scores)
        remaining = MAX_POINT_BUY_BUDGET - spent
        users = self._fetch_users()
        is_dm = self.user.get("role") == "dm"

        name_tf = ft.TextField(label="Hero Name", hint_text="e.g. Thalion Mossblade", width=250, dense=True)
        species_dd = ft.Dropdown(
            label="Species",
            value="Human",
            width=180,
            dense=True,
            options=[ft.dropdown.Option(s, s) for s in DND_SPECIES],
        )
        class_dd = ft.Dropdown(
            label="Class",
            value="Fighter",
            width=180,
            dense=True,
            options=[ft.dropdown.Option(cl, cl) for cl in DND_CLASSES],
        )
        subclass_tf = ft.TextField(label="Subclass (optional)", width=200, dense=True)
        bg_tf = ft.TextField(label="Background", hint_text="e.g. Sage, Outlander", width=200, dense=True)
        lvl_tf = ft.TextField(label="Starting Level", value="1", width=130, dense=True)
        hp_tf = ft.TextField(label="Max HP", value="12", width=120, dense=True)
        ac_tf = ft.TextField(label="Armor Class (AC)", value="14", width=140, dense=True)
        spd_tf = ft.TextField(label="Speed (ft)", value="30", width=120, dense=True)

        default_owner = "unassigned" if is_dm else str(self.user.get("id"))
        owner_dd = ft.Dropdown(
            label="Assign to Player",
            value=default_owner,
            width=220,
            dense=True,
            options=[ft.dropdown.Option("unassigned", "Unassigned")]
            + [ft.dropdown.Option(str(u["id"]), f"{u['username']} ({u['role']})") for u in users],
        )

        notes_tf = ft.TextField(
            label="Starting Gear, Features & Backstory",
            multiline=True,
            min_lines=3,
            max_lines=6,
        )
        err_lbl = ft.Text("", size=12, color="#f28b82")

        stat_rows: list[ft.Control] = []
        labels = [
            ("str", "Strength"),
            ("dex", "Dexterity"),
            ("con", "Constitution"),
            ("int", "Intelligence"),
            ("wis", "Wisdom"),
            ("cha", "Charisma"),
        ]
        for key, full_name in labels:
            sc = self.forge_scores[key]
            cost = POINT_BUY_COSTS[sc]
            can_dec = sc > 8
            trial_inc = dict(self.forge_scores)
            trial_inc[key] = sc + 1
            can_inc = sc < 15 and _calc_point_buy_spent(trial_inc) <= MAX_POINT_BUY_BUDGET

            stat_rows.append(
                ft.Container(
                    bgcolor=BG_ELEVATED,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=8,
                    padding=10,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text(full_name, size=14, weight=ft.FontWeight.BOLD),
                                    ft.Text(f"Point Cost: {cost} pts • Modifier: {_fmt_mod(sc)}", size=12, color=TEXT_MUTED),
                                ],
                            ),
                            ft.Row(
                                spacing=8,
                                controls=[
                                    ft.IconButton(
                                        icon=ft.Icons.REMOVE,
                                        disabled=not can_dec,
                                        on_click=lambda e, k=key: self._step_forge_stat(k, -1),
                                    ),
                                    ft.Text(str(sc), size=18, weight=ft.FontWeight.BOLD, width=28, text_align=ft.TextAlign.CENTER),
                                    ft.IconButton(
                                        icon=ft.Icons.ADD,
                                        disabled=not can_inc,
                                        on_click=lambda e, k=key: self._step_forge_stat(k, 1),
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )

        def create_character(e):
            cname = (name_tf.value or "").strip()
            if not cname:
                err_lbl.value = "Character name is required."
                self.app_page.update()
                return

            try:
                lvl_val = max(1, min(20, int((lvl_tf.value or "1").strip())))
            except ValueError:
                lvl_val = 1
            try:
                hp_val = max(1, int((hp_tf.value or "10").strip()))
            except ValueError:
                hp_val = 10
            try:
                ac_val = max(1, int((ac_tf.value or "10").strip()))
            except ValueError:
                ac_val = 10
            try:
                spd_val = max(0, int((spd_tf.value or "30").strip()))
            except ValueError:
                spd_val = 30

            owner_id = (
                None
                if (owner_dd.value in (None, "unassigned"))
                else int(owner_dd.value)
            )
            if not is_dm:
                owner_id = self.user.get("id")

            with get_conn() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO characters (
                        user_id, name, species, class_name, subclass, level,
                        hp_current, hp_max, ac, speed,
                        str_score, dex_score, con_score, int_score, wis_score, cha_score,
                        background, notes, status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')
                    """,
                    (
                        owner_id,
                        cname,
                        species_dd.value or "Human",
                        class_dd.value or "Fighter",
                        (subclass_tf.value or "").strip(),
                        lvl_val,
                        hp_val,
                        hp_val,
                        ac_val,
                        spd_val,
                        self.forge_scores["str"],
                        self.forge_scores["dex"],
                        self.forge_scores["con"],
                        self.forge_scores["int"],
                        self.forge_scores["wis"],
                        self.forge_scores["cha"],
                        (bg_tf.value or "").strip(),
                        (notes_tf.value or "").strip(),
                    ),
                )
                self.selected_char_id = cur.lastrowid

            self.forge_scores = {"str": 8, "dex": 8, "con": 8, "int": 8, "wis": 8, "cha": 8}
            self.mode = "roster"
            self.broadcast({"topic": "characters_updated"})

        budget_color = "#84c48d" if remaining == 0 else "#ffcc80"

        return styled_card(
            expand=True,
            padding=18,
            content=ft.Column(
                expand=True,
                scroll=ft.ScrollMode.AUTO,
                spacing=12,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        wrap=True,
                        controls=[
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text("27-Point Buy Character Forge", size=20, weight=ft.FontWeight.BOLD),
                                    ft.Text(
                                        "Base scores range from 8 to 15 before species or feat bonuses.",
                                        size=12,
                                        color=TEXT_MUTED,
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=8,
                                controls=[
                                    stat_pill(
                                        f"Points Remaining: {remaining} / {MAX_POINT_BUY_BUDGET}",
                                        bgcolor="#213825",
                                        text_color=budget_color,
                                    ),
                                    ft.OutlinedButton(
                                        content="Reset Scores",
                                        icon=ft.Icons.REFRESH,
                                        on_click=lambda e: self._reset_forge(),
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Row(spacing=10, wrap=True, controls=[name_tf, species_dd, class_dd, subclass_tf]),
                    ft.Row(spacing=10, wrap=True, controls=[bg_tf, lvl_tf, hp_tf, ac_tf, spd_tf] + ([owner_dd] if is_dm else [])),
                    ft.Column(spacing=8, controls=stat_rows),
                    notes_tf,
                    err_lbl,
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.Button(
                                content="Forge Character",
                                icon=ft.Icons.CHECK_CIRCLE,
                                on_click=create_character,
                            ),
                            ft.OutlinedButton(
                                content="Back to Roster",
                                on_click=lambda e: self._switch_mode("roster"),
                            ),
                        ],
                    ),
                ],
            ),
        )