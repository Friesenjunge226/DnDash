import random
import re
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


def _ensure_dice_schema() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dice_rolls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                roller_username TEXT NOT NULL,
                roller_role TEXT NOT NULL DEFAULT 'player',
                label TEXT NOT NULL DEFAULT '',
                formula TEXT NOT NULL,
                breakdown TEXT NOT NULL,
                total INTEGER NOT NULL,
                is_secret INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


_DICE_TOKEN_RE = re.compile(r"^([+-])?\s*(\d*)d(\d+)(?:(kh|kl)(\d+))?$", re.IGNORECASE)
_FLAT_TOKEN_RE = re.compile(r"^([+-])\s*(\d+)$")


def roll_expression(expr: str) -> tuple[int, str, str]:
    """
    Parses expressions like '1d20+5', '2d6+3-1', '4d6kh3', '2d20kl1', or '1d8'.
    Returns (total, normalized_formula, breakdown_str).
    """
    cleaned = (expr or "").strip().replace(" ", "")
    if not cleaned:
        raise ValueError("Empty dice expression.")
    if cleaned[0] not in ("+", "-"):
        cleaned = "+" + cleaned

    tokens = re.findall(r"[+-][^+-]+", cleaned)
    if not tokens:
        raise ValueError("Invalid dice expression.")

    total = 0
    parts_desc: list[str] = []
    norm_parts: list[str] = []

    for tok in tokens:
        sign = -1 if tok.startswith("-") else 1
        body = tok[1:]

        dm = _DICE_TOKEN_RE.match(tok)
        fm = _FLAT_TOKEN_RE.match(tok)

        if dm:
            count = int(dm.group(2)) if dm.group(2) else 1
            sides = int(dm.group(3))
            keep_mode = (dm.group(4) or "").lower()
            keep_n = int(dm.group(5)) if dm.group(5) else 0

            if count < 1 or count > 100 or sides < 2 or sides > 1000:
                raise ValueError("Dice count must be 1..100 and sides 2..1000.")

            rolls = [random.randint(1, sides) for _ in range(count)]
            if keep_mode == "kh" and keep_n > 0:
                sorted_r = sorted(rolls, reverse=True)
                kept = sorted_r[: min(keep_n, len(sorted_r))]
                sub_sum = sum(kept)
                desc_rolls = f"{rolls} -> kept {kept}"
                keep_suffix = f"kh{keep_n}"
            elif keep_mode == "kl" and keep_n > 0:
                sorted_r = sorted(rolls)
                kept = sorted_r[: min(keep_n, len(sorted_r))]
                sub_sum = sum(kept)
                desc_rolls = f"{rolls} -> kept {kept}"
                keep_suffix = f"kl{keep_n}"
            else:
                sub_sum = sum(rolls)
                desc_rolls = f"{rolls}"
                keep_suffix = ""

            signed_val = sign * sub_sum
            total += signed_val
            prefix = "-" if sign < 0 else ("+" if norm_parts else "")
            norm_parts.append(f"{prefix}{count}d{sides}{keep_suffix}")
            parts_desc.append(f"{'-' if sign < 0 else '+'}{desc_rolls}")

        elif fm:
            val = int(fm.group(2))
            signed_val = sign * val
            total += signed_val
            prefix = "-" if sign < 0 else ("+" if norm_parts else "")
            norm_parts.append(f"{prefix}{val}")
            parts_desc.append(f"{'-' if sign < 0 else '+'}{val}")
        else:
            raise ValueError(f"Unsupported token: {tok}")

    formula_out = "".join(norm_parts)
    breakdown_out = " ".join(parts_desc).lstrip("+").strip()
    return total, formula_out, breakdown_out


class DiceTrayModule(ft.Column):
    def __init__(self, page: ft.Page, current_user: dict, broadcast_fn):
        super().__init__(expand=True, spacing=12)
        self.app_page = page
        self.user = current_user
        self.broadcast = broadcast_fn
        _ensure_dice_schema()

        self.adv_mode = "normal"  # "normal", "adv", "dis"
        self.mod_value = 0
        self.err_lbl = ft.Text("", size=12, color="#d9534f")

        self.mode_bar = ft.Row(spacing=6, wrap=True)
        self.mod_tf = ft.TextField(
            label="Modifier (+/-)",
            value="0",
            width=130,
            dense=True,
            on_change=self._on_mod_change,
        )
        self.label_tf = ft.TextField(
            label="Roll Label (optional)",
            hint_text="e.g. Perception, Attack, Save",
            width=220,
            dense=True,
        )
        self.custom_tf = ft.TextField(
            label="Custom Formula",
            hint_text="e.g. 2d6+4 or 4d6kh3",
            width=200,
            dense=True,
            on_submit=lambda e: self._submit_custom(),
        )
        self.secret_cb = ft.Checkbox(label="DM Secret Roll", value=False)
        self.latest_banner = ft.Container()
        self.history_col = ft.Column(expand=True, spacing=8, scroll=ft.ScrollMode.AUTO)

        dice_buttons = ft.Row(
            spacing=8,
            wrap=True,
            controls=[
                self._die_btn(sides) for sides in (4, 6, 8, 10, 12, 20, 100)
            ]
            + [
                ft.Button(
                    content="Roll Custom",
                    icon=ft.Icons.CASINO,
                    on_click=lambda e: self._submit_custom(),
                )
            ],
        )

        controls_card = styled_card(
            padding=16,
            content=ft.Column(
                spacing=12,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        wrap=True,
                        controls=[
                            ft.Text("Dice Roller", size=17, weight=ft.FontWeight.BOLD),
                            self.mode_bar,
                        ],
                    ),
                    dice_buttons,
                    ft.Row(
                        spacing=10,
                        wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            self.mod_tf,
                            self.label_tf,
                            self.custom_tf,
                            self.secret_cb if self.user["role"] == "dm" else ft.Container(),
                        ],
                    ),
                    self.err_lbl,
                    self.latest_banner,
                ],
            ),
        )

        history_card = styled_card(
            expand=True,
            padding=14,
            content=ft.Column(
                expand=True,
                spacing=10,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Live Table Roll Log", size=15, weight=ft.FontWeight.BOLD),
                            ft.OutlinedButton(
                                content="Clear Log",
                                icon=ft.Icons.DELETE_SWEEP,
                                on_click=self._clear_log,
                            )
                            if self.user["role"] == "dm"
                            else ft.Container(),
                        ],
                    ),
                    self.history_col,
                ],
            ),
        )

        self.controls = [controls_card, history_card]
        self.refresh()

    def _on_mod_change(self, e):
        raw = (e.control.value or "0").strip()
        try:
            self.mod_value = int(raw)
            self.err_lbl.value = ""
        except ValueError:
            self.mod_value = 0
        self.app_page.update()

    def _set_mode(self, mode: str):
        self.adv_mode = mode
        self.refresh()
        self.app_page.update()

    def _die_btn(self, sides: int) -> ft.Button:
        return ft.Button(
            content=f"d{sides}",
            bgcolor=BG_ELEVATED,
            color="#84c48d" if sides == 20 else "#e6efe8",
            on_click=lambda e, s=sides: self._roll_standard(s),
        )

    def _format_mod(self, mod: int) -> str:
        if mod > 0:
            return f"+{mod}"
        if mod < 0:
            return str(mod)
        return ""

    def _roll_standard(self, sides: int):
        mod = self.mod_value
        mod_str = self._format_mod(mod)
        if sides == 20 and self.adv_mode in ("adv", "dis"):
            keep_tag = "kh1" if self.adv_mode == "adv" else "kl1"
            expr = f"2d20{keep_tag}{mod_str}"
        else:
            expr = f"1d{sides}{mod_str}"
        self._execute_and_record(expr, (self.label_tf.value or "").strip() or f"d{sides} Roll")

    def _submit_custom(self):
        raw_expr = (self.custom_tf.value or "").strip()
        if not raw_expr:
            self.err_lbl.value = "Enter a dice expression like 2d6+4."
            self.app_page.update()
            return
        self._execute_and_record(raw_expr, (self.label_tf.value or "").strip() or "Custom Roll")

    def _execute_and_record(self, expr: str, label: str):
        try:
            total, formula, breakdown = roll_expression(expr)
        except ValueError as exc:
            self.err_lbl.value = str(exc)
            self.app_page.update()
            return

        self.err_lbl.value = ""
        is_secret = 1 if (self.user["role"] == "dm" and self.secret_cb.value) else 0

        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO dice_rolls (roller_username, roller_role, label, formula, breakdown, total, is_secret)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.user.get("username") or "Adventurer",
                    self.user.get("role") or "player",
                    label,
                    formula,
                    breakdown,
                    total,
                    is_secret,
                ),
            )

        self.broadcast({"topic": "dice_updated"})

    def _clear_log(self, e):
        if self.user["role"] != "dm":
            return
        with get_conn() as conn:
            conn.execute("DELETE FROM dice_rolls")
        self.broadcast({"topic": "dice_updated"})

    def _fetch_rolls(self) -> list[dict]:
        is_dm = self.user["role"] == "dm"
        with get_conn() as conn:
            if is_dm:
                rows = conn.execute("SELECT * FROM dice_rolls ORDER BY id DESC LIMIT 60").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM dice_rolls WHERE is_secret = 0 ORDER BY id DESC LIMIT 60"
                ).fetchall()
            return [dict(r) for r in rows]

    def refresh(self):
        self.mode_bar.controls = [
            ft.Button(
                content="Normal",
                bgcolor="#3d7a47" if self.adv_mode == "normal" else BG_ELEVATED,
                color="#ffffff" if self.adv_mode == "normal" else TEXT_MUTED,
                on_click=lambda e: self._set_mode("normal"),
            ),
            ft.Button(
                content="Advantage (2d20kh1)",
                bgcolor="#3d7a47" if self.adv_mode == "adv" else BG_ELEVATED,
                color="#ffffff" if self.adv_mode == "adv" else TEXT_MUTED,
                on_click=lambda e: self._set_mode("adv"),
            ),
            ft.Button(
                content="Disadvantage (2d20kl1)",
                bgcolor="#3d7a47" if self.adv_mode == "dis" else BG_ELEVATED,
                color="#ffffff" if self.adv_mode == "dis" else TEXT_MUTED,
                on_click=lambda e: self._set_mode("dis"),
            ),
        ]

        rolls = self._fetch_rolls()
        if rolls:
            top = rolls[0]
            self.latest_banner.content = ft.Container(
                bgcolor=BG_CANVAS,
                border=ft.Border.all(1, "#68b573"),
                border_radius=8,
                padding=12,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    controls=[
                        ft.Column(
                            spacing=2,
                            controls=[
                                ft.Text(
                                    f"Latest: {top['roller_username']} — {top['label']}",
                                    size=13,
                                    weight=ft.FontWeight.BOLD,
                                ),
                                ft.Text(
                                    f"{top['formula']}  →  {top['breakdown']}",
                                    size=12,
                                    color=TEXT_MUTED,
                                ),
                            ],
                        ),
                        ft.Text(
                            str(top["total"]),
                            size=26,
                            weight=ft.FontWeight.BOLD,
                            color="#84c48d",
                        ),
                    ],
                ),
            )
        else:
            self.latest_banner.content = ft.Container()

        cards: list[ft.Control] = []
        for r in rolls:
            pills: list[ft.Control] = [stat_pill(r["formula"])]
            if r.get("is_secret"):
                pills.append(stat_pill("SECRET DM", bgcolor="#36291a", text_color="#ffcc80"))

            cards.append(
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
                                    ft.Row(
                                        spacing=6,
                                        wrap=True,
                                        controls=[
                                            ft.Text(r["roller_username"], size=13, weight=ft.FontWeight.BOLD),
                                            ft.Text(f"• {r['label']}", size=12, color=TEXT_MUTED),
                                            *pills,
                                        ],
                                    ),
                                    ft.Text(f"Rolls: {r['breakdown']}", size=11, color=TEXT_MUTED),
                                ],
                            ),
                            ft.Text(
                                str(r["total"]),
                                size=20,
                                weight=ft.FontWeight.BOLD,
                                color="#84c48d",
                            ),
                        ],
                    ),
                )
            )

        self.history_col.controls = cards if cards else [
            ft.Text("No dice rolls yet. Click a die above to roll!", size=12, color=TEXT_MUTED, italic=True)
        ]