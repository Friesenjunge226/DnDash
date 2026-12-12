import json
import httpx
from core.database import get_conn

BASE_URL = "https://api.open5e.com/v2"

FALLBACK_CLASSES = [
    "Barbarian", "Bard", "Cleric", "Druid", "Fighter", "Monk",
    "Paladin", "Ranger", "Rogue", "Sorcerer", "Warlock", "Wizard",
]

FALLBACK_SPECIES_2024 = [
    "Human", "Elf", "Dwarf", "Halfling", "Gnome", "Dragonborn",
    "Goliath", "Orc", "Tiefling", "Aasimar",
]

FALLBACK_SPECIES_2014 = [
    "Human", "Elf", "Dwarf", "Halfling", "Gnome", "Dragonborn",
    "Half-Elf", "Half-Orc", "Tiefling",
]


async def fetch_srd_names(endpoint: str, ruleset: str) -> list[str]:
    doc_key = "srd-2024" if ruleset == "2024" else "srd-2014"
    cache_key = f"{endpoint}:{doc_key}"

    with get_conn() as conn:
        row = conn.execute(
            "SELECT payload_json FROM srd_cache WHERE cache_key = ?", (cache_key,)
        ).fetchone()
        if row:
            return json.loads(row["payload_json"])

    url = f"{BASE_URL}/{endpoint}/?document__key__in={doc_key}&fields=name&limit=100"
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            names = sorted({item["name"] for item in data.get("results", []) if item.get("name")})
            if names:
                with get_conn() as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO srd_cache (cache_key, payload_json) VALUES (?, ?)",
                        (cache_key, json.dumps(names)),
                    )
                return names
    except Exception:
        pass

    if endpoint == "classes":
        return FALLBACK_CLASSES
    return FALLBACK_SPECIES_2024 if ruleset == "2024" else FALLBACK_SPECIES_2014