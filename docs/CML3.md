# Nasazení KajovoHotelMCP z Macu

Před přepnutím zkontroluj kontejnery kajovo-prod-api-1, kajovo-prod-web-1, kajovo-prod-admin-1, kajovo-prod-postgres-1. Z kořene projektu spusť `ops/cml3 check`. Příkaz ověří GitHub origin, profil Macu, privátní SSH, identitu správce, zákaz přímého přihlášení roota a stav uvedených služeb. `ops/cml3 probe` navíc přenese 64 KiB náhodných dat do dočasného adresáře účtu, ověří SHA-256 i zpětné čtení a soubor odstraní. Ani jeden příkaz nepřepne vydání.

## Přístup a přenos

Použij přihlášený developerský Mac s WireGuardem, profilem `CML3-dev` a pomocníkem `~/.local/bin/cml3-sudo` napojeným na Klíčenku. Profil `CML3` je jeho alias. Běžné příkazy a přenos běží jako `cml3-dev`. Pouze schválené správní kroky předej z Macu přes `cml3-sudo`. Pomocník nepatří na server, do kontejneru ani do CI. Při chybě zastav operaci a ověř stav před opakováním.

Na Macu nainstaluj z ověřeného checkoutu [KájovoMCPDevelopers](https://github.com/karelmartinek-a11y/KajovoMCPDevelopersMCP/blob/main/scripts/cml3_deploy.py) příkazem `install -m 700 scripts/cml3_deploy.py ~/.local/bin/cml3-deploy`. Vrať se do tohoto projektu. Po otestování publikuj na GitHub main a připrav přesné SHA, soubor a otisk z ověřeného manifestu.

```sh
set -eu
STAGED=$(ops/cml3 stage "$COMMIT" "$ARTIFACT" "$SHA256")
ops/cml3 plan "$COMMIT" ops/verify-stage.sh "$STAGED" "$SHA256"
```

Příkaz zkontroluje shodu plného SHA s HEAD a vzdáleným main a vrátí soukromou cestu na CML3. Samotný přenos nevydává aplikaci. Použij instalační postup projektu. Pro revidovaný, verzovaný shellový plán čtený ze standardního vstupu lze použít `ops/cml3 plan "$COMMIT" "$PLAN" "$STAGED" "$SHA256"`. Plán musí přijímat tyto argumenty. Nepředávej tajné údaje. Nepouštěj tím skript vyžadující zdrojový strom nebo interaktivní vstup.

## Přepnutí a návrat

Pod zámkem služby znovu ověř dosavadní vydání, podpis, původ a otisk artefaktu v chráněné pracovní kopii, vlastní závislosti a `runtime_guard deploy`. Zachovej návratové vydání i aktivní svazky. Po přepnutí ověř procesy, verzi, veřejný web, OAuth a autorizované čtení přes MCP. Před úklidem starého vydání použij `check-retirement`. Při selhání se řiď pravidly návratu v [AGENTS.md](../AGENTS.md). Ověř nové zápisy a zachovej audit.
