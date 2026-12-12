import flet as ft

# Slate & Moss / Obsidian palette
BG_CANVAS = "#0f1412"
BG_ELEVATED = "#18211c"
BG_CARD = "#141c18"
BG_SURFACE = BG_CARD
BORDER_SUBTLE = "#28362e"

TEXT_PRIMARY = "#e6ece8"
TEXT_MUTED = "#94a39a"

ACCENT_MOSS = "#4f8f59"
ACCENT_MOSS_BRIGHT = "#68b573"
ACCENT_MOSS_SOFT = "#213825"
ACCENT_SLATE = "#3b5249"
ACCENT_AMBER = "#e09f3e"
ACCENT_DANGER = "#d9534f"


def apply_theme(page: ft.Page) -> None:
    """Apply Slate & Moss / obsidian styling to the Flet page."""
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = BG_CANVAS
    page.padding = 0
    page.window.icon = "assets/icon.svg"

    page.theme = ft.Theme(
        color_scheme_seed=ACCENT_MOSS,
        use_material3=True,
    )
    page.dark_theme = ft.Theme(
        color_scheme=ft.ColorScheme(
            primary=ACCENT_MOSS_BRIGHT,
            on_primary="#0b140d",
            primary_container=ACCENT_MOSS_SOFT,
            on_primary_container="#b7e0bc",
            secondary=ACCENT_SLATE,
            on_secondary="#e6ece8",
            surface=BG_CARD,
            on_surface=TEXT_PRIMARY,
            surface_container_low=BG_CARD,
            surface_container=BG_ELEVATED,
            surface_container_high=BG_ELEVATED,
            surface_container_highest=ACCENT_SLATE,
            on_surface_variant=TEXT_MUTED,
            outline=BORDER_SUBTLE,
            error=ACCENT_DANGER,
            on_error="#ffffff",
        ),
        use_material3=True,
    )


def stat_pill(
    text: str,
    bgcolor: str = BG_ELEVATED,
    text_color: str = TEXT_MUTED,
    border_color: str = BORDER_SUBTLE,
) -> ft.Container:
    """Compact badge/pill for stats, tags, roles, and statuses."""
    return ft.Container(
        bgcolor=bgcolor,
        border=ft.Border.all(1, border_color),
        border_radius=999,
        padding=ft.Padding.symmetric(horizontal=10, vertical=3),
        content=ft.Text(
            text,
            size=11,
            weight=ft.FontWeight.W_600,
            color=text_color,
        ),
    )


def styled_card(
    content: ft.Control,
    padding: int = 14,
    expand: bool | int = False,
    width: float | None = None,
    height: float | None = None,
    bgcolor: str = BG_CARD,
    border_color: str = BORDER_SUBTLE,
) -> ft.Container:
    """Standard Slate & Moss card container."""
    return ft.Container(
        content=content,
        padding=padding,
        expand=expand,
        width=width,
        height=height,
        bgcolor=bgcolor,
        border=ft.Border.all(1, border_color),
        border_radius=10,
    )