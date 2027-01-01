# Modul Snídaně

Portál `/snidane` a administrace `/admin/snidane` zobrazují denní přehled z Better Hotel API. V uživatelském portálu `/snidane` zůstává datumový řádek se šipkami, výběrem data a tlačítkem **Dnes** při posouvání připnutý pod záhlavím. Zvolený den se v portálu uchovává po dobu karty prohlížeče, včetně obnovení stránky; při každé změně dne se znovu načte seznam i souhrn pro tento den. Oba přehledy se obnovují každých 60 sekund a při návratu do okna. Při vypršení webové relace portál po opětovném přihlášení obnoví původní interní cestu. Server synchronizuje aktuální den a následující dny podle `breakfast_scheduler_interval_seconds` (výchozí hodnota 300 sekund). Rozsah dopředu určuje `better_hotel_breakfast_window_days_forward`.

Každý řádek zobrazuje pokoj, všechna jména hostů evidovaná v `guest_list`, zemi hlavního hosta, počet snídaní, diety a poznámku `reservation_note[].housekeep`. Jména všech hostů a země jsou samostatná čtecí pole `guest_names` a `country_code`; `guest_name` zachovává jména strávníků pro existující kontrakt. Poznámka je pro všechny role pouze ke čtení. API přijímá `note` v odpovědi, ale odmítá ji v `POST` a `PUT` požadavku.

Uživatelský portál zobrazuje mobilní dlaždice přes celou šířku obrazovky a řadí pokoje číselně vzestupně. Dlaždice obsahuje firmu rezervace, všechna jména hostů, lokalizovaný stát hlavního hosta, pouze aktivní dietní ikony, průběh nocí `uplynulé/celkem`, tlačítko výdeje a počet snídaní rozdělený na dospělé, děti 0–2 a 3–17 let. Věková skupina se počítá k datu služby jen u hostů se snídaní podle Better Hotel `guest.birth_date`; pokud datum chybí nebo je neplatné, člověk se započítá do položky „Věk neuveden“. Firma a denní věkové součty se ukládají u denního řádku, nikoli u rezervace napříč všemi dny. Záhlaví, pevná datumová navigace a portálové zápatí používají stejné sdílené rozhraní jako přehled pokojů.

Synchronizace mapuje kódy stravování na snídani od dne po příjezdu do dne odjezdu včetně. Řádky páruje stabilním `source_key` podle data a Better Hotel ID rezervací. Existující řádek aktualizuje na místě, aby zůstalo jeho ID a stav výdeje. Zmizelou snídani odstraní. Poznámku vždy přebírá z Better Hotelu; dřívější místní poznámku nepřenáší. Migrace `0034_breakfast_guest_display` doplňuje jména všech hostů a zemi hlavního hosta; migrace `0035_breakfast_reservation_details` přidává denní metadata rezervací, firmu a věkové součty.

Role `snídaně` může v povoleném čase označit snídani jako vydanou. `recepce` a `admin` mohou vrátit výdej, spravovat snídani a měnit diety ověřené rezervace přes `PATCH /api/v1/breakfast/{order_id}/reservations/{reservation_id}/diet` s verzí. Diety patří ID rezervace v `reservation_breakfast_diets`; číslo pokoje není identita pobytu. Denní `PUT` diety nemění. Exportní PDF endpoint `/api/v1/breakfast/export/daily` zůstává pro oprávněné role. PDF import a ruční spuštění synchronizace nemají aktivní routu.

Denní přehled čte `GET /api/v1/breakfast/daily-overview?service_date=YYYY-MM-DD`. Souhrn a seznam jsou v jedné odpovědi. Produkční deploy ověřuje tento kontrakt a pokojské poznámky skriptem `scripts/verify_live_breakfast_overview.mjs`.

## Světla v prvním patře

Žárovka pod posunem data ovládá společný režim osvětlení prvního patra.
S oprávněním k zápisu ve Snídaních první stisk zapne světla na 100 % a teplou
bílou (2700 K). Druhý stisk obnoví hodnoty podle scénářů platných právě v tu
chvíli. Nastavené datum přehledu snídaní na osvětlení nemá vliv.

KájovoSmart vlastní stav, plánování i povely. Hotel přistupuje přes samostatný
grant pouze k nástroji `hotel_breakfast_lighting`. V produkci připojení vydává KájovoCML Secrets Library pro účel `lighting`.
Chráněný soubor `/app/data/credentials/breakfast-lighting.json` slouží jen mimo produkci. Přihlášení a právo k modulu ověřuje
CML. Po nejisté odpovědi web znovu přečte stav místo opakování povelu.

Částečný výsledek jednotlivého světla nebrání dalšímu přepnutí. Tlačítko
**Znovu nastavit světla** znovu ověří a prosadí právě zvolený režim.

Automatický návrat určuje okamžik zapnutí v pražském čase. Od 5:00 včetně
do 10:00 platí pozdější z termínů 10:00 a dvě hodiny po zapnutí. Od 10:00
včetně do 5:00 platí bližší termín, tedy dvě hodiny po zapnutí. Žárovka
nadále umožňuje okamžitý ruční návrat a opakované prosazení termín nemění.

V přehledu KájovoCML zůstává při výdeji i vrácení výdeje otevřený stejný den a stejná pozice v seznamu. Po ověření zápisu se mění stav pokoje, tlačítka a počty vydaných a zbývajících porcí. Automatická obnova dat neotevírá stránku znovu.

### Opakování změny osobní diety

Stejný identifikátor operace vrátí původní účtenku pouze pro stejnou
objednávku, den účinnosti, aktéra, rezervaci, hosta, revizi a příznaky.
Změněný cíl vrací 409 bez dalšího zápisu. Událost a vazba ID operace
na objednávku v auditu vznikají v jedné transakci. Vazba neobsahuje
jméno hosta ani dietu. U starších účtenek bez vazby musí být v původním
dni jednoznačně dohledatelná právě daná objednávka pro hosta a pobyt.
Původní stav lze číst přes reception_receipt.

## Ochrana ručního záznamu

Nové ruční objednávky mají jedinečný `source_key` s prefixem `manual:`. Import je nemaže ani nepřebírá. Náhled zítřka započítá platné ruční porce vedle dat poskytovatele. Starší řádky bez klíče nemají spolehlivý doklad původu a zastaví nahrazení celého rozsahu před potvrzením transakce. Číslo pokoje samo nestačí k přiřazení výdeje jinému pobytu. Import odmítne neúplný výsledek nebo cyklus kurzorů před nahrazením dat. Úprava čte verzi uzamčeného řádku, shodně pro UI a MCP.
