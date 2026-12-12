import json
import urllib.error
import urllib.parse
import urllib.request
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

STARTER_SRD_ENTRIES: list[dict] = [
    {
        "slug": "fireball",
        "name": "Fireball",
        "category": "Spells",
        "meta": "3rd-level evocation • 150 ft • V, S, M",
        "summary": "A bright streak flashes from your pointing finger to a point you choose within range and then blossoms with a low roar into an explosion of flame.",
        "details": "Each creature in a 20-foot-radius sphere centered on that point must make a Dexterity saving throw. A target takes 8d6 fire damage on a failed save, or half as much damage on a successful one. Higher level: +1d6 fire damage per slot level above 3rd.",
    },
    {
        "slug": "shield",
        "name": "Shield",
        "category": "Spells",
        "meta": "1st-level abjuration • 1 Reaction • V, S",
        "summary": "An invisible barrier of magical force appears and protects you.",
        "details": "Until the start of your next turn, you have a +5 bonus to AC, including against the triggering attack, and you take no damage from magic missile.",
    },
    {
        "slug": "healing-word",
        "name": "Healing Word",
        "category": "Spells",
        "meta": "1st-level evocation • 1 Bonus Action • 60 ft • V",
        "summary": "A creature of your choice that you can see within range regains hit points.",
        "details": "Regains hit points equal to 1d4 + your spellcasting ability modifier. This spell has no effect on undead or constructs. Higher level: +1d4 per slot level above 1st.",
    },
    {
        "slug": "goblin",
        "name": "Goblin",
        "category": "Monsters",
        "meta": "Small humanoid (goblinoid), neutral evil • AC 15 • HP 7 (2d6)",
        "summary": "Nimble scavengers and ambushers that favor sneaky tactics and Nimble Escape.",
        "details": "Speed 30 ft. • STR 8 (-1), DEX 14 (+2), CON 10 (+0), INT 10 (+0), WIS 8 (-1), CHA 8 (-1). Scimitar: +4 to hit, 1d6+2 slashing. Shortbow: +4 to hit, 1d6+2 piercing. Nimble Escape: Disengage or Hide as a bonus action.",
    },
    {
        "slug": "owlbear",
        "name": "Owlbear",
        "category": "Monsters",
        "meta": "Large monstrosity, unaligned • AC 13 • HP 59 (7d10+21)",
        "summary": "Fierce territorial predators with the body of a bear and the head and talons of a giant owl.",
        "details": "Speed 40 ft., Darkvision 60 ft. • STR 20 (+5), DEX 12 (+1), CON 17 (+3), INT 3 (-4), WIS 12 (+1), CHA 7 (-2). Multiattack: Beak (+7, 1d10+5 piercing) and Claws (+7, 2d8+5 slashing). Keen Sight and Smell.",
    },
    {
        "slug": "grappled",
        "name": "Grappled",
        "category": "Conditions",
        "meta": "5e Condition",
        "summary": "A grappled creature's speed becomes 0, and it can't benefit from any bonus to its speed.",
        "details": "The condition ends if the grappler is incapacitated, or if an effect removes the grappled creature from the reach of the grappler or grappling effect.",
    },
    {
        "slug": "stunned",
        "name": "Stunned",
        "category": "Conditions",
        "meta": "5e Condition",
        "summary": "A stunned creature is incapacitated, can't move, and can speak only falteringly.",
        "details": "The creature automatically fails Strength and Dexterity saving throws. Attack rolls against the creature have advantage.",
    },
    {
        "slug": "longsword",
        "name": "Longsword",
        "category": "Equipment",
        "meta": "Martial melee weapon • 15 gp • 3 lb",
        "summary": "A versatile steel blade usable one-handed or two-handed.",
        "details": "1d8 slashing damage (one-handed) or 1d10 slashing damage (two-handed). Versatile property.",
    },
]

OPEN5E_ENDPOINTS: dict[str, str] = {
    "Spells": "https://api.open5e.com/v1/spells/?limit=25",
    "Monsters": "https://api.open5e.com/v1/monsters/?limit=25",
    "Equipment": "https://api.open5e.com/v1/weapons/?limit=25",
}


def _ensure_srd_schema() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS srd_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Spells',
                meta TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                details TEXT NOT NULL DEFAULT '',
                source_label TEXT NOT NULL DEFAULT 'SRD Local'
            )
            """
        )
        existing_count = conn.execute("SELECT COUNT(*) AS cnt FROM srd_entries").fetchone()["cnt"]
        if existing_count == 0:
            for item in STARTER_SRD_ENTRIES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO srd_entries (slug, name, category, meta, summary, details, source_label)
                    VALUES (?, ?, ?, ?, ?, ?, 'SRD Built-In')
                    """,
                    (
                        item["slug"],
                        item["name"],
                        item["category"],
                        item["meta"],
                        item["summary"],
                        item["details"],
                    ),
                )


class SrdRulebookModule(ft.Column):
    def __init__(self, page: ft.Page, current_user: dict, broadcast_fn):
        super().__init__(expand=True, spacing=12)
        self.app_page = page
        self.user = current_user
        self.broadcast = broadcast_fn
        _ensure_srd_schema()

        self.selected_category = "All"
        self.search_query = ""
        self.selected_id: int | None = None
        self.status_msg = ""

        self.category_row = ft.Row(spacing=6, wrap=True)
        self.list_col = ft.Column(expand=True, spacing=8, scroll=ft.ScrollMode.AUTO)
        self.detail_box = ft.Container(expand=True)
        self.status_lbl = ft.Text("", size=12, color="#84c48d")

        search_tf = ft.TextField(
            hint_text="Search SRD spells, monsters, rules...",
            width=260,
            dense=True,
            prefix_icon=ft.Icons.SEARCH,
            on_change=lambda e: self._on_search(e.control.value or ""),
        )

        sync_btn = ft.OutlinedButton(
            content="Sync Open5e",
            icon=ft.Icons.CLOUD_SYNC,
            on_click=self._sync_open5e,
        )

        top_bar = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            wrap=True,
            spacing=10,
            controls=[
                self.category_row,
                ft.Row(spacing=8, wrap=True, controls=[search_tf, sync_btn, self.status_lbl]),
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
                                ft.Text("SRD Index", size=15, weight=ft.FontWeight.BOLD),
                                self.list_col,
                            ],
                        ),
                    ),
                ),
                ft.Container(expand=4, content=self.detail_box),
            ],
        )

        self.controls = [top_bar, split_row]
        self.refresh()

    def _on_search(self, val: str):
        self.search_query = val.strip().lower()
        self.refresh()
        self.app_page.update()

    def _set_category(self, cat: str):
        self.selected_category = cat
        self.refresh()
        self.app_page.update()

    def _select_entry(self, entry_id: int):
        self.selected_id = entry_id
        self.refresh()
        self.app_page.update()

    def _sync_open5e(self, e):
        imported = 0
        errors: list[str] = []
        with get_conn() as conn:
            for cat_name, url in OPEN5E_ENDPOINTS.items():
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "SlateMoss5eDashboard/1.0"})
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        payload = json.loads(resp.read().decode("utf-8"))
                    results = payload.get("results") or []
                    for row in results[:15]:
                        raw_name = (row.get("name") or "").strip()
                        if not raw_name:
                            continue
                        slug = f"{cat_name.lower()}-{raw_name.lower().replace(' ', '-')}"
                        if cat_name == "Spells":
                            meta = f"{row.get('level', '')} • {row.get('school', '')} • {row.get('casting_time', '')}".strip(" •")
                            summary = (row.get("desc") or "")[:240]
                            details = row.get("desc") or summary
                        elif cat_name == "Monsters":
                            meta = f"{row.get('size', '')} {row.get('type', '')} • AC {row.get('armor_class', '?')} • HP {row.get('hit_points', '?')}".strip(" •")
                            summary = f"CR {row.get('challenge_rating', '?')} • Speed: {json.dumps(row.get('speed') or {})}"
                            details = (
                                f"AC: {row.get('armor_class', '?')} | HP: {row.get('hit_points', '?')} | CR: {row.get('challenge_rating', '?')}\n\n"
                                f"STR {row.get('strength', 10)} | DEX {row.get('dexterity', 10)} | CON {row.get('constitution', 10)} | "
                                f"INT {row.get('intelligence', 10)} | WIS {row.get('wisdom', 10)} | CHA {row.get('charisma', 10)}"
                            )
                        else:
                            meta = f"{row.get('category', 'Weapon')} • {row.get('cost', '')} • {row.get('weight', '')}".strip(" •")
                            summary = row.get("desc") or f"Damage: {row.get('damage_dice', '—')} {row.get('damage_type', '')}".strip()
                            details = f"Damage: {row.get('damage_dice', '—')} {row.get('damage_type', '')}\nProperties: {', '.join(row.get('properties') or []) or 'None'}"

                        conn.execute(
                            """
                            INSERT INTO srd_entries (slug, name, category, meta, summary, details, source_label)
                            VALUES (?, ?, ?, ?, ?, ?, 'Open5e')
                            ON CONFLICT(slug) DO UPDATE SET
                                name = excluded.name,
                                meta = excluded.meta,
                                summary = excluded.summary,
                                details = excluded.details,
                                source_label = 'Open5e'
                            """,
                            (slug, raw_name, cat_name, meta, summary, details),
                        )
                        imported += 1
                except (urllib.error.URLError, TimeoutError, ValueError) as exc:
                    errors.append(f"{cat_name}: {exc}")

        if imported:
            self.status_lbl.value = f"Synced {imported} entries from Open5e"
            self.status_lbl.color = "#84c48d"
        else:
            self.status_lbl.value = "Open5e offline/unreachable — using local SRD cache"
            self.status_lbl.color = "#ffcc80"
        self.refresh()
        self.app_page.update()

    def _fetch_entries(self) -> list[dict]:
        with get_conn() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM srd_entries ORDER BY name ASC").fetchall()]
        out: list[dict] = []
        for r in rows:
            if self.selected_category != "All" and r.get("category") != self.selected_category:
                continue
            if self.search_query:
                blob = f"{r.get('name', '')} {r.get('category', '')} {r.get('meta', '')} {r.get('summary', '')} {r.get('details', '')}".lower()
                if self.search_query not in blob:
                    continue
            out.append(r)
        return out

    def refresh(self):
        categories = ["All", "Spells", "Monsters", "Equipment", "Conditions"]
        self.category_row.controls = [
            ft.Button(
                content=cat,
                bgcolor="#3d7a47" if self.selected_category == cat else BG_ELEVATED,
                color="#ffffff" if self.selected_category == cat else TEXT_MUTED,
                on_click=lambda e, c=cat: self._set_category(c),
            )
            for cat in categories
        ]

        entries = self._fetch_entries()
        if self.selected_id is None or not any(x["id"] == self.selected_id for x in entries):
            self.selected_id = entries[0]["id"] if entries else None

        cards: list[ft.Control] = []
        for item in entries:
            is_sel = item["id"] == self.selected_id
            cards.append(
                ft.Container(
                    bgcolor="#213825" if is_sel else BG_ELEVATED,
                    border=ft.Border.all(1, "#68b573" if is_sel else BORDER_SUBTLE),
                    border_radius=8,
                    padding=10,
                    on_click=lambda e, eid=item["id"]: self._select_entry(eid),
                    content=ft.Column(
                        spacing=4,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(item["name"], size=13, weight=ft.FontWeight.BOLD, expand=True),
                                    stat_pill(item.get("category") or "SRD"),
                                ],
                            ),
                            ft.Text(item.get("meta") or "", size=11, color=TEXT_MUTED, max_lines=1),
                        ],
                    ),
                )
            )

        self.list_col.controls = cards if cards else [
            ft.Text("No SRD entries match your filter.", size=12, color=TEXT_MUTED, italic=True)
        ]

        selected = next((x for x in entries if x["id"] == self.selected_id), None)
        if not selected:
            self.detail_box.content = styled_card(
                expand=True,
                padding=24,
                content=ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.CENTER,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.AUTO_STORIES, size=40, color=TEXT_MUTED),
                        ft.Text("Select an SRD Entry", size=18, weight=ft.FontWeight.BOLD),
                        ft.Text("Search or choose a spell, monster, item, or condition on the left.", color=TEXT_MUTED),
                    ],
                ),
            )
        else:
            self.detail_box.content = styled_card(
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
                                ft.Text(selected["name"], size=22, weight=ft.FontWeight.BOLD),
                                ft.Row(
                                    spacing=6,
                                    controls=[
                                        stat_pill(selected.get("category") or "SRD", bgcolor="#213825", text_color="#84c48d"),
                                        stat_pill(selected.get("source_label") or "SRD"),
                                    ],
                                ),
                            ],
                        ),
                        ft.Text(selected.get("meta") or "", size=12, color=TEXT_MUTED),
                        ft.Divider(height=1, color=BORDER_SUBTLE),
                        ft.Container(
                            bgcolor=BG_CANVAS,
                            border=ft.Border.all(1, BORDER_SUBTLE),
                            border_radius=8,
                            padding=12,
                            content=ft.Text(selected.get("summary") or "", size=13, italic=True),
                        ),
                        ft.Markdown(selected.get("details") or "", selectable=True),
                    ],
                ),
            )