import json
from pathlib import Path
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

MAPS_DIR = Path("maps")


def _ensure_maps_table() -> None:
    MAPS_DIR.mkdir(exist_ok=True)
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS maps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                map_type TEXT NOT NULL DEFAULT 'Dungeon',
                image_path TEXT NOT NULL,
                description TEXT DEFAULT '',
                dm_notes TEXT DEFAULT '',
                pins_json TEXT NOT NULL DEFAULT '[]',
                is_active INTEGER NOT NULL DEFAULT 0
            )
            """
        )


class SceneModule(ft.Column):
    def __init__(self, page: ft.Page, current_user: dict, broadcast_fn):
        super().__init__(expand=True, spacing=14)
        self.app_page = page
        self.user = current_user
        self.broadcast = broadcast_fn
        _ensure_maps_table()

        self.map_viewer_container = ft.Container(expand=True)
        self.side_panel_container = ft.Container(expand=True)

        body_row = ft.Row(
            expand=True,
            spacing=14,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[
                ft.Container(expand=3, content=self.map_viewer_container),
                ft.Container(expand=2, content=self.side_panel_container),
            ],
        )

        self.controls = [body_row]
        self.refresh()

    def _get_maps(self) -> list[dict]:
        with get_conn() as conn:
            rows = conn.execute("SELECT * FROM maps ORDER BY is_active DESC, id DESC").fetchall()
            return [dict(r) for r in rows]

    def _activate_map(self, map_id: int):
        with get_conn() as conn:
            conn.execute("UPDATE maps SET is_active = 0")
            conn.execute("UPDATE maps SET is_active = 1 WHERE id = ?", (map_id,))
        self.broadcast({"topic": "scene_updated"})

    def _delete_map(self, map_id: int):
        with get_conn() as conn:
            conn.execute("DELETE FROM maps WHERE id = ?", (map_id,))
        self.broadcast({"topic": "scene_updated"})

    def _toggle_pin_visibility(self, map_id: int, pin_index: int):
        with get_conn() as conn:
            row = conn.execute("SELECT pins_json FROM maps WHERE id = ?", (map_id,)).fetchone()
            if not row:
                return
            pins = json.loads(row["pins_json"] or "[]")
            if 0 <= pin_index < len(pins):
                pins[pin_index]["revealed"] = not pins[pin_index].get("revealed", False)
                conn.execute("UPDATE maps SET pins_json = ? WHERE id = ?", (json.dumps(pins), map_id))
        self.broadcast({"topic": "scene_updated"})

    def _delete_pin(self, map_id: int, pin_index: int):
        with get_conn() as conn:
            row = conn.execute("SELECT pins_json FROM maps WHERE id = ?", (map_id,)).fetchone()
            if not row:
                return
            pins = json.loads(row["pins_json"] or "[]")
            if 0 <= pin_index < len(pins):
                pins.pop(pin_index)
                conn.execute("UPDATE maps SET pins_json = ? WHERE id = ?", (json.dumps(pins), map_id))
        self.broadcast({"topic": "scene_updated"})

    def _scan_local_maps(self) -> list[str]:
        MAPS_DIR.mkdir(exist_ok=True)
        exts = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
        files = [str(p) for p in sorted(MAPS_DIR.iterdir()) if p.is_file() and p.suffix.lower() in exts]
        return files

    def refresh(self):
        maps_list = self._get_maps()
        active_map = next((m for m in maps_list if m["is_active"]), maps_list[0] if maps_list else None)
        local_files = self._scan_local_maps()

        # --- Left: Active Dungeon / Cave / World Map Canvas ---
        if not active_map:
            self.map_viewer_container.content = styled_card(
                expand=True,
                padding=24,
                content=ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.CENTER,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=10,
                    controls=[
                        ft.Icon(ft.Icons.MAP_OUTLINED, size=48, color=TEXT_MUTED),
                        ft.Text("No Map Active", size=20, weight=ft.FontWeight.BOLD),
                        ft.Text(
                            "Drop dungeon, cave, or world map images into the 'maps/' folder and activate one on the right.",
                            color=TEXT_MUTED,
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ],
                ),
            )
        else:
            pins = json.loads(active_map["pins_json"] or "[]")
            visible_pins = (
                [(idx, p) for idx, p in enumerate(pins)]
                if self.user["role"] == "dm"
                else [(idx, p) for idx, p in enumerate(pins) if p.get("revealed")]
            )

            pin_chips = ft.Row(spacing=8, wrap=True)
            if not visible_pins:
                pin_chips.controls.append(
                    ft.Text("No revealed map markers/locations yet.", size=12, color=TEXT_MUTED, italic=True)
                )
            else:
                for idx, p in visible_pins:
                    is_rev = bool(p.get("revealed"))
                    badge_bg = "#213825" if is_rev else "#2b2118"
                    badge_fg = "#84c48d" if is_rev else "#e09f3e"
                    label = f"📍 {p.get('label', 'Marker')}" + (f" — {p.get('note')}" if p.get("note") else "")
                    if self.user["role"] == "dm":
                        pin_chips.controls.append(
                            ft.Container(
                                bgcolor=badge_bg,
                                border=ft.Border.all(1, BORDER_SUBTLE),
                                border_radius=6,
                                padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                                content=ft.Row(
                                    spacing=6,
                                    controls=[
                                        ft.Text(label, size=12, weight=ft.FontWeight.BOLD, color=badge_fg),
                                        ft.IconButton(
                                            ft.Icons.VISIBILITY if is_rev else ft.Icons.VISIBILITY_OFF,
                                            icon_size=15,
                                            tooltip="Toggle Reveal to Party",
                                            on_click=lambda e, mid=active_map["id"], i=idx: self._toggle_pin_visibility(mid, i),
                                        ),
                                        ft.IconButton(
                                            ft.Icons.CLOSE,
                                            icon_size=14,
                                            tooltip="Remove Pin",
                                            on_click=lambda e, mid=active_map["id"], i=idx: self._delete_pin(mid, i),
                                        ),
                                    ],
                                ),
                            )
                        )
                    else:
                        pin_chips.controls.append(stat_pill(label, bgcolor=badge_bg, text_color=badge_fg))

            img_path = active_map["image_path"]
            map_image = ft.Image(
                src=img_path,
                fit=ft.BoxFit.CONTAIN,
                expand=True,
                error_content=ft.Container(
                    alignment=ft.Alignment.CENTER,
                    padding=20,
                    content=ft.Text(
                        f"Could not load map image: '{img_path}'. Check that the file exists.",
                        color="#d9534f",
                    ),
                ),
            )

            left_children = [
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    controls=[
                        ft.Row(
                            spacing=10,
                            controls=[
                                ft.Icon(ft.Icons.MAP, color="#68b573", size=22),
                                ft.Text(active_map["title"], size=20, weight=ft.FontWeight.BOLD),
                                stat_pill(active_map["map_type"].upper(), bgcolor="#213825", text_color="#84c48d"),
                            ],
                        ),
                        ft.Text(active_map["description"] or "", size=12, color=TEXT_MUTED),
                    ],
                ),
                ft.Container(
                    expand=True,
                    bgcolor=BG_CANVAS,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=8,
                    padding=8,
                    content=map_image,
                ),
                ft.Column(
                    spacing=6,
                    controls=[
                        ft.Text("Map Locations & Markers", size=12, weight=ft.FontWeight.BOLD, color=TEXT_MUTED),
                        pin_chips,
                    ],
                ),
            ]

            if self.user["role"] == "dm":
                left_children.append(
                    ft.Container(
                        bgcolor="#241c18",
                        border=ft.Border.all(1, "#5c3c24"),
                        border_radius=8,
                        padding=10,
                        content=ft.Text(
                            f"DM Secret Map Notes: {active_map['dm_notes'] or 'None.'}",
                            size=12,
                            color="#e8c38a",
                        ),
                    )
                )

            self.map_viewer_container.content = styled_card(
                expand=True,
                padding=14,
                content=ft.Column(expand=True, spacing=10, controls=left_children),
            )

        # --- Right: Map Atlas Switcher + Add Map / Add Pin ---
        atlas_rows = ft.Column(spacing=8, scroll=ft.ScrollMode.AUTO, height=220)
        for m in maps_list:
            is_act = bool(m["is_active"])
            controls_right: list[ft.Control] = [
                ft.Button(
                    content="Active" if is_act else "Show Map",
                    disabled=is_act,
                    on_click=lambda _e, mid=m["id"]: self._activate_map(mid),
                )
            ]
            if self.user["role"] == "dm":
                controls_right.append(
                    ft.IconButton(
                        ft.Icons.DELETE_OUTLINE,
                        icon_size=18,
                        tooltip="Delete Map",
                        on_click=lambda _e, mid=m["id"]: self._delete_map(mid),
                    )
                )

            atlas_rows.controls.append(
                ft.Container(
                    bgcolor=BG_ELEVATED,
                    border=ft.Border.all(1, "#3d7a47" if is_act else BORDER_SUBTLE),
                    border_radius=8,
                    padding=10,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text(m["title"], size=13, weight=ft.FontWeight.BOLD),
                                    ft.Text(f"{m['map_type']} • {m['image_path']}", size=11, color=TEXT_MUTED),
                                ],
                            ),
                            ft.Row(spacing=4, controls=controls_right),
                        ],
                    ),
                )
            )

        right_sections = [
            ft.Text("Map Atlas (World / Dungeons / Caves)", size=16, weight=ft.FontWeight.BOLD),
            atlas_rows,
        ]

        if self.user["role"] == "dm":
            # Add Map Form
            map_title_in = ft.TextField(label="Map Name", hint_text="e.g. Shattered Caverns", dense=True)
            map_type_dd = ft.Dropdown(
                label="Type",
                width=145,
                dense=True,
                value="Dungeon",
                options=[
                    ft.dropdown.Option("World", "World Map"),
                    ft.dropdown.Option("Dungeon", "Dungeon"),
                    ft.dropdown.Option("Cave", "Cave"),
                    ft.dropdown.Option("Settlement", "Town / Region"),
                ],
            )
            local_dd = ft.Dropdown(
                label="From maps/ folder",
                width=210,
                dense=True,
                options=[ft.dropdown.Option(f, Path(f).name) for f in local_files],
                value=local_files[0] if local_files else None,
            )
            custom_path_in = ft.TextField(
                label="Or File Path / URL",
                hint_text="maps/cave_01.png or https://...",
                dense=True,
            )
            map_desc_in = ft.TextField(label="Public Caption", dense=True)
            map_secret_in = ft.TextField(label="DM Secret Notes", dense=True)
            set_active_cb = ft.Checkbox(label="Display to party immediately", value=True)
            msg_out = ft.Text("", size=12, color="#68b573")

            def save_map(e):
                title_val = (map_title_in.value or "").strip()
                chosen_path = (custom_path_in.value or "").strip() or (local_dd.value or "")
                if not title_val or not chosen_path:
                    msg_out.value = "Provide a map name and select or enter an image path."
                    msg_out.color = "#d9534f"
                    self.app_page.update()
                    return

                with get_conn() as conn:
                    if set_active_cb.value:
                        conn.execute("UPDATE maps SET is_active = 0")
                    conn.execute(
                        """
                        INSERT INTO maps (title, map_type, image_path, description, dm_notes, pins_json, is_active)
                        VALUES (?, ?, ?, ?, ?, '[]', ?)
                        """,
                        (
                            title_val,
                            map_type_dd.value or "Dungeon",
                            chosen_path,
                            (map_desc_in.value or "").strip(),
                            (map_secret_in.value or "").strip(),
                            1 if set_active_cb.value else 0,
                        ),
                    )
                self.broadcast({"topic": "scene_updated"})

            right_sections.extend(
                [
                    ft.Divider(height=1, color=BORDER_SUBTLE),
                    ft.Text("Register New Map", size=14, weight=ft.FontWeight.BOLD),
                    ft.Row(spacing=8, controls=[ft.Container(expand=True, content=map_title_in), map_type_dd]),
                    ft.Row(spacing=8, controls=[local_dd, ft.Container(expand=True, content=custom_path_in)]),
                    ft.Row(spacing=8, controls=[ft.Container(expand=True, content=map_desc_in), ft.Container(expand=True, content=map_secret_in)]),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            set_active_cb,
                            ft.Button(content="Add Map", icon=ft.Icons.ADD_PHOTO_ALTERNATE, on_click=save_map),
                        ],
                    ),
                ]
            )

            # Add Pin / Marker to Active Map
            if active_map:
                pin_label_in = ft.TextField(label="Pin / Room / Landmark", hint_text="e.g. Collapsed Shaft", width=180, dense=True)
                pin_note_in = ft.TextField(label="Note", hint_text="e.g. Slippery ledges", dense=True)
                pin_rev_cb = ft.Checkbox(label="Reveal to players", value=False)

                def add_pin(e):
                    lbl = (pin_label_in.value or "").strip()
                    if not lbl:
                        return
                    with get_conn() as conn:
                        row = conn.execute("SELECT pins_json FROM maps WHERE id = ?", (active_map["id"],)).fetchone()
                        pins = json.loads(row["pins_json"] or "[]") if row else []
                        pins.append({
                            "label": lbl,
                            "note": (pin_note_in.value or "").strip(),
                            "revealed": bool(pin_rev_cb.value),
                        })
                        conn.execute(
                            "UPDATE maps SET pins_json = ? WHERE id = ?",
                            (json.dumps(pins), active_map["id"]),
                        )
                    self.broadcast({"topic": "scene_updated"})

                right_sections.extend(
                    [
                        ft.Divider(height=1, color=BORDER_SUBTLE),
                        ft.Text(f"Add Pin to '{active_map['title']}'", size=14, weight=ft.FontWeight.BOLD),
                        ft.Row(spacing=8, controls=[pin_label_in, ft.Container(expand=True, content=pin_note_in)]),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                pin_rev_cb,
                                ft.Button(content="Add Marker", icon=ft.Icons.ADD_LOCATION, on_click=add_pin),
                            ],
                        ),
                    ]
                )

            right_sections.append(msg_out)

        self.side_panel_container.content = styled_card(
            expand=True,
            padding=14,
            content=ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10, controls=right_sections),
        )