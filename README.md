# Kájovo Hotel Monorepo

Aktivní sekci Hotelu obsluhuje API v `app/web_ui` přes KájovoCML.
[Mapa funkcí a práv](docs/HOTEL_PARITA.md) · [Katalog MCP](docs/HOTEL_NASTROJE.md) · [Dohledání chyby 502](docs/observability.md#dohledání-chyby-502).
Níže popsané React aplikace a lokální přihlašování patří k původním klientům.

Nastavení Hotelu v CML nabízí denní WhatsApp souhrn snídaní na následující den,
volbu času a více příjemců. Provozní kontrakt a napojení na Komunikaci:
[Denní přehled snídaní](docs/change-impact-breakfast-whatsapp.md).

Tento repozitář je autoritativní zdroj pravdy pro web, admin, API, sdílené balíčky a branding Kájovo Hotel.

## Co je v repozitáři

- `apps/kajovo-hotel-web`: provozní portál pro role `recepce`, `pokojská`, `údržba`, `snídaně` a `sklad`
- Portál je v češtině, angličtině a ukrajinštině. Zvolený jazyk se automaticky ukládá u účtu; webové přihlášení trvá do 48 hodin nečinnosti na zařízení.
- `apps/kajovo-hotel-admin`: admin rozhraní nad stejným API a RBAC kontraktem
- `apps/kajovo-hotel-api`: FastAPI backend
- `packages/shared`: sdílené typy, RBAC a generovaný klient
- `packages/ui`: sdílený UI shell a komponenty
- `apps/kajovo-hotel` a `brand`: design tokeny, IA, branding a exportované assety
- `infra`: compose, reverse proxy, smoke a deploy verifikace

CML přehled pokojské zachovává vzhled a sémantické barvy původních dlaždic
na desktopu, tabletu i telefonu nezávisle na tématu menu. Referencí této
sekce je původní Hotel UI, viz `docs/CML_UI_COMPLETION.md`.

## Dokumentace

Aktivní current-state dokumentace je centralizovaná v `docs/`.

- `docs/README.md`: rozcestník a pravidla autority
- `docs/SSOT_CURRENT.md`: kanonický current-state přehled architektury a provozu
- `docs/current-state-manifest.yaml`: strojově čitelný manifest aktivních aplikací, workflow a validací
- `docs/developer-handbook.md`: orientace v repo a povinné kontroly
- `docs/how-to-run.md`: lokální spuštění všech aktivních částí
- `docs/how-to-deploy.md`: produkční deploy a release workflow
- `docs/testing.md`: testovací vrstvy a doporučené lokální běhy
- `docs/ci-gates.md`: blokující CI guardy a parity kontroly
- `docs/release-checklist.md`: release checklist pro web, admin a API
- `docs/ui-navigation.md`: aktuální navigační a responzivní kontrakt portálu a administrace

## Autorita designu a provozu

- Aktivní current-state designová autorita je `docs/Kajovo_Design_Governance_Standard_SSOT.md`.
- Provozní a architektonická current-state autorita je v `docs/SSOT_CURRENT.md` a `docs/current-state-manifest.yaml`.

## Voice Core

Portable admin-only Realtime voice product, host adapters, security and local validation: [Voice Core](docs/voice-core.md).

Current Dagmar capabilities and retired connector boundary: [connector retirement](docs/SMART_CONNECTOR_RETIREMENT.md).

## Vývoj a CI

Před publikací na `main` spusť místně `pnpm ci:gates`. Pro kvalifikaci jazykových variant nastav `CML_SHARED_ASSETS` na `public/library/assets` v odpovídající kopii KájovoCML. Použij izolované testovací databáze podle [pokynů](AGENTS.md). Provozní postup popisuje [CML3](docs/CML3.md).

Pokojská v CML používá původní Hotel dlaždice jako vizuální referenci.
Nový spodní detail zůstává v právě viditelné části CML a během ukládání
a ověřování brání zavření; nejistý zápis má jen čtecí obnovu. Viz
[aktuální integrační kontrakt](docs/CML_UI_COMPLETION.md).

Nový nález i každá jeho fotografie se automaticky předávají na nakonfigurovaný WhatsApp. Text obsahuje přímý odkaz na konkrétní nález v CML, který funguje i po přihlášení a obnovení stránky; provoz a stavové hranice popisuje [runbook oznámení nálezů](docs/LOST_FOUND_WHATSAPP.md).

[KájovoHotel MCP a jeho nástroje](docs/CML_HOTEL_MCP.md).

GitHub repozitář pro KájovoHotelMCP je [KajovoHotelMCP](https://github.com/karelmartinek-a11y/KajovoHotelMCP).

## Provozní obrazovky a MCP

Aktivní CML obsluhují soubory v `apps/kajovo-hotel-api/app/web_ui`. [Mapa funkcí](docs/HOTEL_PARITA.md) propojuje jednotlivé agendy s [katalogem MCP](docs/HOTEL_NASTROJE.md). Podepsaný přehled agreguje jen dostupné karty, při změně stavu se aktualizuje příslušný pokoj či snídaně. [Postup ověření](docs/CML_UI_COMPLETION.md) zahrnuje mobil, tablet i desktop.

### Ověření pokojů a výdeje

V Hotelu otevři Přehled a Nástroje MCP. Zobrazí se nabídka podepsané relace i volitelné měření pokojů a snídaní. [Kontrakt](docs/CML_HOTEL_MCP.md) popisuje živé stavy, ruční obnovu pobytů, konzistenci stránek výdeje a oddělení soukromého vstupu SMTP. [Mapa funkcí](docs/HOTEL_PARITA.md) uvádí přístup k protokolu CML a požadovaná oprávnění.

Otevření Přehledu pro roli s přístupem k pokojům připraví podklady na dnešek. Při otevření pokojů se načte živý stav. Obnovit vyžádá i aktuální pobyty a blokace, včetně případu, kdy už běží automatická obnova.

Pokud ještě probíhá ověření pobytů, můžeš už pracovat se stavy úklidu. S určením obsazenosti počkej na dokončení. V Nástrojích MCP použij **Stav pokojů** nebo v klientu `housekeeping_status_list` bez argumentů. Pro celý přehled včetně pobytů použij `housekeeping_board_list`.

Pokoje používají ověřené [skupinové načítání dne](docs/HOTEL_PARITA.md#úplný-den-a-vlastnická-relace). Pro nastavení, provozní protokol a světla z ChatGPT postupuj podle [jednorázového potvrzení v CML](docs/CML_HOTEL_MCP.md#jednorázové-žádosti-chatgpt).
