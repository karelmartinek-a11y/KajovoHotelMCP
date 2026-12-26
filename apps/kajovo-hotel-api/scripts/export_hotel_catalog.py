"""Generate the operator reference from the registered SDK tools, without credentials or network."""

import asyncio
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from app.api.hotel_mcp import HotelMCP

GROUPS = {
    "hotel": "Přehled, jazyk a účtenky",
    "housekeeping": "Pokoje a úklid",
    "breakfast": "Snídaně",
    "lost": "Ztráty a nálezy",
    "issue": "Závady",
    "inventory": "Sklady a objednávky",
    "reception": "KájovoRecepce",
}


async def render() -> str:
    def offline():
        raise AssertionError("Catalog generation cannot open a database")

    # Unfiltered SDK declarations for documentation only. Runtime filters by principal.
    tools = await FastMCP.list_tools(HotelMCP(offline).server)
    lines = [
        "# Přehled nástrojů KájovoHotelu",
        "",
        f"Celkem {len(tools)} definic napříč profily. Připojení nabízí jen nástroje ve svém rozsahu. "
        "Pravidla přístupu a ověření výsledků popisuje [kontrakt MCP](CML_HOTEL_MCP.md).",
        "",
        "Uvedené parametry jsou povinné na první úrovni. Úplná vnořená pole a volby poskytuje "
        "`tools/list` v aktuální relaci. Datum má tvar `YYYY-MM-DD`. Každý nový zápis má vlastní UUIDv4. "
        "Při ztrátě odpovědi čti původní účtenku.",
        "",
    ]
    seen = set()
    for prefix, section in GROUPS.items():
        lines.extend(
            [
                f"## {section}",
                "",
                "| Nástroj | Režim | Povinné vstupy | Použití |",
                "|---|---|---|---|",
            ]
        )
        for tool in sorted(tools, key=lambda t: (not t.annotations.readOnlyHint, t.name)):
            if not tool.name.startswith(prefix + "_"):
                continue
            seen.add(tool.name)
            args = ", ".join(f"`{key}`" for key in tool.inputSchema.get("required", [])) or "—"
            action = "čtení" if tool.annotations.readOnlyHint else "zápis"
            assert tool.description
            lines.append(f"| `{tool.name}` | {action} | {args} | {tool.description} |")
        lines.append("")
    assert len(seen) == len(tools)
    return "\n".join(lines)


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[3] / "docs" / "HOTEL_NASTROJE.md"
    target.write_text(asyncio.run(render()), encoding="utf-8")
