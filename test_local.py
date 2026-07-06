#!/usr/bin/env python3
"""Test local du serveur risques_territoire_mcp — API publiques reelles."""
import asyncio
import json
import server
from server import LocationInput, CatnatInput, IcpeInput


async def main() -> None:
    tools = await server.mcp.list_tools()
    print("Outils enregistres :", [t.name for t in tools])
    assert len(tools) == 4, f"attendu 4 outils, obtenu {len(tools)}"

    out = await server.assess_risks(LocationInput(
        location="Bordeaux", response_format="json"))
    d = json.loads(out)
    print(f"[assess_risks] {d.get('commune')} ({d.get('code_insee')}) -> "
          f"{len(d.get('risks', []))} risques : {d.get('risks')[:3]}")
    assert d.get("code_insee")

    out = await server.natural_disasters(CatnatInput(
        location="Nimes", limit=3, response_format="json"))
    d = json.loads(out)
    print(f"[natural_disasters] total={d.get('total')} ; ex: "
          f"{(d.get('disasters') or [{}])[0].get('risque')}")
    assert d.get("total", 0) >= 1

    out = await server.flood_zones(LocationInput(
        location="Paris", response_format="json"))
    d = json.loads(out)
    print(f"[flood_zones] {len(d.get('zones', []))} zone(s) : "
          f"{[z.get('libelle') for z in d.get('zones', [])][:2]}")

    out = await server.industrial_sites(IcpeInput(
        location="Lyon", radius_m=2000, limit=3, response_format="json"))
    d = json.loads(out)
    print(f"[industrial_sites] total={d.get('total')} ; ex: "
          f"{(d.get('sites') or [{}])[0].get('nom')}")
    assert d.get("total", 0) >= 1

    print("\nTOUS LES TESTS PASSENT (API reelles).")


if __name__ == "__main__":
    main() if False else asyncio.run(main())
