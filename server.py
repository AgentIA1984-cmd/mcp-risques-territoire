#!/usr/bin/env python3
"""
risques_territoire_mcp — Serveur MCP Risques & Territoire (France).

Donne à un agent IA les risques d'une adresse/commune en France, à partir
d'API publiques ouvertes (aucune clé) :
- risques naturels et technologiques (Géorisques / GASPAR) ;
- arrêtés de catastrophe naturelle (historique) ;
- zones inondables (Atlas AZI) ;
- installations classées ICPE à proximité.

Géocodage d'adresse via la Base Adresse Nationale (BAN).

Sources :
- Géorisques : https://www.georisques.gouv.fr/  (API v1, open, sans clé)
- BAN        : https://adresse.data.gouv.fr/    (api-adresse, open, sans clé)

⚠️ Données publiques indicatives. Se référer aux documents officiels
(PPRN/PPRT, mairie, préfecture) avant toute décision.

Transport :
  MCP_TRANSPORT=stdio            (défaut, tests locaux)
  MCP_TRANSPORT=streamable-http  (production / MCP Hive)
"""

import json
import os
from enum import Enum
from typing import Optional, List, Dict, Any

import httpx
from pydantic import BaseModel, Field, ConfigDict, field_validator
from mcp.server.fastmcp import FastMCP

GEORISQUES = "https://www.georisques.gouv.fr/api/v1"
BAN = "https://api-adresse.data.gouv.fr/search/"

SOURCES = {"georisques": "https://www.georisques.gouv.fr/",
           "ban": "https://adresse.data.gouv.fr/"}
DISCLAIMER = ("Donnees publiques indicatives (Georisques, BAN). Se referer aux "
              "documents officiels (PPRN/PPRT, mairie, prefecture) avant decision.")

mcp = FastMCP(
    "risques_territoire_mcp",
    host=os.environ.get("HOST", "0.0.0.0"),
    port=int(os.environ.get("PORT", "8000")),
    stateless_http=True,
    json_response=True,
)


# ==========================================================================
# Utilitaires
# ==========================================================================
async def _get_json(url: str, params: Any) -> Dict[str, Any]:
    async with httpx.AsyncClient(
        timeout=30.0, headers={"User-Agent": "risques-territoire-mcp/1.0"}
    ) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()


def _handle_error(e: Exception) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        return f"Erreur : la source a repondu avec le statut {e.response.status_code}."
    if isinstance(e, httpx.TimeoutException):
        return "Erreur : delai depasse en interrogeant la source publique. Reessayez."
    return f"Erreur : {type(e).__name__} lors de l'appel a la source."


async def _geocode(location: str) -> Optional[Dict[str, Any]]:
    """Adresse ou commune -> {label, city, citycode, lon, lat} via la BAN."""
    data = await _get_json(BAN, {"q": location, "limit": 1})
    feats = data.get("features") or []
    if not feats:
        return None
    p = feats[0]["properties"]
    lon, lat = feats[0]["geometry"]["coordinates"]
    return {"label": p.get("label"), "city": p.get("city"),
            "citycode": p.get("citycode"), "lon": lon, "lat": lat}


class ResponseFormat(str, Enum):
    MARKDOWN = "markdown"
    JSON = "json"


def _wrap(payload: Dict[str, Any]) -> str:
    payload.setdefault("disclaimer", DISCLAIMER)
    payload.setdefault("sources", SOURCES)
    return json.dumps(payload, ensure_ascii=False, indent=2)


class LocationInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    location: str = Field(..., min_length=2, max_length=200,
                          description="Adresse ou nom de commune en France "
                                      "(ex. '20 avenue de Segur, Paris' ou 'Bordeaux').")
    response_format: ResponseFormat = Field(default=ResponseFormat.MARKDOWN)


def _geo_header(geo: Dict[str, Any]) -> str:
    return f"{geo.get('label') or geo.get('city')} (INSEE {geo.get('citycode')})"


# ==========================================================================
# Outil 1 — Synthèse des risques (GASPAR)
# ==========================================================================
@mcp.tool(
    name="assess_risks",
    annotations={"title": "Risques d'une adresse/commune (Georisques)", "readOnlyHint": True,
                 "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
)
async def assess_risks(params: LocationInput) -> str:
    """Liste les risques naturels et technologiques recenses pour une adresse/commune.

    Args:
        params (LocationInput): location (adresse ou commune), response_format.

    Returns:
        str: Markdown ou JSON {commune, code_insee, risks: [str], zone_sismicite, ...}.
    """
    try:
        geo = await _geocode(params.location)
        if not geo:
            return f"Adresse/commune introuvable : '{params.location}'."
        data = await _get_json(f"{GEORISQUES}/gaspar/risques",
                               {"code_insee": geo["citycode"], "page_size": 10})
        rows = data.get("data") or []
        risks, seisme = [], None
        for row in rows:
            for r in row.get("risques_detail", []):
                lib = r.get("libelle_risque_long")
                if lib and lib not in risks:
                    risks.append(lib)
                seisme = seisme or r.get("zone_sismicite")
        if params.response_format == ResponseFormat.JSON:
            return _wrap({"commune": geo.get("city"), "code_insee": geo["citycode"],
                          "address": geo.get("label"), "risks": risks,
                          "zone_sismicite": seisme})
        lines = [f"# Risques — {_geo_header(geo)}", ""]
        if risks:
            lines += [f"- {r}" for r in risks]
        else:
            lines.append("- Aucun risque majeur recense pour cette commune.")
        if seisme:
            lines += ["", f"**Zone de sismicite** : {seisme}"]
        lines += ["", f"_{DISCLAIMER}_"]
        return "\n".join(lines)
    except Exception as e:
        return _handle_error(e)


# ==========================================================================
# Outil 2 — Arrêtés de catastrophe naturelle
# ==========================================================================
class CatnatInput(LocationInput):
    limit: int = Field(default=10, ge=1, le=50, description="Nombre d'arretes (1-50).")


@mcp.tool(
    name="natural_disasters",
    annotations={"title": "Arretes catastrophe naturelle", "readOnlyHint": True,
                 "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
)
async def natural_disasters(params: CatnatInput) -> str:
    """Historique des arretes de catastrophe naturelle (Cat-Nat) d'une commune.

    Args:
        params (CatnatInput): location, limit, response_format.

    Returns:
        str: Markdown ou JSON {commune, disasters: [{risque, debut, fin, publication_jo}]}.
    """
    try:
        geo = await _geocode(params.location)
        if not geo:
            return f"Adresse/commune introuvable : '{params.location}'."
        data = await _get_json(f"{GEORISQUES}/gaspar/catnat",
                               {"code_insee": geo["citycode"], "page_size": params.limit})
        rows = data.get("data") or []
        items = [{"risque": r.get("libelle_risque_jo"),
                  "debut": r.get("date_debut_evt"), "fin": r.get("date_fin_evt"),
                  "publication_jo": r.get("date_publication_jo"),
                  "code_national": r.get("code_national_catnat")} for r in rows]
        if params.response_format == ResponseFormat.JSON:
            return _wrap({"commune": geo.get("city"), "code_insee": geo["citycode"],
                          "total": data.get("results"), "disasters": items})
        if not items:
            return f"Aucun arrete Cat-Nat recense pour {geo.get('city')}."
        lines = [f"# Catastrophes naturelles — {_geo_header(geo)} "
                 f"({data.get('results', 0)} arretes)", ""]
        for it in items:
            lines.append(f"- **{it['risque']}** — du {it['debut']} au {it['fin']} "
                         f"(JO {it['publication_jo']})")
        lines += ["", f"_{DISCLAIMER}_"]
        return "\n".join(lines)
    except Exception as e:
        return _handle_error(e)


# ==========================================================================
# Outil 3 — Zones inondables (Atlas AZI)
# ==========================================================================
@mcp.tool(
    name="flood_zones",
    annotations={"title": "Zones inondables (Atlas AZI)", "readOnlyHint": True,
                 "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
)
async def flood_zones(params: LocationInput) -> str:
    """Atlas des zones inondables (AZI) recensees pour une commune.

    Args:
        params (LocationInput): location, response_format.

    Returns:
        str: Markdown ou JSON {commune, zones: [{libelle, risques, bassin}]}.
    """
    try:
        geo = await _geocode(params.location)
        if not geo:
            return f"Adresse/commune introuvable : '{params.location}'."
        data = await _get_json(f"{GEORISQUES}/gaspar/azi",
                               {"code_insee": geo["citycode"], "page_size": 20})
        rows = data.get("data") or []
        items = [{"libelle": r.get("libelle_azi"),
                  "risques": ", ".join(x.get("libelle_risque_long", "")
                                       for x in r.get("liste_libelle_risque", [])),
                  "bassin": r.get("libelle_bassin_risques")} for r in rows]
        if params.response_format == ResponseFormat.JSON:
            return _wrap({"commune": geo.get("city"), "code_insee": geo["citycode"],
                          "zones": items})
        if not items:
            return f"Aucune zone inondable (AZI) recensee pour {geo.get('city')}."
        lines = [f"# Zones inondables — {_geo_header(geo)}", ""]
        for it in items:
            lines.append(f"- **{it['libelle'] or 'Zone'}** — {it['risques'] or '—'}"
                         + (f" (bassin : {it['bassin']})" if it['bassin'] else ""))
        lines += ["", f"_{DISCLAIMER}_"]
        return "\n".join(lines)
    except Exception as e:
        return _handle_error(e)


# ==========================================================================
# Outil 4 — Installations classées ICPE à proximité
# ==========================================================================
class IcpeInput(LocationInput):
    radius_m: int = Field(default=1000, ge=100, le=10000,
                          description="Rayon de recherche autour de l'adresse, en metres.")
    limit: int = Field(default=10, ge=1, le=50, description="Nombre de sites (1-50).")


@mcp.tool(
    name="industrial_sites",
    annotations={"title": "Installations classees ICPE a proximite", "readOnlyHint": True,
                 "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
)
async def industrial_sites(params: IcpeInput) -> str:
    """Installations classees pour la protection de l'environnement (ICPE) autour
    d'une adresse (utile pour l'immobilier, l'implantation de sites, la due diligence).

    Args:
        params (IcpeInput): location, radius_m, limit, response_format.

    Returns:
        str: Markdown ou JSON {center, sites: [{nom, commune, code_postal, naf}]}.
    """
    try:
        geo = await _geocode(params.location)
        if not geo:
            return f"Adresse/commune introuvable : '{params.location}'."
        data = await _get_json(f"{GEORISQUES}/installations_classees",
                               {"latlon": f"{geo['lon']},{geo['lat']}",
                                "rayon": params.radius_m, "page": 1,
                                "page_size": params.limit})
        rows = data.get("data") or []
        items = [{"nom": r.get("raisonSociale"), "commune": r.get("commune"),
                  "code_postal": r.get("codePostal"), "naf": r.get("codeNaf")}
                 for r in rows]
        if params.response_format == ResponseFormat.JSON:
            return _wrap({"center": geo.get("label"), "radius_m": params.radius_m,
                          "total": data.get("results"), "sites": items})
        if not items:
            return (f"Aucune ICPE dans un rayon de {params.radius_m} m "
                    f"autour de {geo.get('label')}.")
        lines = [f"# Installations classees (ICPE) — {params.radius_m} m autour de "
                 f"{geo.get('label')} ({data.get('results', 0)} au total)", ""]
        for it in items:
            lines.append(f"- **{it['nom'] or '(sans nom)'}** — {it['commune'] or ''} "
                         f"{it['code_postal'] or ''}"
                         + (f" · NAF {it['naf']}" if it['naf'] else ""))
        lines += ["", f"_{DISCLAIMER}_"]
        return "\n".join(lines)
    except Exception as e:
        return _handle_error(e)


# ==========================================================================
if __name__ == "__main__":
    transport = os.environ.get("MCP_TRANSPORT", "stdio").lower().replace("_", "-")
    if transport in ("http", "streamable-http", "streamablehttp"):
        mcp.run(transport="streamable-http")
    elif transport == "sse":
        mcp.run(transport="sse")
    else:
        mcp.run()
