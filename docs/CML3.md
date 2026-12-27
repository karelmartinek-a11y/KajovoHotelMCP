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

## Provozní cesty Hotelu

Kořen aplikace je `/srv/karel/cml2/apps/kajovo-hotel-monorepo`. Příjem
`incoming` slouží pouze přenosu. Pod zámky `/run/lock/cml3-KajovoHotelMCP.lock`
a `/run/lock/kajovo-hotel-monorepo-deploy.lock` připrav samostatné
`releases/<verze>-app-<sha12>`. Ověř podpis archivu, SHA-256, SOURCE_SHA,
verzi a obsah app proti vydanému commitu. Odkaz current změň atomicky až
po dosažení zdravého stavu. Základem kontejnerů jsou přesné neměnné obrazy,
revizi připojeného kódu API uvádí štítek cz.hcasc.cml.api.source.

| Oblast | Změna a ověření |
| --- | --- |
| API | Vlastní app v adresáři vydání připojit pro čtení do /app/app. Zkontrolovat verzi CSS a SHA kódu přes kořen procesu. |
| Web a administrace | Zachovat obrazy, porty, sítě a kontroly zdraví. Při přemístění Compose obnovit oba kontejnery samostatně, aby ukazovaly na platný soubor. |
| Pracovníci | /srv/karel/cml2/data/kajovo-hotel-monorepo/worker-state do /run/hotel-workers jen pro čtení. Při prvním přesunu povolit active až po skončení starého procesu a připravenosti nového. Nikdy nespouštět dva zapisující procesy. |
| Flow | /etc/kajovo-hotel/flow-client.sha256 připojit jen pro čtení. Zachovat vlastníka, režim i obsah. Další pověření zůstávají na původních místech. |
| Databáze a média | Zachovat kajovo-prod_postgres_data a kajovo-prod_api_data. PostgreSQL není v aplikačním plánu. Žádné down, mazání svazků ani inicializace dat. |
| Rozhraní | API, MCP, oprávnění, OAuth, obchodní pravidla a schéma dat beze změny. Ověřit veřejné čtení, odmítnutí nepřihlášeného volání a oprávněný čtecí nástroj. |

Před vydáním spusť z kořene `python3 -B -m unittest discover -s ops -p 'test_hotel_layout.py'`.
Funkce `render` v `ops/hotel_layout.py` přijímá dosavadní šablonu Compose,
inspekci tří kontejnerů podle názvů služeb, verzi, plné SHA a otisk archivu.
Ukládej pouze šablonu s odkazy na proměnné. Hodnoty CML3_HOTEL_API_ načti
v paměti ze stávajícího běhu pod správním účtem, neukládej výpis inspekce.
Zkontroluj shodu výsledného prostředí s běžícím kontejnerem s výjimkou verze.
Použij projekt kajovo-prod, absolutní cestu k compose.json ve vydání
a pro jednotlivé služby `up -d --no-deps --no-build --pull never --wait`.
Neprováděj úklid osiřelých kontejnerů. Při návratu ověř předchozí model
a otisky, zastav nového zapisovatele před obnovou původního, zachovej
aktuální datové svazky a znovu ověř všechny služby. Původní cesty prvního
přesunu zůstávají chráněné pro návrat do jeho vyřazení.
