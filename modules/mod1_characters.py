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

# 7 Lore Types: (Display Name, Badge BG, Accent/Text FG, Legacy DB Category)
LORE_TYPES: dict[str, tuple[str, str, str]] = {
    "Character": ("#1a2b3c", "#64b5f6", "npc"),
    "Premise": ("#36291a", "#ffcc80", "lore"),
    "Location": ("#233318", "#a3e635", "location"),
    "Faction": ("#2d1d36", "#ce93d8", "faction"),
    "Item": ("#361b1b", "#f28b82", "lore"),
    "Race": ("#382214", "#fb923c", "lore"),
    "Custom Rule": ("#262b30", "#cbd5e1", "lore"),
}

NPC_DISPOSITIONS: dict[str, tuple[str, str]] = {
    "Ally": ("#213825", "#84c48d"),
    "Neutral": ("#262b30", "#cbd5e1"),
    "Hostile": ("#361b1b", "#f28b82"),
    "Unknown": ("#36291a", "#ffcc80"),
}


def _ensure_lore_npc_schema() -> None:
    with get_conn() as conn:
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
        lore_cols = {r["name"] for r in conn.execute("PRAGMA table_info(lore_entries)").fetchall()}
        lore_migrations = {
            "title": "ALTER TABLE lore_entries ADD COLUMN title TEXT NOT NULL DEFAULT 'Untitled Lore'",
            "category": "ALTER TABLE lore_entries ADD COLUMN category TEXT NOT NULL DEFAULT 'lore'",
            "lore_type": "ALTER TABLE lore_entries ADD COLUMN lore_type TEXT NOT NULL DEFAULT 'Premise'",
            "tags": "ALTER TABLE lore_entries ADD COLUMN tags TEXT NOT NULL DEFAULT ''",
            "public_body": "ALTER TABLE lore_entries ADD COLUMN public_body TEXT NOT NULL DEFAULT ''",
            "dm_secret": "ALTER TABLE lore_entries ADD COLUMN dm_secret TEXT NOT NULL DEFAULT ''",
            "revealed": "ALTER TABLE lore_entries ADD COLUMN revealed INTEGER NOT NULL DEFAULT 0",
        }
        for col_name, sql in lore_migrations.items():
            if col_name not in lore_cols:
                conn.execute(sql)

        if "name" in lore_cols:
            conn.execute(
                "UPDATE lore_entries SET name = COALESCE(name, title, 'Untitled Lore') WHERE name IS NULL"
            )

        # Backfill lore_type from legacy category if needed
        conn.execute(
            """
            UPDATE lore_entries
            SET lore_type = CASE lower(COALESCE(category, 'lore'))
                WHEN 'npc' THEN 'Character'
                WHEN 'location' THEN 'Location'
                WHEN 'faction' THEN 'Faction'
                ELSE 'Premise'
            END
            WHERE lore_type IS NULL OR lore_type = ''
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
        npc_cols = {r["name"] for r in conn.execute("PRAGMA table_info(npc_entries)").fetchall()}
        npc_migrations = {
            "name": "ALTER TABLE npc_entries ADD COLUMN name TEXT NOT NULL DEFAULT 'Unnamed NPC'",
            "role_title": "ALTER TABLE npc_entries ADD COLUMN role_title TEXT NOT NULL DEFAULT ''",
            "location": "ALTER TABLE npc_entries ADD COLUMN location TEXT NOT NULL DEFAULT ''",
            "disposition": "ALTER TABLE npc_entries ADD COLUMN disposition TEXT NOT NULL DEFAULT 'Neutral'",
            "tags": "ALTER TABLE npc_entries ADD COLUMN tags TEXT NOT NULL DEFAULT ''",
            "public_bio": "ALTER TABLE npc_entries ADD COLUMN public_bio TEXT NOT NULL DEFAULT ''",
            "dm_secret": "ALTER TABLE npc_entries ADD COLUMN dm_secret TEXT NOT NULL DEFAULT ''",
            "revealed": "ALTER TABLE npc_entries ADD COLUMN revealed INTEGER NOT NULL DEFAULT 0",
        }
        for col_name, sql in npc_migrations.items():
            if col_name not in npc_cols:
                conn.execute(sql)


class LoreNpcModule(ft.Column):
    def __init__(self, page: ft.Page, current_user: dict, broadcast_fn):
        super().__init__(expand=True, spacing=12)
        self.app_page = page
        self.user = current_user
        self.broadcast = broadcast_fn
        _ensure_lore_npc_schema()

        self.mode = "lore"  # "lore" or "npcs"
        self.selected_id: int | None = None
        self.editing_id: int | None = None
        self.type_filter = "All"
        self.search_query = ""
        self.tag_filter = ""

        self.filter_chips_row: ft.Row = ft.Row(spacing=6, wrap=True)
        self.list_header_lbl = ft.Text("Entries", size=15, weight=ft.FontWeight.BOLD)
        self.list_col: ft.Column = ft.Column(expand=True, spacing=8, scroll=ft.ScrollMode.AUTO)
        self.detail_container: ft.Container = ft.Container(expand=True)
        self.form_container: ft.Container = ft.Container(expand=True)

        self.mode_switch = ft.SegmentedButton(
            selected=[self.mode],
            allow_multiple_selection=False,
            segments=[
                ft.Segment(value="lore", label=ft.Text("Lore Codex (7 Types)"), icon=ft.Icon(ft.Icons.AUTO_STORIES)),
                ft.Segment(value="npcs", label=ft.Text("NPC Roster"), icon=ft.Icon(ft.Icons.PERSON_SEARCH)),
            ],
            on_change=lambda e: self._switch_mode(list(e.control.selected)[0]),
        )

        self.search_tf = ft.TextField(
            hint_text="Search title, text, location...",
            width=220,
            dense=True,
            prefix_icon=ft.Icons.SEARCH,
            on_change=lambda e: self._on_filter(q=e.control.value or ""),
        )
        self.tag_tf = ft.TextField(
            hint_text="Filter by tag...",
            width=165,
            dense=True,
            prefix_icon=ft.Icons.TAG,
            on_change=lambda e: self._on_filter(t=e.control.value or ""),
        )

        top_bar = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            wrap=True,
            spacing=10,
            controls=[
                self.mode_switch,
                ft.Row(spacing=8, wrap=True, controls=[self.search_tf, self.tag_tf]),
            ],
        )

        split_row = ft.Row(
            expand=True,
            spacing=14,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[
                ft.Container(
                    expand=2,
                    content=styled_card(
                        expand=True,
                        padding=14,
                        content=ft.Column(
                            expand=True,
                            spacing=10,
                            controls=[
                                self.list_header_lbl,
                                self.list_col,
                            ],
                        ),
                    ),
                ),
                ft.Container(expand=4, content=self.detail_container),
            ],
        )
        if self.user["role"] == "dm":
            split_row.controls.append(ft.Container(expand=3, content=self.form_container))

        self.controls = [top_bar, self.filter_chips_row, split_row]
        self.refresh()

    def _switch_mode(self, new_mode: str):
        self.mode = new_mode
        self.selected_id = None
        self.editing_id = None
        self.type_filter = "All"
        self.refresh()
        self.app_page.update()

    def _set_type_filter(self, filter_val: str):
        self.type_filter = filter_val
        self.editing_id = None
        self.refresh()
        self.app_page.update()

    def _on_filter(self, q: str | None = None, t: str | None = None):
        if q is not None:
            self.search_query = q.strip().lower()
        if t is not None:
            self.tag_filter = t.strip().lower()
        self.refresh()
        self.app_page.update()

    def _fetch_items(self) -> list[dict]:
        is_dm = self.user["role"] == "dm"
        with get_conn() as conn:
            if self.mode == "lore":
                sql = "SELECT * FROM lore_entries" + ("" if is_dm else " WHERE revealed = 1") + " ORDER BY id DESC"
            else:
                sql = "SELECT * FROM npc_entries" + ("" if is_dm else " WHERE revealed = 1") + " ORDER BY id DESC"
            rows = [dict(r) for r in conn.execute(sql).fetchall()]

        filtered: list[dict] = []
        for item in rows:
            if self.type_filter != "All":
                if self.mode == "lore":
                    lt = item.get("lore_type") or "Premise"
                    if lt != self.type_filter:
                        continue
                else:
                    disp = item.get("disposition") or "Neutral"
                    if disp != self.type_filter:
                        continue

            if self.tag_filter:
                tags = [x.strip().lower() for x in (item.get("tags") or "").split(",") if x.strip()]
                if not any(self.tag_filter in x for x in tags):
                    continue

            if self.search_query:
                blob = " ".join(
                    str(item.get(k) or "")
                    for k in (
                        "title",
                        "name",
                        "lore_type",
                        "category",
                        "role_title",
                        "location",
                        "disposition",
                        "tags",
                        "public_body",
                        "public_bio",
                    )
                ).lower()
                if self.search_query not in blob:
                    continue
            filtered.append(item)
        return filtered

    def _toggle_reveal(self, item_id: int, current_revealed: int):
        if self.user["role"] != "dm":
            return
        table = "lore_entries" if self.mode == "lore" else "npc_entries"
        new_val = 0 if current_revealed else 1
        with get_conn() as conn:
            conn.execute(f"UPDATE {table} SET revealed = ? WHERE id = ?", (new_val, item_id))
        self.broadcast({"topic": "lore_updated"})

    def _delete_item(self, item_id: int):
        if self.user["role"] != "dm":
            return
        table = "lore_entries" if self.mode == "lore" else "npc_entries"
        with get_conn() as conn:
            conn.execute(f"DELETE FROM {table} WHERE id = ?", (item_id,))
        if self.selected_id == item_id:
            self.selected_id = None
        if self.editing_id == item_id:
            self.editing_id = None
        self.broadcast({"topic": "lore_updated"})

    def _select_item(self, item_id: int):
        self.selected_id = item_id
        if self.editing_id != item_id:
            self.editing_id = None
        self.refresh()
        self.app_page.update()

    def _build_filter_chips(self):
        chips: list[ft.Control] = []
        all_selected = self.type_filter == "All"
        chips.append(
            ft.Button(
                content="All",
                bgcolor="#3d7a47" if all_selected else BG_ELEVATED,
                color="#ffffff" if all_selected else TEXT_MUTED,
                on_click=lambda e: self._set_type_filter("All"),
            )
        )
        if self.mode == "lore":
            for ltype, (bg, fg, _) in LORE_TYPES.items():
                is_sel = self.type_filter == ltype
                chips.append(
                    ft.Button(
                        content=ltype,
                        bgcolor=bg if is_sel else BG_ELEVATED,
                        color=fg,
                        on_click=lambda e, val=ltype: self._set_type_filter(val),
                    )
                )
        else:
            for disp, (bg, fg) in NPC_DISPOSITIONS.items():
                is_sel = self.type_filter == disp
                chips.append(
                    ft.Button(
                        content=disp,
                        bgcolor=bg if is_sel else BG_ELEVATED,
                        color=fg,
                        on_click=lambda e, val=disp: self._set_type_filter(val),
                    )
                )
        self.filter_chips_row.controls = chips

    def refresh(self):
        self._build_filter_chips()
        items = self._fetch_items()
        is_dm = self.user["role"] == "dm"

        revealed_count = sum(1 for x in items if x.get("revealed"))
        self.list_header_lbl.value = (
            f"Entries ({len(items)} • {revealed_count} revealed)" if is_dm else f"Entries ({len(items)})"
        )

        if self.selected_id is None or not any(x["id"] == self.selected_id for x in items):
            self.selected_id = items[0]["id"] if items else None

        list_controls: list[ft.Control] = []
        if not items:
            list_controls.append(
                ft.Text(
                    "No revealed entries match your filter." if not is_dm else "No entries match your filter.",
                    size=12,
                    color=TEXT_MUTED,
                    italic=True,
                )
            )
        else:
            for item in items:
                is_sel = item["id"] == self.selected_id
                heading = item["title"] if self.mode == "lore" else item["name"]

                if self.mode == "lore":
                    ltype = item.get("lore_type") or "Premise"
                    badge_bg, badge_fg, _ = LORE_TYPES.get(ltype, ("#36291a", "#ffcc80", "lore"))
                    badge_label = ltype
                    sub = item.get("tags") or "No tags"
                else:
                    disp = item.get("disposition") or "Neutral"
                    badge_bg, badge_fg = NPC_DISPOSITIONS.get(disp, ("#262b30", "#cbd5e1"))
                    badge_label = disp
                    sub = f"{item.get('role_title') or 'NPC'} • {item.get('location') or 'Unknown'}"

                top_row_controls: list[ft.Control] = [
                    ft.Container(
                        width=4,
                        height=16,
                        bgcolor=badge_fg,
                        border_radius=2,
                    ),
                    ft.Text(heading, size=13, weight=ft.FontWeight.BOLD, expand=True),
                    stat_pill(badge_label, bgcolor=badge_bg, text_color=badge_fg),
                ]
                if is_dm and not item.get("revealed"):
                    top_row_controls.append(
                        stat_pill("HIDDEN", bgcolor="#2e2018", text_color="#e09f3e")
                    )

                list_controls.append(
                    ft.Container(
                        bgcolor="#213825" if is_sel else BG_ELEVATED,
                        border=ft.Border.all(1, badge_fg if is_sel else BORDER_SUBTLE),
                        border_radius=8,
                        padding=10,
                        on_click=lambda e, iid=item["id"]: self._select_item(iid),
                        content=ft.Column(
                            spacing=4,
                            controls=[
                                ft.Row(spacing=6, controls=top_row_controls),
                                ft.Text(sub, size=11, color=TEXT_MUTED, max_lines=1),
                            ],
                        ),
                    )
                )
        self.list_col.controls = list_controls

        selected = next((x for x in items if x["id"] == self.selected_id), None)
        if not selected:
            self.detail_container.content = styled_card(
                expand=True,
                padding=24,
                content=ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.CENTER,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.MENU_BOOK, size=42, color=TEXT_MUTED),
                        ft.Text("Select an Entry", size=18, weight=ft.FontWeight.BOLD),
                        ft.Text(
                            "Choose a Lore entry or NPC on the left to inspect its details.",
                            color=TEXT_MUTED,
                        ),
                    ],
                ),
            )
        elif is_dm and self.editing_id == selected["id"]:
            self.detail_container.content = self._build_inline_edit_card(selected)
        else:
            self.detail_container.content = self._build_detail_card(selected, is_dm)

        if is_dm:
            self._build_dm_form()

    def _build_detail_card(self, item: dict, is_dm: bool) -> ft.Container:
        is_lore = self.mode == "lore"
        title_txt = item["title"] if is_lore else item["name"]
        body_txt = item["public_body"] if is_lore else item["public_bio"]

        pills: list[ft.Control] = []
        if is_lore:
            ltype = item.get("lore_type") or "Premise"
            bg, fg, _ = LORE_TYPES.get(ltype, ("#36291a", "#ffcc80", "lore"))
            pills.append(stat_pill(ltype.upper(), bgcolor=bg, text_color=fg))
        else:
            disp = item.get("disposition") or "Neutral"
            bg, fg = NPC_DISPOSITIONS.get(disp, ("#262b30", "#cbd5e1"))
            pills.append(stat_pill(disp.upper(), bgcolor=bg, text_color=fg))
            if item.get("role_title"):
                pills.append(stat_pill(item["role_title"]))
            if item.get("location"):
                pills.append(stat_pill(f"Location: {item['location']}"))

        for tg in [x.strip() for x in (item.get("tags") or "").split(",") if x.strip()]:
            pills.append(stat_pill(f"#{tg}"))

        header_right: list[ft.Control] = []
        if is_dm:
            rev = int(bool(item.get("revealed")))
            header_right.extend(
                [
                    ft.OutlinedButton(
                        content="Edit",
                        icon=ft.Icons.EDIT,
                        on_click=lambda e, iid=item["id"]: self._start_edit(iid),
                    ),
                    ft.Button(
                        content="Hide" if rev else "Reveal",
                        icon=ft.Icons.VISIBILITY_OFF if rev else ft.Icons.VISIBILITY,
                        on_click=lambda e, iid=item["id"], r=rev: self._toggle_reveal(iid, r),
                    ),
                    ft.IconButton(
                        ft.Icons.DELETE_OUTLINE,
                        tooltip="Delete Entry",
                        on_click=lambda e, iid=item["id"]: self._delete_item(iid),
                    ),
                ]
            )

        detail_children: list[ft.Control] = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                wrap=True,
                controls=[
                    ft.Text(title_txt, size=22, weight=ft.FontWeight.BOLD),
                    ft.Row(spacing=8, controls=header_right),
                ],
            ),
            ft.Row(spacing=6, wrap=True, controls=pills),
            ft.Divider(height=1, color=BORDER_SUBTLE),
            ft.Container(
                expand=True,
                bgcolor=BG_CANVAS,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=8,
                padding=14,
                content=ft.Column(
                    expand=True,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        ft.Markdown(
                            body_txt or "*No public details recorded yet.*",
                            selectable=True,
                        )
                    ],
                ),
            ),
        ]

        if is_dm:
            detail_children.append(
                ft.Container(
                    bgcolor="#241c18",
                    border=ft.Border.all(1, "#5c3c24"),
                    border_radius=8,
                    padding=12,
                    content=ft.Column(
                        spacing=4,
                        controls=[
                            ft.Text(
                                "DM Secret Notes (Hidden from Players)",
                                size=12,
                                weight=ft.FontWeight.BOLD,
                                color="#e09f3e",
                            ),
                            ft.Text(item.get("dm_secret") or "No secret notes.", size=13, color="#e8c38a", selectable=True),
                        ],
                    ),
                )
            )

        return styled_card(
            expand=True,
            padding=18,
            content=ft.Column(expand=True, spacing=12, controls=detail_children),
        )

    def _start_edit(self, item_id: int):
        self.editing_id = item_id
        self.refresh()
        self.app_page.update()

    def _cancel_edit(self):
        self.editing_id = None
        self.refresh()
        self.app_page.update()

    def _build_inline_edit_card(self, item: dict) -> ft.Container:
        is_lore = self.mode == "lore"
        primary_tf = ft.TextField(
            label="Lore Title" if is_lore else "NPC Name",
            value=item["title"] if is_lore else item["name"],
            dense=True,
        )
        type_or_disp_dd = ft.Dropdown(
            label="Lore Type" if is_lore else "Disposition",
            dense=True,
            value=(item.get("lore_type") or "Premise") if is_lore else (item.get("disposition") or "Neutral"),
            options=(
                [ft.dropdown.Option(k, k) for k in LORE_TYPES.keys()]
                if is_lore
                else [ft.dropdown.Option(k, k) for k in NPC_DISPOSITIONS.keys()]
            ),
        )
        tags_tf = ft.TextField(
            label="Tags (comma-separated)",
            value=item.get("tags") or "",
            dense=True,
        )
        role_tf = ft.TextField(
            label="Role / Title",
            value=item.get("role_title") or "",
            dense=True,
        )
        loc_tf = ft.TextField(
            label="Location",
            value=item.get("location") or "",
            dense=True,
        )
        body_tf = ft.TextField(
            label="Public Description (Markdown supported)" if is_lore else "Public Bio (Markdown supported)",
            value=(item.get("public_body") if is_lore else item.get("public_bio")) or "",
            multiline=True,
            min_lines=5,
            max_lines=10,
        )
        secret_tf = ft.TextField(
            label="DM Secret Notes",
            value=item.get("dm_secret") or "",
            multiline=True,
            min_lines=3,
            max_lines=6,
        )

        def save_edits(e):
            clean_primary = (primary_tf.value or "").strip()
            if not clean_primary:
                return
            tags_clean = ", ".join(x.strip() for x in (tags_tf.value or "").split(",") if x.strip())

            with get_conn() as conn:
                if is_lore:
                    chosen_lt = type_or_disp_dd.value or "Premise"
                    _, _, legacy_cat = LORE_TYPES.get(chosen_lt, ("#36291a", "#ffcc80", "lore"))
                    lore_cols = {r["name"] for r in conn.execute("PRAGMA table_info(lore_entries)").fetchall()}
                    if "name" in lore_cols:
                        conn.execute(
                            """
                            UPDATE lore_entries
                            SET name = ?, title = ?, category = ?, lore_type = ?, tags = ?, public_body = ?, dm_secret = ?
                            WHERE id = ?
                            """,
                            (
                                clean_primary,
                                clean_primary,
                                legacy_cat,
                                chosen_lt,
                                tags_clean,
                                (body_tf.value or "").strip(),
                                (secret_tf.value or "").strip(),
                                item["id"],
                            ),
                        )
                    else:
                        conn.execute(
                            """
                            UPDATE lore_entries
                            SET title = ?, category = ?, lore_type = ?, tags = ?, public_body = ?, dm_secret = ?
                            WHERE id = ?
                            """,
                            (
                                clean_primary,
                                legacy_cat,
                                chosen_lt,
                                tags_clean,
                                (body_tf.value or "").strip(),
                                (secret_tf.value or "").strip(),
                                item["id"],
                            ),
                        )
                else:
                    conn.execute(
                        """
                        UPDATE npc_entries
                        SET name = ?, role_title = ?, location = ?, disposition = ?, tags = ?, public_bio = ?, dm_secret = ?
                        WHERE id = ?
                        """,
                        (
                            clean_primary,
                            (role_tf.value or "").strip(),
                            (loc_tf.value or "").strip(),
                            type_or_disp_dd.value or "Neutral",
                            tags_clean,
                            (body_tf.value or "").strip(),
                            (secret_tf.value or "").strip(),
                            item["id"],
                        ),
                    )
            self.editing_id = None
            self.broadcast({"topic": "lore_updated"})

        edit_fields: list[ft.Control] = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text("Edit Entry", size=18, weight=ft.FontWeight.BOLD),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.OutlinedButton(content="Cancel", on_click=lambda e: self._cancel_edit()),
                            ft.Button(content="Save Changes", icon=ft.Icons.SAVE, on_click=save_edits),
                        ],
                    ),
                ],
            ),
            primary_tf,
            ft.Row(spacing=10, wrap=True, controls=[type_or_disp_dd, tags_tf]),
        ]
        if not is_lore:
            edit_fields.append(ft.Row(spacing=10, wrap=True, controls=[role_tf, loc_tf]))
        edit_fields.extend([body_tf, secret_tf])

        return styled_card(
            expand=True,
            padding=18,
            content=ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10, controls=edit_fields),
        )

    def _build_dm_form(self):
        is_lore = self.mode == "lore"
        name_or_title = ft.TextField(
            label="Lore Title" if is_lore else "NPC Name",
            dense=True,
        )
        cat_or_disp = ft.Dropdown(
            label="Lore Type (Color-Coded)" if is_lore else "Disposition",
            dense=True,
            value="Premise" if is_lore else "Neutral",
            options=(
                [ft.dropdown.Option(k, k) for k in LORE_TYPES.keys()]
                if is_lore
                else [ft.dropdown.Option(k, k) for k in NPC_DISPOSITIONS.keys()]
            ),
        )
        extra_1 = ft.TextField(
            label="Tags (comma-separated)",
            hint_text="e.g. guild, ancient, moss-fen",
            dense=True,
        )
        extra_2 = ft.TextField(
            label="Role / Title",
            dense=True,
        )
        extra_3 = ft.TextField(
            label="Current Location",
            dense=True,
        )
        public_in = ft.TextField(
            label="Public Description (Markdown)" if is_lore else "Public Bio & Appearance (Markdown)",
            multiline=True,
            min_lines=3,
            max_lines=5,
        )
        secret_in = ft.TextField(
            label="DM Secret Notes (Hidden from players)",
            multiline=True,
            min_lines=2,
            max_lines=4,
        )
        reveal_cb = ft.Checkbox(label="Reveal to Party immediately", value=True)
        err_lbl = ft.Text("", size=12, color="#d9534f")

        def save_new_entry(e):
            primary = (name_or_title.value or "").strip()
            if not primary:
                err_lbl.value = "Name or title is required."
                self.app_page.update()
                return

            tags_clean = ", ".join(x.strip() for x in (extra_1.value or "").split(",") if x.strip())
            rev_int = 1 if reveal_cb.value else 0

            with get_conn() as conn:
                if is_lore:
                    chosen_lt = cat_or_disp.value or "Premise"
                    _, _, legacy_cat = LORE_TYPES.get(chosen_lt, ("#36291a", "#ffcc80", "lore"))
                    lore_table_cols = {r["name"] for r in conn.execute("PRAGMA table_info(lore_entries)").fetchall()}
                    if "name" in lore_table_cols:
                        cur = conn.execute(
                            """
                            INSERT INTO lore_entries (name, title, category, lore_type, tags, public_body, dm_secret, revealed)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                primary,
                                primary,
                                legacy_cat,
                                chosen_lt,
                                tags_clean,
                                (public_in.value or "").strip(),
                                (secret_in.value or "").strip(),
                                rev_int,
                            ),
                        )
                    else:
                        cur = conn.execute(
                            """
                            INSERT INTO lore_entries (title, category, lore_type, tags, public_body, dm_secret, revealed)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                primary,
                                legacy_cat,
                                chosen_lt,
                                tags_clean,
                                (public_in.value or "").strip(),
                                (secret_in.value or "").strip(),
                                rev_int,
                            ),
                        )
                    self.selected_id = cur.lastrowid
                else:
                    cur = conn.execute(
                        """
                        INSERT INTO npc_entries (name, role_title, location, disposition, tags, public_bio, dm_secret, revealed)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            primary,
                            (extra_2.value or "").strip(),
                            (extra_3.value or "").strip(),
                            cat_or_disp.value or "Neutral",
                            tags_clean,
                            (public_in.value or "").strip(),
                            (secret_in.value or "").strip(),
                            rev_int,
                        ),
                    )
                    self.selected_id = cur.lastrowid

            self.broadcast({"topic": "lore_updated"})

        form_fields: list[ft.Control] = [
            ft.Text(
                f"Create {'Lore Codex Entry' if is_lore else 'NPC'}",
                size=16,
                weight=ft.FontWeight.BOLD,
            ),
            name_or_title,
            cat_or_disp,
            extra_1,
        ]
        if not is_lore:
            form_fields.extend([extra_2, extra_3])
        form_fields.extend(
            [
                public_in,
                secret_in,
                reveal_cb,
                err_lbl,
                ft.Button(content="Save Entry", icon=ft.Icons.ADD, on_click=save_new_entry),
            ]
        )

        self.form_container.content = styled_card(
            expand=True,
            padding=16,
            content=ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10, controls=form_fields),
        )