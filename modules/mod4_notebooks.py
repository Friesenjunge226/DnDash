from datetime import datetime
import flet as ft
from core.database import get_conn
from core.theme import (
    BG_CANVAS,
    BG_ELEVATED,
    BG_SURFACE,
    BORDER_SUBTLE,
    TEXT_MUTED,
    stat_pill,
    styled_card,
)

MAX_SUBTABS_PER_USER = 128

NOTE_STYLES = [
    "Normal Text",
    "Markdown",
    "Table",
    "HTML",
    "Mermaid.js",
    "Non-Executable Code",
    "Checklist",
    "Session Recap",
]

STYLE_TEMPLATES = {
    "Normal Text": "",
    "Markdown": "# Session Notes\n\n- **Key Event:** \n- **Clue:** \n- **Follow-up:** ",
    "Table": "| Location / NPC | Status | Notes |\n| --- | --- | --- |\n| Mossgate Inn | Friendly | Rumors of sunken ruins |\n| Old Watchtower | Hostile | Guarded by archers |",
    "HTML": "<section>\n  <h3>Faction Dossier</h3>\n  <p><strong>Leader:</strong> Unknown</p>\n</section>",
    "Mermaid.js": "flowchart TD\n    A[Start in Town] --> B{Take the Path?}\n    B -->|Moss Trail| C[Sunken Crypt]\n    B -->|River Road| D[Watchtower]",
    "Non-Executable Code": "# Reference formula / config note (never executed)\nDC = 10 + prof_bonus + wis_mod\nprint(f'Passive Perception: {DC}')",
    "Checklist": "[ ] Check rations and torches\n[ ] Ask innkeeper about the missing caravan\n[ ] Identify strange potion vial",
    "Session Recap": "## Where We Left Off\n- **Current Location:** \n- **Major Wins:** \n- **Open Threads:** ",
}


def _ensure_notebook_schema() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notebooks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tier TEXT NOT NULL,
                user_id INTEGER,
                title TEXT NOT NULL,
                style TEXT NOT NULL DEFAULT 'Normal Text',
                tags TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL DEFAULT '',
                tab_order INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(notebooks)").fetchall()}
        migrations = {
            "style": "ALTER TABLE notebooks ADD COLUMN style TEXT NOT NULL DEFAULT 'Normal Text'",
            "tags": "ALTER TABLE notebooks ADD COLUMN tags TEXT NOT NULL DEFAULT ''",
            "tab_order": "ALTER TABLE notebooks ADD COLUMN tab_order INTEGER NOT NULL DEFAULT 1",
            "updated_at": "ALTER TABLE notebooks ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''",
        }
        for col_name, sql in migrations.items():
            if col_name not in cols:
                conn.execute(sql)


class NotebooksModule(ft.Column):
    def __init__(self, page: ft.Page, current_user: dict, broadcast_fn):
        super().__init__(expand=True, spacing=12)
        self.app_page = page
        self.user = current_user
        self.broadcast = broadcast_fn
        _ensure_notebook_schema()

        self.active_tier = "personal"
        self.selected_note_id: int | None = None
        self.tag_filter = ""
        self.search_query = ""
        self.show_preview = False

        self.subtabs_strip = ft.Row(spacing=6, scroll=ft.ScrollMode.AUTO)
        self.editor_container = ft.Container(expand=True)
        self.status_banner = ft.Text("", size=12, color="#68b573")

        tier_segments = [
            ft.Segment(
                value="personal",
                label=ft.Text("Personal (Up to 128 Tabs)"),
                icon=ft.Icon(ft.Icons.LOCK),
            ),
            ft.Segment(
                value="party_no_dm",
                label=ft.Text("Party Only (No DM)"),
                icon=ft.Icon(ft.Icons.GROUP_OFF),
            ),
            ft.Segment(
                value="shared",
                label=ft.Text("Shared Campaign"),
                icon=ft.Icon(ft.Icons.PUBLIC),
            ),
        ]

        self.tier_selector = ft.SegmentedButton(
            selected=[self.active_tier],
            allow_multiple_selection=False,
            segments=tier_segments,
            on_change=lambda e: self._on_tier_change(list(e.control.selected)[0]),
        )

        self.search_input = ft.TextField(
            hint_text="Search notes...",
            width=190,
            dense=True,
            on_change=lambda e: self._on_filter_change(search_val=e.control.value or ""),
        )
        self.tag_filter_input = ft.TextField(
            hint_text="Filter by tag...",
            width=165,
            dense=True,
            on_change=lambda e: self._on_filter_change(tag_val=e.control.value or ""),
        )

        top_controls = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            wrap=True,
            spacing=10,
            controls=[
                self.tier_selector,
                ft.Row(
                    spacing=8,
                    wrap=True,
                    controls=[
                        self.search_input,
                        self.tag_filter_input,
                        ft.Button(
                            content="New Sub-Tab",
                            icon=ft.Icons.ADD,
                            on_click=self._create_subtab,
                        ),
                    ],
                ),
            ],
        )

        subtab_bar = styled_card(
            padding=8,
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Sub-Tabs", size=12, weight=ft.FontWeight.BOLD, color=TEXT_MUTED),
                            self.status_banner,
                        ],
                    ),
                    self.subtabs_strip,
                ],
            ),
        )

        self.controls = [
            top_controls,
            subtab_bar,
            self.editor_container,
        ]
        self.refresh()

    def _on_tier_change(self, new_tier: str):
        self.active_tier = new_tier
        self.selected_note_id = None
        self.show_preview = False
        self.refresh()
        self.app_page.update()

    def _on_filter_change(self, search_val: str | None = None, tag_val: str | None = None):
        if search_val is not None:
            self.search_query = search_val.strip().lower()
        if tag_val is not None:
            self.tag_filter = tag_val.strip().lower()
        self.refresh()
        self.app_page.update()

    def _is_party_no_dm_blocked(self) -> bool:
        return self.active_tier == "party_no_dm" and self.user["role"] == "dm"

    def _fetch_tier_notes(self) -> list[dict]:
        if self._is_party_no_dm_blocked():
            return []
        with get_conn() as conn:
            if self.active_tier == "personal":
                rows = conn.execute(
                    """
                    SELECT * FROM notebooks
                    WHERE tier = 'personal' AND user_id = ?
                    ORDER BY tab_order ASC, id ASC
                    """,
                    (self.user["id"],),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT n.*, u.username
                    FROM notebooks n
                    LEFT JOIN users u ON n.user_id = u.id
                    WHERE n.tier = ?
                    ORDER BY n.tab_order ASC, n.id ASC
                    """,
                    (self.active_tier,),
                ).fetchall()
            return [dict(r) for r in rows]

    def _matches_filters(self, note: dict) -> bool:
        if self.tag_filter:
            note_tags = [t.strip().lower() for t in (note.get("tags") or "").split(",") if t.strip()]
            if not any(self.tag_filter in t for t in note_tags):
                return False
        if self.search_query:
            haystack = f"{note.get('title', '')} {note.get('content', '')} {note.get('tags', '')} {note.get('style', '')}".lower()
            if self.search_query not in haystack:
                return False
        return True

    def _create_subtab(self, e=None):
        if self._is_party_no_dm_blocked():
            self.status_banner.value = "Party-Only notes are off-limits to the DM."
            self.status_banner.color = "#d9534f"
            self.app_page.update()
            return

        existing = self._fetch_tier_notes()
        if len(existing) >= MAX_SUBTABS_PER_USER:
            self.status_banner.value = f"Limit reached: max {MAX_SUBTABS_PER_USER} sub-tabs per player/tier."
            self.status_banner.color = "#d9534f"
            self.app_page.update()
            return

        next_order = (max([n.get("tab_order", 0) for n in existing], default=0) + 1)
        default_title = f"Tab {next_order}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

        with get_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO notebooks (tier, user_id, title, style, tags, content, tab_order, updated_at)
                VALUES (?, ?, ?, 'Normal Text', '', '', ?, ?)
                """,
                (self.active_tier, self.user["id"], default_title, next_order, now_str),
            )
            self.selected_note_id = cur.lastrowid

        self.status_banner.value = f"Created '{default_title}' ({len(existing) + 1}/{MAX_SUBTABS_PER_USER} tabs)."
        self.status_banner.color = "#68b573"
        if self.active_tier != "personal":
            self.broadcast({"topic": "notebooks_updated"})
        else:
            self.refresh()
            self.app_page.update()

    def _delete_note(self, note_id: int):
        if self._is_party_no_dm_blocked():
            return
        with get_conn() as conn:
            conn.execute("DELETE FROM notebooks WHERE id = ?", (note_id,))
        if self.selected_note_id == note_id:
            self.selected_note_id = None
        if self.active_tier != "personal":
            self.broadcast({"topic": "notebooks_updated"})
        else:
            self.refresh()
            self.app_page.update()

    def _save_note(self, note_id: int, title: str, style: str, tags: str, content: str):
        if self._is_party_no_dm_blocked():
            return
        clean_title = title.strip() or "Untitled Note"
        clean_tags = ", ".join(t.strip() for t in tags.split(",") if t.strip())
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

        with get_conn() as conn:
            conn.execute(
                """
                UPDATE notebooks
                SET title = ?, style = ?, tags = ?, content = ?, updated_at = ?
                WHERE id = ?
                """,
                (clean_title, style, clean_tags, content, now_str, note_id),
            )

        self.status_banner.value = f"Saved '{clean_title}' at {now_str}."
        self.status_banner.color = "#68b573"
        if self.active_tier != "personal":
            self.broadcast({"topic": "notebooks_updated"})
        else:
            self.refresh()
            self.app_page.update()

    def _build_preview_control(self, style: str, content: str) -> ft.Control:
        text_val = content or "*Empty note.*"
        if style == "Markdown":
            return ft.Container(
                expand=True,
                bgcolor=BG_CANVAS,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=8,
                padding=14,
                content=ft.Column(
                    scroll=ft.ScrollMode.AUTO,
                    expand=True,
                    controls=[ft.Markdown(text_val, selectable=True)],
                ),
            )
        if style == "Table":
            rows = [line.strip() for line in text_val.splitlines() if line.strip() and not set(line.strip().replace("|", "").replace("-", "").replace(":", "").strip()) == set()]
            parsed_rows = []
            for r in rows:
                cells = [c.strip() for c in r.strip("|").split("|")]
                parsed_rows.append(
                    ft.DataRow(cells=[ft.DataCell(ft.Text(cell, size=12)) for cell in cells])
                )
            col_count = max([len(r.cells) for r in parsed_rows], default=1)
            columns = [ft.DataColumn(ft.Text(f"Col {i + 1}", weight=ft.FontWeight.BOLD)) for i in range(col_count)]
            if parsed_rows:
                first_cells = [c.content.value if isinstance(c.content, ft.Text) else "" for c in parsed_rows[0].cells]
                columns = [ft.DataColumn(ft.Text(h or f"Col {i + 1}", weight=ft.FontWeight.BOLD)) for i, h in enumerate(first_cells)]
                parsed_rows = parsed_rows[1:]
            return ft.Container(
                expand=True,
                bgcolor=BG_CANVAS,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=8,
                padding=12,
                content=ft.Column(
                    scroll=ft.ScrollMode.AUTO,
                    expand=True,
                    controls=[ft.DataTable(columns=columns, rows=parsed_rows)],
                ),
            )
        if style == "Checklist":
            lines = [ln.strip() for ln in text_val.splitlines() if ln.strip()]
            items = []
            for ln in lines:
                checked = ln.lower().startswith("[x]")
                label = ln[3:].strip() if (ln.lower().startswith("[x]") or ln.startswith("[ ]")) else ln
                items.append(ft.Checkbox(value=checked, label=label, disabled=True))
            return ft.Container(
                expand=True,
                bgcolor=BG_CANVAS,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=8,
                padding=14,
                content=ft.Column(scroll=ft.ScrollMode.AUTO, expand=True, spacing=6, controls=items),
            )

        # HTML, Mermaid.js, Non-Executable Code, Normal Text, Session Recap preview
        return ft.Container(
            expand=True,
            bgcolor=BG_CANVAS,
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=8,
            padding=14,
            content=ft.Column(
                scroll=ft.ScrollMode.AUTO,
                expand=True,
                controls=[
                    ft.Text(
                        text_val,
                        selectable=True,
                        size=13,
                        font_family="monospace" if style in ("HTML", "Mermaid.js", "Non-Executable Code", "Table") else None,
                    )
                ],
            ),
        )

    def refresh(self):
        self.subtabs_strip.controls.clear()

        if self._is_party_no_dm_blocked():
            self.subtabs_strip.controls.append(
                ft.Text("Restricted: Players only.", size=12, color="#e09f3e", italic=True)
            )
            self.editor_container.content = styled_card(
                expand=True,
                padding=28,
                content=ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.CENTER,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=10,
                    controls=[
                        ft.Icon(ft.Icons.GROUP_OFF, size=44, color="#e09f3e"),
                        ft.Text("Party-Only Notebook (No DM)", size=20, weight=ft.FontWeight.BOLD),
                        ft.Text(
                            "This notebook belongs exclusively to the players so they can plan, strategize, "
                            "and keep secrets away from the Dungeon Master.",
                            color=TEXT_MUTED,
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ],
                ),
            )
            return

        all_notes = self._fetch_tier_notes()
        filtered_notes = [n for n in all_notes if self._matches_filters(n)]

        if not all_notes:
            self.subtabs_strip.controls.append(
                ft.Text(
                    f"No sub-tabs yet (0/{MAX_SUBTABS_PER_USER}). Click 'New Sub-Tab' to start.",
                    size=12,
                    color=TEXT_MUTED,
                    italic=True,
                )
            )
            self.editor_container.content = styled_card(
                expand=True,
                padding=24,
                content=ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.CENTER,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=10,
                    controls=[
                        ft.Icon(ft.Icons.EDIT_NOTE, size=44, color="#68b573"),
                        ft.Text("Empty Notebook", size=19, weight=ft.FontWeight.BOLD),
                        ft.Text(
                            f"Create up to {MAX_SUBTABS_PER_USER} sub-tabs for tables, Markdown, HTML, Mermaid.js, "
                            "checklists, recaps, and non-executable code notes.",
                            color=TEXT_MUTED,
                            text_align=ft.TextAlign.CENTER,
                        ),
                        ft.Button(content="Create First Sub-Tab", icon=ft.Icons.ADD, on_click=self._create_subtab),
                    ],
                ),
            )
            return

        if self.selected_note_id is None or not any(n["id"] == self.selected_note_id for n in filtered_notes):
            self.selected_note_id = filtered_notes[0]["id"] if filtered_notes else all_notes[0]["id"]

        for idx, n in enumerate(filtered_notes, start=1):
            is_sel = n["id"] == self.selected_note_id
            tab_label = f"{idx}. {n['title']}"
            self.subtabs_strip.controls.append(
                ft.Button(
                    content=tab_label,
                    icon=ft.Icons.DESCRIPTION_OUTLINED,
                    bgcolor="#3d7a47" if is_sel else BG_ELEVATED,
                    color="#ffffff" if is_sel else TEXT_MUTED,
                    on_click=lambda e, nid=n["id"]: self._select_note(nid),
                )
            )

        active_note = next((n for n in all_notes if n["id"] == self.selected_note_id), None)
        if not active_note:
            return

        title_tf = ft.TextField(label="Sub-Tab Title", value=active_note["title"], width=260, dense=True)
        style_dd = ft.Dropdown(
            label="Note Style",
            value=active_note.get("style") or "Normal Text",
            width=210,
            dense=True,
            options=[ft.dropdown.Option(s, s) for s in NOTE_STYLES],
        )
        tags_tf = ft.TextField(
            label="Tags (comma-separated)",
            value=active_note.get("tags") or "",
            hint_text="e.g. lore, npc, session-4, loot",
            width=260,
            dense=True,
        )
        content_tf = ft.TextField(
            label="Note Content",
            value=active_note.get("content") or "",
            multiline=True,
            min_lines=14,
            max_lines=22,
            expand=True,
        )

        def apply_template(e):
            chosen_style = style_dd.value or "Normal Text"
            tpl = STYLE_TEMPLATES.get(chosen_style, "")
            if tpl and not (content_tf.value or "").strip():
                content_tf.value = tpl
            self.app_page.update()

        style_dd.on_select = apply_template

        def toggle_preview_mode(e):
            self.show_preview = not self.show_preview
            self.refresh()
            self.app_page.update()

        # Tag pills row
        tag_list = [t.strip() for t in (active_note.get("tags") or "").split(",") if t.strip()]
        tag_pills = ft.Row(
            spacing=6,
            wrap=True,
            controls=[stat_pill(f"#{tg}") for tg in tag_list],
        )

        meta_bits = [
            stat_pill(active_note.get("style") or "Normal Text", bgcolor="#213825", text_color="#84c48d"),
            stat_pill(f"Tabs: {len(all_notes)}/{MAX_SUBTABS_PER_USER}"),
        ]
        if active_note.get("updated_at"):
            meta_bits.append(ft.Text(f"Updated: {active_note['updated_at']}", size=11, color=TEXT_MUTED))
        if "username" in active_note and active_note["username"]:
            meta_bits.append(ft.Text(f"By @{active_note['username']}", size=11, color=TEXT_MUTED))

        body_area: ft.Control = (
            self._build_preview_control(style_dd.value or "Normal Text", content_tf.value or "")
            if self.show_preview
            else content_tf
        )

        self.editor_container.content = styled_card(
            expand=True,
            padding=16,
            content=ft.Column(
                expand=True,
                spacing=10,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        wrap=True,
                        controls=[
                            ft.Row(spacing=8, wrap=True, controls=meta_bits),
                            ft.Row(
                                spacing=8,
                                controls=[
                                    ft.OutlinedButton(
                                        content="Edit Source" if self.show_preview else "Preview",
                                        icon=ft.Icons.EDIT if self.show_preview else ft.Icons.PREVIEW,
                                        on_click=toggle_preview_mode,
                                    ),
                                    ft.Button(
                                        content="Save Note",
                                        icon=ft.Icons.SAVE,
                                        on_click=lambda e, nid=active_note["id"]: self._save_note(
                                            nid,
                                            title_tf.value or "",
                                            style_dd.value or "Normal Text",
                                            tags_tf.value or "",
                                            content_tf.value or "",
                                        ),
                                    ),
                                    ft.IconButton(
                                        ft.Icons.DELETE_OUTLINE,
                                        tooltip="Delete Sub-Tab",
                                        on_click=lambda e, nid=active_note["id"]: self._delete_note(nid),
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Row(spacing=10, wrap=True, controls=[title_tf, style_dd, tags_tf]),
                    tag_pills,
                    body_area,
                ],
            ),
        )

    def _select_note(self, note_id: int):
        self.selected_note_id = note_id
        self.show_preview = False
        self.refresh()
        self.app_page.update()