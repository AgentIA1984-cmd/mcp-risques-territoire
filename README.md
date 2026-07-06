# risques_territoire_mcp — Risques & Territoire (France)

Serveur MCP qui donne les risques d'une adresse/commune française, via les API publiques ouvertes Géorisques + Base Adresse Nationale (aucune clé).

| Outil | Rôle |
|-------|------|
| `assess_risks` | Profil de risques naturels/technologiques d'une adresse ou commune |
| `natural_disasters` | Historique des arrêtés de catastrophe naturelle (Cat-Nat) |
| `flood_zones` | Zones inondables recensées (Atlas AZI) |
| `industrial_sites` | Installations classées ICPE dans un rayon autour de l'adresse |

Cross-sell direct avec le MCP immobilier (DVF) et un futur MCP Data Center : même logique territoriale.

## Lancer en local

```bash
pip install -r requirements.txt
python test_local.py     # teste chaque outil sur les API réelles
python server.py         # STDIO
```

## Production (MCP Hive)

```bash
MCP_TRANSPORT=streamable-http HOST=0.0.0.0 PORT=8000 python server.py
# Endpoint : http://<hôte>:8000/mcp   (Streamable HTTP, stateless + JSON)
```

## Sources

- [Géorisques — API](https://www.georisques.gouv.fr/)
- [Base Adresse Nationale](https://adresse.data.gouv.fr/)
