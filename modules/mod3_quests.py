import json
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


class QuestsModule(ft.Column):
    def __init__(self, page: ft.Page, current_user: dict, broadcast_fn):
        super().__init__(expand=True, spacing=12)
        self.app_page = page
        self.user = current_user
        self.broadcast = broadcast_fn
        self.status_filter = "active"

        self.quest_list_col = ft.Column(expand=True, spacing=12, scroll=ft.ScrollMode.AUTO)
        self.dm_panel_col = ft.Column(expand=True, spacing=10, scroll=ft.ScrollMode.AUTO)

        filter_bar = ft.SegmentedButton(
            selected=[self.status_filter],
            allow_multiple_selection=False,
            segments=[
                ft.Segment(value="active", label=ft.Text("Active")),
                ft.Segment(value="completed", label=ft.Text("Completed")),
                ft.Segment(value="failed", label=ft.Text("Failed")),
                ft.Segment(value="all", label=ft.Text("All Quests")),
            ],
            on_change=lambda e: self._set_filter(list(e.control.selected)[0]),
        )

        header = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Row(
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.EXPLORE, color="#b5892e", size=20),
                        ft.Text("Campaign Quest Log", size=17, weight=ft.FontWeight.BOLD),
                    ],
                ),
                filter_bar,
            ],
        )

        workspace = ft.Row(
            expand=True,
            spacing=14,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[ft.Container(expand=3, content=self.quest_list_col)],
        )
        if self.user["role"] == "dm":
            workspace.controls.append(
                ft.Container(
                    expand=2,
                    content=styled_card(expand=True, padding=16, content=self.dm_panel_col),
                )
            )

        self.controls = [header, workspace]
        self.refresh()

    def _set_filter(self, val: str):
        self.status_filter = val
        self.refresh()
        self.app_page.update()

    # --- Database Operations ---
    def _fetch_quests(self) -> list[dict]:
        with get_conn() as conn:
            if self.status_filter == "all":
                rows = conn.execute("SELECT * FROM quests ORDER BY id DESC").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM quests WHERE status = ? ORDER BY id DESC",
                    (self.status_filter,),
                ).fetchall()
            return [dict(r) for r in rows]

    def _set_quest_status(self, quest_id: int, new_status: str):
        with get_conn() as conn:
            conn.execute("UPDATE quests SET status = ? WHERE id = ?", (new_status, quest_id))
        self.broadcast({"topic": "quests_updated"})

    def _delete_quest(self, quest_id: int):
        with get_conn() as conn:
            conn.execute("DELETE FROM quests WHERE id = ?", (quest_id,))
        self.broadcast({"topic": "quests_updated"})

    def _toggle_objective_done(self, quest_id: int, obj_idx: int):
        with get_conn() as conn:
            row = conn.execute("SELECT objectives_json FROM quests WHERE id = ?", (quest_id,)).fetchone()
            if not row:
                return
            objs = json.loads(row["objectives_json"] or "[]")
            if 0 <= obj_idx < len(objs):
                objs[obj_idx]["done"] = not objs[obj_idx].get("done", False)
                conn.execute("UPDATE quests SET objectives_json = ? WHERE id = ?", (json.dumps(objs), quest_id))
        self.broadcast({"topic": "quests_updated"})

    def _toggle_objective_hidden(self, quest_id: int, obj_idx: int):
        with get_conn() as conn:
            row = conn.execute("SELECT objectives_json FROM quests WHERE id = ?", (quest_id,)).fetchone()
            if not row:
                return
            objs = json.loads(row["objectives_json"] or "[]")
            if 0 <= obj_idx < len(objs):
                objs[obj_idx]["hidden"] = not objs[obj_idx].get("hidden", False)
                conn.execute("UPDATE quests SET objectives_json = ? WHERE id = ?", (json.dumps(objs), quest_id))
        self.broadcast({"topic": "quests_updated"})

    def _add_objective(self, quest_id: int, text: str, hidden: bool = False):
        clean = text.strip()
        if not clean:
            return
        with get_conn() as conn:
            row = conn.execute("SELECT objectives_json FROM quests WHERE id = ?", (quest_id,)).fetchone()
            if not row:
                return
            objs = json.loads(row["objectives_json"] or "[]")
            objs.append({"text": clean, "done": False, "hidden": hidden})
            conn.execute("UPDATE quests SET objectives_json = ? WHERE id = ?", (json.dumps(objs), quest_id))
        self.broadcast({"topic": "quests_updated"})

    # --- UI Rendering ---
    def refresh(self):
        quests = self._fetch_quests()
        self.quest_list_col.controls.clear()

        if not quests:
            self.quest_list_col.controls.append(
                styled_card(
                    padding=24,
                    content=ft.Text(
                        f"No {self.status_filter} quests found.",
                        color=TEXT_MUTED,
                        italic=True,
                    ),
                )
            )
        else:
            for q in quests:
                self.quest_list_col.controls.append(self._build_quest_card(q))

        if self.user["role"] == "dm":
            self._build_dm_panel()

    def _build_quest_card(self, q: dict) -> ft.Container:
        is_dm = self.user["role"] == "dm"
        all_objs = json.loads(q["objectives_json"] or "[]")
        visible_objs = (
            [(i, o) for i, o in enumerate(all_objs)]
            if is_dm
            else [(i, o) for i, o in enumerate(all_objs) if not o.get("hidden", False)]
        )

        done_count = sum(1 for _, o in visible_objs if o.get("done"))
        total_count = len(visible_objs)
        progress = (done_count / total_count) if total_count > 0 else 0.0

        status_colors = {
            "active": ("#213825", "#84c48d", "ACTIVE"),
            "completed": ("#1f2d3d", "#79c0ff", "COMPLETED"),
            "failed": ("#331c1c", "#f28b82", "FAILED"),
        }
        bg_pill, fg_pill, lbl_pill = status_colors.get(q["status"], (BG_ELEVATED, TEXT_MUTED, q["status"].upper()))

        obj_controls = []
        if not visible_objs:
            obj_controls.append(ft.Text("No revealed objectives yet.", size=12, color=TEXT_MUTED, italic=True))
        else:
            for idx, obj in visible_objs:
                is_done = bool(obj.get("done"))
                is_hidden = bool(obj.get("hidden"))
                row_items: list[ft.Control] = [
                    ft.Checkbox(
                        value=is_done,
                        label=obj.get("text", ""),
                        on_change=lambda _e, qid=q["id"], i=idx: self._toggle_objective_done(qid, i),
                    )
                ]
                if is_dm:
                    if is_hidden:
                        row_items.append(stat_pill("HIDDEN FROM PARTY", bgcolor="#2b2118", text_color="#e09f3e"))
                    row_items.append(
                        ft.IconButton(
                            ft.Icons.VISIBILITY_OFF if is_hidden else ft.Icons.VISIBILITY,
                            icon_size=16,
                            tooltip="Toggle Party Visibility",
                            on_click=lambda _e, qid=q["id"], i=idx: self._toggle_objective_hidden(qid, i),
                        )
                    )
                obj_controls.append(
                    ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=row_items)
                )

        # Quick add-objective bar for DM right inside each quest card
        if is_dm:
            new_obj_tf = ft.TextField(hint_text="Add objective step...", dense=True, expand=True)
            hid_cb = ft.Checkbox(label="Secret", value=False)
            obj_controls.append(
                ft.Row(
                    spacing=8,
                    controls=[
                        new_obj_tf,
                        hid_cb,
                        ft.Button(
                            content="Add Step",
                            icon=ft.Icons.ADD_TASK,
                            on_click=lambda e, qid=q["id"], tf=new_obj_tf, cb=hid_cb: self._add_objective(
                                qid, tf.value or "", bool(cb.value)
                            ),
                        ),
                    ],
                )
            )

        header_actions: list[ft.Control] = [stat_pill(lbl_pill, bgcolor=bg_pill, text_color=fg_pill)]
        if is_dm:
            status_dd = ft.Dropdown(
                value=q["status"],
                width=130,
                dense=True,
                options=[
                    ft.dropdown.Option("active", "Active"),
                    ft.dropdown.Option("completed", "Completed"),
                    ft.dropdown.Option("failed", "Failed"),
                ],
                on_select=lambda e, qid=q["id"]: self._set_quest_status(qid, e.control.value or "active"),
            )
            header_actions.extend(
                [
                    status_dd,
                    ft.IconButton(
                        ft.Icons.DELETE_OUTLINE,
                        icon_size=18,
                        tooltip="Delete Quest",
                        on_click=lambda _e, qid=q["id"]: self._delete_quest(qid),
                    ),
                ]
            )

        card_items = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                wrap=True,
                controls=[
                    ft.Text(q["title"], size=18, weight=ft.FontWeight.BOLD),
                    ft.Row(spacing=8, controls=header_actions),
                ],
            ),
            ft.Text(q["summary"] or "No quest description.", size=13, color=TEXT_MUTED),
            ft.Row(
                spacing=10,
                controls=[
                    ft.Container(
                        expand=True,
                        content=ft.ProgressBar(value=progress, color="#3d7a47", bgcolor=BG_ELEVATED, height=6),
                    ),
                    ft.Text(f"{done_count}/{total_count} steps", size=11, color=TEXT_MUTED),
                ],
            ),
            ft.Container(
                bgcolor=BG_ELEVATED,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=8,
                padding=10,
                content=ft.Column(spacing=4, controls=obj_controls),
            ),
        ]

        if is_dm and q["dm_secret_notes"]:
            card_items.append(
                ft.Container(
                    bgcolor="#241c18",
                    border=ft.Border.all(1, "#5c3c24"),
                    border_radius=8,
                    padding=10,
                    content=ft.Text(f"DM Secret Twist: {q['dm_secret_notes']}", size=12, color="#e8c38a"),
                )
            )

        return styled_card(padding=16, content=ft.Column(spacing=10, controls=card_items))

    def _build_dm_panel(self):
        self.dm_panel_col.controls.clear()

        q_title = ft.TextField(label="Quest Title", hint_text="e.g. Echoes in the Moss Crypt", dense=True)
        q_summary = ft.TextField(
            label="Public Hook & Rewards",
            hint_text="Who gave the quest, promised gold/items, and initial clues...",
            multiline=True,
            min_lines=2,
            max_lines=3,
        )
        q_first_obj = ft.TextField(label="Initial Objective (Optional)", hint_text="e.g. Find the crypt entrance", dense=True)
        q_secret = ft.TextField(
            label="DM Secret Twist / Notes (Hidden from Party)",
            multiline=True,
            min_lines=2,
            max_lines=3,
        )
        err_lbl = ft.Text("", size=12, color="#d9534f")

        def create_quest(e):
            t = (q_title.value or "").strip()
            if not t:
                err_lbl.value = "Quest title is required."
                self.app_page.update()
                return
            objs = []
            first = (q_first_obj.value or "").strip()
            if first:
                objs.append({"text": first, "done": False, "hidden": False})

            with get_conn() as conn:
                conn.execute(
                    """
                    INSERT INTO quests (title, status, summary, objectives_json, dm_secret_notes)
                    VALUES (?, 'active', ?, ?, ?)
                    """,
                    (
                        t,
                        (q_summary.value or "").strip(),
                        json.dumps(objs),
                        (q_secret.value or "").strip(),
                    ),
                )
            self.broadcast({"topic": "quests_updated"})

        self.dm_panel_col.controls.extend(
            [
                ft.Row(
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.ADD_ROAD, color="#68b573"),
                        ft.Text("Create New Quest", size=16, weight=ft.FontWeight.BOLD),
                    ],
                ),
                q_title,
                q_summary,
                q_first_obj,
                q_secret,
                err_lbl,
                ft.Button(content="Publish Quest", icon=ft.Icons.POST_ADD, on_click=create_quest),
            ]
        )