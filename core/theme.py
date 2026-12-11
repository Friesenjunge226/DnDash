import flet as ft

# GitHub Dark Default surface palette
BG_CANVAS = "#0d1117"      # Main app background
BG_SURFACE = "#161b22"     # Cards, panels, sidebar
BG_ELEVATED = "#21262d"    # Inputs, hover states, secondary buttons
BORDER_SUBTLE = "#30363d"  # 1px GitHub-style dividers/borders
TEXT_PRIMARY = "#e6edf3"
TEXT_MUTED = "#8b949e"

ACCENT_PRESETS = {
    "GitHub Green": "#238636",
    "Emerald Bright": "#3fb950",
    "GitHub Blue": "#1f6feb",
    "Arcane Purple": "#8957e5",
    "Crimson": "#da3633",
    "Amber Gold": "#d29922",
}


def build_theme(accent_hex: str = "#238636") -> ft.Theme:
    return ft.Theme(
        color_scheme_seed=accent_hex,
        color_scheme=ft.ColorScheme(
            brightness=ft.Brightness.DARK,
            primary=accent_hex,
            surface=BG_SURFACE,
            on_surface=TEXT_PRIMARY,
            outline=BORDER_SUBTLE,
        ),
        scaffold_bgcolor=BG_CANVAS,
        card_bgcolor=BG_SURFACE,
        divider_color=BORDER_SUBTLE,
    )


def styled_card(content: ft.Control, padding: int = 16, expand: bool = False) -> ft.Container:
    return ft.Container(
        content=content,
        bgcolor=BG_SURFACE,
        border=ft.Border.all(1, BORDER_SUBTLE),
        border_radius=8,
        padding=padding,
        expand=expand,
    )