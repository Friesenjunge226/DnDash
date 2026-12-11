import json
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

CATEGORY_STYLES: dict[str, tuple[str, str]] = {
    "Weapon": ("#361b1b", "#f28b82"),
    "Armor": ("#1a2b3c", "#64b5f6"),
    "Potion / Consumable": ("#213825", "#84c48d"),
    "Treasure / Magic": ("#2d1d36", "#ce93d8"),
    "Quest Item": ("#36291a", "#ffcc80"),
    "Gear": ("#262b30", "#cbd5e1"),
}


def _ensure_inventory_schema() -> None:
    with get_conn() as conn:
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
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(inventory_items)").fetchall()}
        migrations = {
            "category": "ALTER TABLE inventory_items ADD COLUMN category TEXT NOT NULL DEFAULT 'Gear'",
            "quantity": "ALTER TABLE inventory_items ADD COLUMN quantity INTEGER NOT NULL DEFAULT 1",
            "weight_lb": "ALTER TABLE inventory_items ADD COLUMN weight_lb REAL NOT NULL DEFAULT 0.0",
            "owner_key": "ALTER TABLE inventory_items ADD COLUMN owner_key TEXT NOT NULL DEFAULT 'stash'",
            "owner_char_id": "ALTER TABLE inventory_items ADD COLUMN owner_char_id INTEGER",
            "is_stash": "ALTER TABLE inventory_items ADD COLUMN is_stash INTEGER NOT NULL DEFAULT 1",
            "triaged": "ALTER TABLE inventory_items ADD COLUMN triaged INTEGER NOT NULL DEFAULT 1",
            "equipped": "ALTER TABLE inventory_items ADD COLUMN equipped INTEGER NOT NULL DEFAULT 0",
            "votes_json": "ALTER TABLE inventory_items ADD COLUMN votes_json TEXT NOT NULL DEFAULT '{}'",
            "tags": "ALTER TABLE inventory_items ADD COLUMN tags TEXT NOT NULL DEFAULT ''",
            "notes": "ALTER TABLE inventory_items ADD COLUMN notes TEXT NOT NULL DEFAULT ''",
        }
        for col_name, sql in migrations.items():
            if col_name not in cols:
                conn.execute(sql)

        if "owner_type" in cols:
            conn.execute(
                """
                UPDATE inventory_items
                SET owner_type = CASE
                    WHEN COALESCE(triaged, 1) = 0 THEN 'unassigned_loot'
                    WHEN COALESCE(is_stash, 1) = 1 THEN 'bag_of_holding'
                    ELSE 'character'
                END
                WHERE owner_type IS NULL
                   OR owner_type NOT IN ('unassigned_loot', 'character', 'bag_of_holding', 'trash')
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


class InventoryModule(ft.Column):
    def __init__(self, page: ft.Page, current_user: dict, broadcast_fn):
        super().__init__(expand=True, spacing=12)
        self.app_page = page
        self.user = current_user
        self.broadcast = broadcast_fn
        _ensure_inventory_schema()

        self.view_filter: str | None = None
        self.search_q = ""
        self.tag_q = ""

        self.content_area: ft.Column = ft.Column(expand=True, spacing=12)
        self.controls = [self.content_area]
        self.refresh()

    def _on_filter_change(self, q: str | None = None, t: str | None = None):
        if q is not None:
            self.search_q = q.strip().lower()
        if t is not None:
            self.tag_q = t.strip().lower()
        self.refresh()
        self.app_page.update()

    def _set_view_filter(self, fval: str):
        self.view_filter = fval
        self.refresh()
        self.app_page.update()

    def _fetch_users(self) -> list[dict]:
        with get_conn() as conn:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            role_clause = "WHERE role != 'dm'" if "role" in cols else ""
            rows = conn.execute(f"SELECT id, username FROM users {role_clause} ORDER BY username ASC").fetchall()
            return [dict(r) for r in rows]

    def _fetch_characters(self) -> list[dict]:
        with get_conn() as conn:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(characters)").fetchall()}
            class_expr = (
                "class_name"
                if "class_name" in cols
                else ('"class" AS class_name' if "class" in cols else "'' AS class_name")
            )
            level_expr = "level" if "level" in cols else "1 AS level"
            str_expr = "str_score" if "str_score" in cols else "10 AS str_score"
            user_expr = "user_id" if "user_id" in cols else "NULL AS user_id"
            status_clause = "WHERE status = 'active'" if "status" in cols else ""
            rows = conn.execute(
                f"""
                SELECT id, name, {class_expr}, {level_expr}, {str_expr}, {user_expr}
                FROM characters
                {status_clause}
                ORDER BY name ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def _fetch_items(self) -> list[dict]:
        with get_conn() as conn:
            rows = conn.execute(
                """
                SELECT i.*, c.name AS char_name
                FROM inventory_items i
                LEFT JOIN characters c ON i.owner_char_id = c.id
                ORDER BY i.triaged ASC, i.equipped DESC, i.id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def _build_holders(self, players: list[dict], chars: list[dict]) -> tuple[list[dict], dict[str, dict]]:
        holders: list[dict] = []
        seen_keys: set[str] = set()

        for p in players:
            pkey = f"user_{p['id']}"
            bound_chars = [c for c in chars if c.get("user_id") == p["id"]]
            if bound_chars:
                for bc in bound_chars:
                    ckey = f"char_{bc['id']}"
                    if ckey not in seen_keys:
                        seen_keys.add(ckey)
                        holders.append(
                            {
                                "key": ckey,
                                "label": f"{bc['name']} ({p['username']})",
                                "short_label": bc["name"],
                                "subtitle": f"Level {bc.get('level', 1)} {bc.get('class_name', 'Adventurer')} • Player: {p['username']}",
                                "capacity": float(int(bc.get("str_score") or 10) * 15),
                                "owner_char_id": bc["id"],
                                "is_stash": 0,
                                "user_id": p["id"],
                            }
                        )
            else:
                if pkey not in seen_keys:
                    seen_keys.add(pkey)
                    holders.append(
                        {
                            "key": pkey,
                            "label": f"{p['username']}'s Pack",
                            "short_label": f"{p['username']}'s Pack",
                            "subtitle": f"Personal Player Inventory • {p['username']}",
                            "capacity": 150.0,
                            "owner_char_id": None,
                            "is_stash": 0,
                            "user_id": p["id"],
                        }
                    )

        for c in chars:
            ckey = f"char_{c['id']}"
            if ckey not in seen_keys:
                seen_keys.add(ckey)
                holders.append(
                    {
                        "key": ckey,
                        "label": c["name"],
                        "short_label": c["name"],
                        "subtitle": f"Level {c.get('level', 1)} {c.get('class_name', 'Adventurer')}",
                        "capacity": float(int(c.get("str_score") or 10) * 15),
                        "owner_char_id": c["id"],
                        "is_stash": 0,
                        "user_id": c.get("user_id"),
                    }
                )

        stash_holder = {
            "key": "stash",
            "label": "Party Stash",
            "short_label": "Party Stash",
            "subtitle": "Shared Bag of Holding & Group Loot Vault",
            "capacity": 500.0,
            "owner_char_id": None,
            "is_stash": 1,
            "user_id": None,
        }
        holders.append(stash_holder)

        holder_map = {h["key"]: h for h in holders}
        return holders, holder_map

    def _get_effective_owner_key(self, item: dict, holder_map: dict[str, dict]) -> str:
        ok = item.get("owner_key")
        if ok and ok in holder_map:
            return ok
        if item.get("is_stash") or not item.get("owner_char_id"):
            return "stash"
        ckey = f"char_{item['owner_char_id']}"
        return ckey if ckey in holder_map else "stash"

    def _cast_vote(self, item_id: int, target_key: str):
        voter_key = str(self.user["id"])
        with get_conn() as conn:
            row = conn.execute("SELECT votes_json FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                return
            try:
                votes = json.loads(row["votes_json"] or "{}")
                if not isinstance(votes, dict):
                    votes = {}
            except Exception:
                votes = {}

            if votes.get(voter_key) == target_key:
                votes.pop(voter_key, None)
            else:
                votes[voter_key] = target_key

            conn.execute(
                "UPDATE inventory_items SET votes_json = ? WHERE id = ?",
                (json.dumps(votes), item_id),
            )
        self.broadcast({"topic": "inventory_updated"})

    def _finalize_triage_item(self, item_id: int, target_key: str, holder_map: dict[str, dict]):
        if target_key == "discard":
            with get_conn() as conn:
                conn.execute("DELETE FROM inventory_items WHERE id = ?", (item_id,))
            self.broadcast({"topic": "inventory_updated"})
            return

        h = holder_map.get(target_key, holder_map["stash"])
        is_stash = 1 if h["key"] == "stash" else 0
        owner_char_id = h.get("owner_char_id")

        with get_conn() as conn:
            inv_cols = {r["name"] for r in conn.execute("PRAGMA table_info(inventory_items)").fetchall()}
            if "owner_type" in inv_cols:
                otype = "bag_of_holding" if is_stash else "character"
                conn.execute(
                    """
                    UPDATE inventory_items
                    SET owner_key = ?, owner_char_id = ?, is_stash = ?, owner_type = ?, triaged = 1, votes_json = '{}'
                    WHERE id = ?
                    """,
                    (h["key"], owner_char_id, is_stash, otype, item_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE inventory_items
                    SET owner_key = ?, owner_char_id = ?, is_stash = ?, triaged = 1, votes_json = '{}'
                    WHERE id = ?
                    """,
                    (h["key"], owner_char_id, is_stash, item_id),
                )
        self.broadcast({"topic": "inventory_updated"})

    def _transfer_item(self, item_id: int, target_key: str, holder_map: dict[str, dict]):
        if target_key == "discard":
            with get_conn() as conn:
                conn.execute("DELETE FROM inventory_items WHERE id = ?", (item_id,))
            self.broadcast({"topic": "inventory_updated"})
            return

        h = holder_map.get(target_key, holder_map["stash"])
        is_stash = 1 if h["key"] == "stash" else 0
        owner_char_id = h.get("owner_char_id")

        with get_conn() as conn:
            inv_cols = {r["name"] for r in conn.execute("PRAGMA table_info(inventory_items)").fetchall()}
            if "owner_type" in inv_cols:
                otype = "bag_of_holding" if is_stash else "character"
                conn.execute(
                    """
                    UPDATE inventory_items
                    SET owner_key = ?, owner_char_id = ?, is_stash = ?, owner_type = ?, equipped = 0
                    WHERE id = ?
                    """,
                    (h["key"], owner_char_id, is_stash, otype, item_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE inventory_items
                    SET owner_key = ?, owner_char_id = ?, is_stash = ?, equipped = 0
                    WHERE id = ?
                    """,
                    (h["key"], owner_char_id, is_stash, item_id),
                )
        self.broadcast({"topic": "inventory_updated"})

    def _get_purse(self, holder_key: str) -> dict:
        with get_conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO inventory_purses (holder_key, gp, sp, cp) VALUES (?, 0, 0, 0)",
                (holder_key,),
            )
            row = conn.execute(
                "SELECT gp, sp, cp FROM inventory_purses WHERE holder_key = ?",
                (holder_key,),
            ).fetchone()
            return dict(row) if row else {"gp": 0, "sp": 0, "cp": 0}

    def _update_purse(self, holder_key: str, coin: str, delta: int):
        if coin not in ("gp", "sp", "cp"):
            return
        with get_conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO inventory_purses (holder_key, gp, sp, cp) VALUES (?, 0, 0, 0)",
                (holder_key,),
            )
            conn.execute(
                f"UPDATE inventory_purses SET {coin} = MAX(0, {coin} + ?) WHERE holder_key = ?",
                (delta, holder_key),
            )
        self.broadcast({"topic": "inventory_updated"})

    def _toggle_equipped(self, item_id: int, current_eq: int):
        new_eq = 0 if current_eq else 1
        with get_conn() as conn:
            conn.execute("UPDATE inventory_items SET equipped = ? WHERE id = ?", (new_eq, item_id))
        self.broadcast({"topic": "inventory_updated"})

    def _adjust_qty(self, item_id: int, delta: int):
        with get_conn() as conn:
            row = conn.execute("SELECT quantity FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                return
            new_qty = max(0, int(row["quantity"]) + delta)
            if new_qty == 0:
                conn.execute("DELETE FROM inventory_items WHERE id = ?", (item_id,))
            else:
                conn.execute("UPDATE inventory_items SET quantity = ? WHERE id = ?", (new_qty, item_id))
        self.broadcast({"topic": "inventory_updated"})

    def _delete_item(self, item_id: int):
        with get_conn() as conn:
            conn.execute("DELETE FROM inventory_items WHERE id = ?", (item_id,))
        self.broadcast({"topic": "inventory_updated"})

    def _find_my_holder_key(self, holders: list[dict]) -> str:
        for h in holders:
            if h.get("user_id") == self.user["id"]:
                return h["key"]
        return "stash"

    def refresh(self):
        players = self._fetch_users()
        chars = self._fetch_characters()
        holders, holder_map = self._build_holders(players, chars)
        all_items = self._fetch_items()
        is_dm = self.user["role"] == "dm"
        my_holder_key = self._find_my_holder_key(holders)

        if self.view_filter is None:
            self.view_filter = "stash" if is_dm else my_holder_key

        untriaged = [it for it in all_items if not it.get("triaged")]

        if untriaged and not is_dm:
            self.content_area.controls = [
                self._build_blocking_triage_view(untriaged, holders, holder_map, my_holder_key)
            ]
            return

        top_banner: ft.Control | None = None
        if untriaged and is_dm:
            top_banner = self._build_blocking_triage_view(untriaged, holders, holder_map, my_holder_key)

        triaged_items = [it for it in all_items if it.get("triaged")]

        tab_btns: list[ft.Control] = []
        for h in holders:
            hkey = h["key"]
            is_sel = self.view_filter == hkey
            is_mine = hkey == my_holder_key and not is_dm
            h_count = sum(
                1 for it in triaged_items if self._get_effective_owner_key(it, holder_map) == hkey
            )
            lbl = f"{h['short_label']} ({h_count})" + (" ★" if is_mine else "")
            tab_btns.append(
                ft.Button(
                    content=lbl,
                    icon=ft.Icons.INVENTORY_2 if hkey == "stash" else ft.Icons.BACKPACK,
                    bgcolor="#3d7a47" if is_sel else BG_ELEVATED,
                    color="#ffffff" if is_sel else TEXT_MUTED,
                    on_click=lambda e, k=hkey: self._set_view_filter(k),
                )
            )
        tab_btns.append(
            ft.Button(
                content=f"All Inventories ({len(triaged_items)})",
                icon=ft.Icons.VIEW_LIST,
                bgcolor="#3d7a47" if self.view_filter == "all" else BG_ELEVATED,
                color="#ffffff" if self.view_filter == "all" else TEXT_MUTED,
                on_click=lambda e: self._set_view_filter("all"),
            )
        )

        search_field = ft.TextField(
            value=self.search_q,
            hint_text="Search items...",
            width=195,
            dense=True,
            prefix_icon=ft.Icons.SEARCH,
            on_change=lambda e: self._on_filter_change(q=e.control.value or ""),
        )
        tag_field = ft.TextField(
            value=self.tag_q,
            hint_text="Filter tag...",
            width=150,
            dense=True,
            prefix_icon=ft.Icons.TAG,
            on_change=lambda e: self._on_filter_change(t=e.control.value or ""),
        )

        active_items: list[dict] = []
        for it in triaged_items:
            eff_key = self._get_effective_owner_key(it, holder_map)
            if self.view_filter != "all" and eff_key != self.view_filter:
                continue
            active_items.append(it)

        holder_weight = sum(
            int(it.get("quantity") or 1) * float(it.get("weight_lb") or 0.0) for it in active_items
        )
        header_card = self._build_holder_header(holder_map, holder_weight, len(active_items))

        transfer_options = [ft.dropdown.Option(h["key"], h["label"]) for h in holders]
        if is_dm:
            transfer_options.append(ft.dropdown.Option("discard", "Discard / Delete"))

        item_cards: list[ft.Control] = []
        for it in active_items:
            if self.tag_q:
                tags = [x.strip().lower() for x in (it.get("tags") or "").split(",") if x.strip()]
                if not any(self.tag_q in x for x in tags):
                    continue
            if self.search_q:
                blob = f"{it.get('name', '')} {it.get('category', '')} {it.get('notes', '')} {it.get('tags', '')}".lower()
                if self.search_q not in blob:
                    continue

            eff_key = self._get_effective_owner_key(it, holder_map)
            h_info = holder_map.get(eff_key, holder_map["stash"])
            qty = int(it.get("quantity") or 1)
            wt = float(it.get("weight_lb") or 0.0)
            cat = it.get("category") or "Gear"
            cat_bg, cat_fg = CATEGORY_STYLES.get(cat, ("#262b30", "#cbd5e1"))
            is_eq = bool(it.get("equipped"))

            pills: list[ft.Control] = [
                stat_pill(f"x{qty}", bgcolor="#213825", text_color="#84c48d"),
                stat_pill(cat, bgcolor=cat_bg, text_color=cat_fg),
                stat_pill(f"{qty * wt:.1f} lb"),
            ]
            if self.view_filter == "all":
                pills.append(stat_pill(h_info["short_label"]))
            if is_eq:
                pills.append(stat_pill("EQUIPPED", bgcolor="#213825", text_color="#84c48d"))
            for tg in [x.strip() for x in (it.get("tags") or "").split(",") if x.strip()]:
                pills.append(stat_pill(f"#{tg}"))

            move_dd = ft.Dropdown(
                value=eff_key,
                width=165,
                dense=True,
                tooltip="Move item",
                options=transfer_options,
                on_change=lambda e, iid=it["id"]: self._transfer_item(iid, e.control.value or "stash", holder_map),
            )

            row_actions: list[ft.Control] = []
            if eff_key != "stash":
                row_actions.append(
                    ft.IconButton(
                        icon=ft.Icons.SHIELD if is_eq else ft.Icons.SHIELD_OUTLINED,
                        icon_color="#84c48d" if is_eq else TEXT_MUTED,
                        tooltip="Toggle Equipped",
                        on_click=lambda e, iid=it["id"], eq=int(is_eq): self._toggle_equipped(iid, eq),
                    )
                )
            row_actions.extend(
                [
                    move_dd,
                    ft.IconButton(
                        icon=ft.Icons.REMOVE,
                        tooltip="Decrease quantity",
                        on_click=lambda e, iid=it["id"]: self._adjust_qty(iid, -1),
                    ),
                    ft.IconButton(
                        icon=ft.Icons.ADD,
                        tooltip="Increase quantity",
                        on_click=lambda e, iid=it["id"]: self._adjust_qty(iid, 1),
                    ),
                    ft.IconButton(
                        icon=ft.Icons.DELETE_OUTLINE,
                        tooltip="Delete item",
                        on_click=lambda e, iid=it["id"]: self._delete_item(iid),
                    ),
                ]
            )

            item_cards.append(
                ft.Container(
                    bgcolor="#1e2b21" if is_eq else BG_ELEVATED,
                    border=ft.Border.all(1, "#3d7a47" if is_eq else BORDER_SUBTLE),
                    border_radius=8,
                    padding=10,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        wrap=True,
                        spacing=10,
                        controls=[
                            ft.Column(
                                spacing=4,
                                controls=[
                                    ft.Text(it["name"], size=14, weight=ft.FontWeight.BOLD),
                                    ft.Row(spacing=6, wrap=True, controls=pills),
                                    ft.Text(it.get("notes") or "", size=12, color=TEXT_MUTED)
                                    if it.get("notes")
                                    else ft.Container(),
                                ],
                            ),
                            ft.Row(spacing=4, wrap=True, controls=row_actions),
                        ],
                    ),
                )
            )

        left_card = styled_card(
            expand=True,
            padding=14,
            content=ft.Column(
                expand=True,
                spacing=10,
                controls=[
                    header_card,
                    ft.Column(
                        expand=True,
                        spacing=8,
                        scroll=ft.ScrollMode.AUTO,
                        controls=item_cards
                        if item_cards
                        else [
                            ft.Container(
                                padding=24,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Text("No items in this view.", size=13, color=TEXT_MUTED, italic=True),
                            )
                        ],
                    ),
                ],
            ),
        )

        side_card = self._build_side_form(holders, my_holder_key)
        split_row = ft.Row(
            expand=True,
            spacing=14,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[ft.Container(content=left_card, expand=True), side_card],
        )

        new_controls: list[ft.Control] = []
        if top_banner:
            new_controls.append(top_banner)
        new_controls.extend(
            [
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    spacing=10,
                    controls=[
                        ft.Row(spacing=6, wrap=True, controls=tab_btns),
                        ft.Row(spacing=8, wrap=True, controls=[search_field, tag_field]),
                    ],
                ),
                split_row,
            ]
        )
        self.content_area.controls = new_controls

    def _build_blocking_triage_view(
        self,
        untriaged: list[dict],
        holders: list[dict],
        holder_map: dict[str, dict],
        my_holder_key: str,
    ) -> ft.Container:
        is_dm = self.user["role"] == "dm"
        voter_id_str = str(self.user["id"])
        user_name_lookup = {str(self.user["id"]): self.user.get("username", "Player")}
        for p in self._fetch_users():
            user_name_lookup[str(p["id"])] = p["username"]

        loot_rows: list[ft.Control] = []
        for loot in untriaged:
            try:
                votes = json.loads(loot.get("votes_json") or "{}")
                if not isinstance(votes, dict):
                    votes = {}
            except Exception:
                votes = {}

            my_vote = votes.get(voter_id_str)

            tally: dict[str, list[str]] = {}
            for uid_s, t_key in votes.items():
                tally.setdefault(t_key, []).append(user_name_lookup.get(uid_s, f"User {uid_s}"))

            vote_pills: list[ft.Control] = []
            for t_key, voters in tally.items():
                t_label = holder_map[t_key]["short_label"] if t_key in holder_map else t_key
                vote_pills.append(
                    stat_pill(
                        f"Vote → {t_label}: {len(voters)} ({', '.join(voters)})",
                        bgcolor="#213825",
                        text_color="#84c48d",
                    )
                )
            if not vote_pills:
                vote_pills.append(stat_pill("No votes cast yet"))

            vote_btns: list[ft.Control] = []
            if not is_dm and my_holder_key != "stash":
                is_claiming_self = my_vote == my_holder_key
                vote_btns.append(
                    ft.Button(
                        content="Claiming for Me ✓" if is_claiming_self else "Claim for Me",
                        icon=ft.Icons.PERSON_ADD,
                        bgcolor="#3d7a47" if is_claiming_self else BG_ELEVATED,
                        color="#ffffff" if is_claiming_self else "#84c48d",
                        on_click=lambda e, iid=loot["id"], mk=my_holder_key: self._cast_vote(iid, mk),
                    )
                )

            for h in holders:
                hkey = h["key"]
                voted_this = my_vote == hkey
                vote_btns.append(
                    ft.OutlinedButton(
                        content=f"{'✓ ' if voted_this else ''}Vote {h['short_label']}",
                        on_click=lambda e, iid=loot["id"], tk=hkey: self._cast_vote(iid, tk),
                    )
                )

            dm_controls: list[ft.Control] = []
            if is_dm:
                top_target = (
                    max(tally.items(), key=lambda kv: len(kv[1]))[0]
                    if tally
                    else (my_holder_key if my_holder_key in holder_map else "stash")
                )
                finalize_opts = [ft.dropdown.Option(h["key"], f"Award to: {h['label']}") for h in holders] + [
                    ft.dropdown.Option("discard", "Discard / Salvage")
                ]
                finalize_dd = ft.Dropdown(value=top_target, width=220, dense=True, options=finalize_opts)
                dm_controls.extend(
                    [
                        finalize_dd,
                        ft.Button(
                            content="Finalize & Distribute",
                            icon=ft.Icons.GAVEL,
                            on_click=lambda e, iid=loot["id"], dd=finalize_dd: self._finalize_triage_item(
                                iid, dd.value or "stash", holder_map
                            ),
                        ),
                    ]
                )

            loot_rows.append(
                ft.Container(
                    bgcolor=BG_ELEVATED,
                    border=ft.Border.all(1, "#e09f3e"),
                    border_radius=8,
                    padding=12,
                    content=ft.Column(
                        spacing=8,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                wrap=True,
                                controls=[
                                    ft.Column(
                                        spacing=2,
                                        controls=[
                                            ft.Text(
                                                f"{loot['name']}  (x{loot['quantity']})",
                                                size=15,
                                                weight=ft.FontWeight.BOLD,
                                            ),
                                            ft.Text(
                                                f"{loot.get('category', 'Gear')} • {loot.get('weight_lb', 0)} lb • {loot.get('notes') or 'Dropped loot'}",
                                                size=12,
                                                color=TEXT_MUTED,
                                            ),
                                        ],
                                    ),
                                    ft.Row(spacing=6, wrap=True, controls=vote_pills),
                                ],
                            ),
                            ft.Row(spacing=6, wrap=True, controls=vote_btns),
                            ft.Row(spacing=8, wrap=True, controls=dm_controls) if dm_controls else ft.Container(),
                        ],
                    ),
                )
            )

        return ft.Container(
            expand=not is_dm,
            bgcolor="#2a1f12",
            border=ft.Border.all(2, "#e09f3e"),
            border_radius=12,
            padding=18,
            content=ft.Column(
                expand=not is_dm,
                scroll=ft.ScrollMode.AUTO,
                spacing=12,
                controls=[
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.Icon(ft.Icons.LOCK_CLOCK, size=28, color="#ffcc80"),
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text(
                                        f"MANDATORY LOOT TRIAGE IN PROGRESS ({len(untriaged)} item(s))",
                                        size=18,
                                        weight=ft.FontWeight.BOLD,
                                        color="#ffcc80",
                                    ),
                                    ft.Text(
                                        "Inventories are locked while loot triage is active. Claim items for yourself and vote on distribution—the DM will finalize assignments."
                                        if not is_dm
                                        else "Players are locked to triage and voting. Review votes and finalize distribution for each item.",
                                        size=12,
                                        color="#e8c38a",
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Column(spacing=10, controls=loot_rows),
                ],
            ),
        )

    def _build_holder_header(self, holder_map: dict[str, dict], total_weight: float, stack_count: int) -> ft.Container:
        if self.view_filter == "all":
            return ft.Container(
                bgcolor=BG_CANVAS,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=8,
                padding=12,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    controls=[
                        ft.Column(
                            spacing=2,
                            controls=[
                                ft.Text("All Party Inventories & Stash", size=16, weight=ft.FontWeight.BOLD),
                                ft.Text("Combined items across all players, characters, and Party Stash.", size=12, color=TEXT_MUTED),
                            ],
                        ),
                        ft.Row(
                            spacing=8,
                            controls=[
                                stat_pill(f"{stack_count} item stacks"),
                                stat_pill(f"Total Weight: {total_weight:.1f} lb"),
                            ],
                        ),
                    ],
                ),
            )

        h = holder_map.get(self.view_filter or "stash", holder_map["stash"])
        holder_key = h["key"]
        capacity = float(h.get("capacity") or 150.0)
        purse = self._get_purse(holder_key)
        ratio = min(1.0, total_weight / max(1.0, capacity))
        over_limit = total_weight > capacity
        bar_color = "#f28b82" if over_limit else ("#ffcc80" if ratio > 0.75 else "#68b573")

        def coin_widget(label: str, key: str, val: int, color: str) -> ft.Container:
            return ft.Container(
                bgcolor=BG_ELEVATED,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=6,
                padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                content=ft.Row(
                    spacing=4,
                    controls=[
                        ft.Text(f"{val} {label}", size=12, weight=ft.FontWeight.BOLD, color=color),
                        ft.IconButton(
                            icon=ft.Icons.REMOVE,
                            icon_size=14,
                            tooltip=f"-1 {label}",
                            on_click=lambda e, hk=holder_key, k=key: self._update_purse(hk, k, -1),
                        ),
                        ft.IconButton(
                            icon=ft.Icons.ADD,
                            icon_size=14,
                            tooltip=f"+1 {label}",
                            on_click=lambda e, hk=holder_key, k=key: self._update_purse(hk, k, 1),
                        ),
                        ft.IconButton(
                            icon=ft.Icons.ADD_CIRCLE_OUTLINE,
                            icon_size=14,
                            tooltip=f"+10 {label}",
                            on_click=lambda e, hk=holder_key, k=key: self._update_purse(hk, k, 10),
                        ),
                    ],
                ),
            )

        return ft.Container(
            bgcolor=BG_CANVAS,
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=8,
            padding=12,
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        wrap=True,
                        controls=[
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text(h["label"], size=16, weight=ft.FontWeight.BOLD),
                                    ft.Text(h["subtitle"], size=12, color=TEXT_MUTED),
                                ],
                            ),
                            ft.Row(
                                spacing=6,
                                wrap=True,
                                controls=[
                                    coin_widget("GP", "gp", purse["gp"], "#ffd54f"),
                                    coin_widget("SP", "sp", purse["sp"], "#e0e0e0"),
                                    coin_widget("CP", "cp", purse["cp"], "#d79b70"),
                                ],
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.Text(
                                f"Weight: {total_weight:.1f} / {capacity:.0f} lb"
                                + (" (ENCUMBERED)" if over_limit else ""),
                                size=12,
                                color=bar_color,
                                weight=ft.FontWeight.BOLD,
                            ),
                            ft.Container(
                                expand=True,
                                content=ft.ProgressBar(value=ratio, color=bar_color, bgcolor=BG_ELEVATED, height=6),
                            ),
                        ],
                    ),
                ],
            ),
        )

    def _build_side_form(self, holders: list[dict], my_holder_key: str) -> ft.Container:
        is_dm = self.user["role"] == "dm"
        name_tf = ft.TextField(label="Item Name", dense=True)
        cat_dd = ft.Dropdown(
            label="Category",
            value="Gear",
            dense=True,
            options=[ft.dropdown.Option(k, k) for k in CATEGORY_STYLES.keys()],
        )
        qty_tf = ft.TextField(label="Quantity", value="1", dense=True)
        wt_tf = ft.TextField(label="Weight each (lb)", value="1.0", dense=True)

        default_dest = "stash" if is_dm else my_holder_key
        if self.view_filter and self.view_filter != "all":
            default_dest = self.view_filter

        dest_dd = ft.Dropdown(
            label="Target Inventory",
            value=default_dest,
            dense=True,
            options=[ft.dropdown.Option(h["key"], h["label"]) for h in holders],
        )
        tags_tf = ft.TextField(label="Tags (comma-separated)", hint_text="e.g. magic, potion, light", dense=True)
        notes_tf = ft.TextField(label="Notes / Properties", multiline=True, min_lines=2, max_lines=4)
        require_triage_cb = ft.Checkbox(label="Start Mandatory Loot Triage (Lock & Vote)", value=is_dm)
        err_lbl = ft.Text("", size=12, color="#d9534f")

        def submit_item(e):
            iname = (name_tf.value or "").strip()
            if not iname:
                err_lbl.value = "Item name is required."
                self.app_page.update()
                return
            try:
                qty_val = max(1, int((qty_tf.value or "1").strip()))
            except ValueError:
                qty_val = 1
            try:
                wt_val = max(0.0, float((wt_tf.value or "0").strip()))
            except ValueError:
                wt_val = 0.0

            dest_key = dest_dd.value or ("stash" if is_dm else my_holder_key)
            h_map = {h["key"]: h for h in holders}
            h_info = h_map.get(dest_key, h_map["stash"])
            is_stash = 1 if h_info["key"] == "stash" else 0
            owner_char_id = h_info.get("owner_char_id")
            triaged_val = 0 if (is_dm and require_triage_cb.value) else 1
            tags_clean = ", ".join(x.strip() for x in (tags_tf.value or "").split(",") if x.strip())

            if triaged_val == 0:
                owner_type_val = "unassigned_loot"
            elif is_stash:
                owner_type_val = "bag_of_holding"
            else:
                owner_type_val = "character"

            with get_conn() as conn:
                inv_cols = {r["name"] for r in conn.execute("PRAGMA table_info(inventory_items)").fetchall()}
                if "owner_type" in inv_cols:
                    conn.execute(
                        """
                        INSERT INTO inventory_items
                            (name, category, quantity, weight_lb, owner_key, owner_char_id, is_stash, owner_type, triaged, equipped, votes_json, tags, notes)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '{}', ?, ?)
                        """,
                        (
                            iname,
                            cat_dd.value or "Gear",
                            qty_val,
                            wt_val,
                            h_info["key"],
                            owner_char_id,
                            is_stash,
                            owner_type_val,
                            triaged_val,
                            tags_clean,
                            (notes_tf.value or "").strip(),
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO inventory_items
                            (name, category, quantity, weight_lb, owner_key, owner_char_id, is_stash, triaged, equipped, votes_json, tags, notes)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, '{}', ?, ?)
                        """,
                        (
                            iname,
                            cat_dd.value or "Gear",
                            qty_val,
                            wt_val,
                            h_info["key"],
                            owner_char_id,
                            is_stash,
                            triaged_val,
                            tags_clean,
                            (notes_tf.value or "").strip(),
                        ),
                    )

            self.broadcast({"topic": "inventory_updated"})

        form_controls: list[ft.Control] = [
            ft.Text("Drop Loot / Add Item" if is_dm else "Add Personal Gear", size=16, weight=ft.FontWeight.BOLD),
            name_tf,
            cat_dd,
            ft.Row(spacing=8, controls=[ft.Container(content=qty_tf, expand=True), ft.Container(content=wt_tf, expand=True)]),
            dest_dd,
            tags_tf,
            notes_tf,
        ]
        if is_dm:
            form_controls.append(require_triage_cb)
        form_controls.extend(
            [
                err_lbl,
                ft.Button(
                    content="Drop Loot" if is_dm else "Add to Pack",
                    icon=ft.Icons.ADD_BOX,
                    on_click=submit_item,
                ),
            ]
        )

        return styled_card(
            width=360,
            padding=16,
            content=ft.Column(spacing=10, controls=form_controls),
        )