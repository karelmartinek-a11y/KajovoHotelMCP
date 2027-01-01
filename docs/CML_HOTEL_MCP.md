# MCP KájovoHotelu

MCP zpřístupňuje snídaně, ztráty a nálezy, pokoje a úklid, závady a oba
sklady podle oprávnění připojení.

Podrobnosti najdeš v [katalogu s povinnými vstupy](HOTEL_NASTROJE.md) a
[mapě funkcí UI](HOTEL_PARITA.md). V kořeni API jej znovu sestaví
`PYTHONPATH=. python scripts/export_hotel_catalog.py`. Test porovnává dokument
s úplnou registrací SDK. V připojení se nástroje řadí podle agendy a uvnitř
podle čtení a zápisů.

`hotel_overview_get` používá den v Europe/Prague. Nevrací jména hostů.
`hotel_locale_get` a `hotel_locale_set` vyžadují podepsaného člena s vlastním
profilem. `breakfast_lighting_get` a `breakfast_lighting_set` zachovávají
podmínky webových světel. Čtení poskytne revizi, změna přijme `change.active`
a `change.revision`. Účtenka `completed` může obsahovat i `lighting.status`
s hodnotou `partial`, `pending` či `interrupted`. Fyzický stav ověř zvlášť.

CML omezuje nástroje podle současného grantu konkrétního modulu.
Přímý MCP profil vlastníka používá samostatný účelový OAuth, PKCE a potvrzení
v CML. `breakfast:read` a `lost_found:read` vybírají čtecí katalogy.
`breakfast:write` a `lost_found:write` se schvalují výslovně pro příslušné
zápisy. Výchozí OAuth rozsah obsahuje čtení obou modulů. Podepsané CML pracuje
s aktuálním grantem modulu. Výchozí výpisy vracejí stručné položky a kurzor.
Úplný detail a soubor se vyžádají samostatně.

Pokojský profil používá `housekeeping:read` a `housekeeping:write`.
Závady používají `issues:read` a `issues:write`. Každý sklad má vlastní
`inventory_snidane:read` / `inventory_snidane:write` nebo
`inventory_drogerie:read` / `inventory_drogerie:write`. Katalog uvádí jen
povolené hodnoty parametru `warehouse`. Přímý OAuth vyžaduje pro vejce `inventory_snidane:write`.
V podepsaném CML stačí zápis v jednom z obou skladů jako ve webovém UI.

Dynamická registrace bez uvedených rozsahů dovolí klientovi požádat o některý
z podporovaných rozsahů. Výchozí autorizační žádost získá jen čtení. Zápisy
vyžadují výslovnou žádost a následný souhlas v CML.

## Výsledky zápisů

Každý zápis vyžaduje `operation_id` ve formátu UUIDv4. Při opakování stejné
akce použij původní ID a vstup. Po chybě spojení čti účtenku podle původního
ID. Stav `uncertain` znamená, že účinek je potřeba ověřit čtením skutečných
dat. Zápisy ztrát a nálezů používají stávající frontu WhatsApp. Doručení
ověř stavem oznámení v detailu nálezu.
U vajec používá poštovní tok vlastní účtenku `inventory_egg_order_status`.
Při výsledku `confirm` se případné schválené opakování váže na
`previous_id` a vrácené `delivery_date`.
Osvětlení se řídí přes KájovoSmart. Přímý OAuth řízení světel nezískává. Běžná přejímka tohoto MCP nevyžaduje
fyzický povel ani odeslání zprávy.

MailAI používá vlastní OAuth registraci s PKCE pro všech dvanáct čtecích a zápisových rozsahů. Kód při připojení převezme místní klient na přesné adrese `http://127.0.0.1:39761/mailai/callback`.

## Centrální řízení přímých připojení

Vazbu na aktuální oprávnění, životnost souhlasu, adresáty pokojové služby
a obnovu starých operací Flow popisuje [kontrakt CML](HOTEL_CML_PRAVA.md).

## Provozní přehledy a správa

`housekeeping_board_list` a `breakfast_service_list` jsou výslovná čtení osobních údajů, nejvýše po 40 položkách. Pro počty a základní seznam používej úsporná čtení. Souhrn pokrývá celý den. Vždy načti další kurzor, dokud není prázdný. Při souběžné práci se obsah mezi stránkami může měnit.

Nastavení vyžaduje podepsaný kontext vlastníka nebo samostatnou správu nastavení CML. Tato správa nepřebírá provozní moduly. Zápisy podléhají stejnému ověření jako web, příjemci testovacích zpráv musí být schváleni uživatelem. Nepředávej hesla do argumentů. Historie importů zahrnuje jen ověřené typy polí, bez textů poskytovatele. Ukončená operace není důkazem doručení zprávy. Přímý OAuth nedostává oprávnění správy ani světel.

### Obnova přehledu a kontrola klienta

Stav pokoje se při každém čtení načítá z BetterHotelu. Dnešek a poslední jiný zvolený den odděleně sdílejí v rámci jedné verze připojení jen pobyty, číselník značek a blokace do 45 sekund od začátku čtení. `loaded_at` odpovídá začátku čtení podkladů. V UI použij Obnovit, v obou MCP seznamech pokojů `fresh=true` a v HTTP `GET /api/v1/housekeeping/rooms` parametr `fresh=1`. Zápisy používají přímé ověření. Rozpracované dotazy sdílejí jen odpovídající podklady. Neúspěšnou obnovu nenahrazuj posledním výsledkem.

U `breakfast_day_get` a `breakfast_service_list` ulož první `revision` a předávej ji spolu s `after` do dalších stránek stejného nástroje. Při změně začni znovu. PostgreSQL poskytuje konzistentní snímek pro celé jednotlivé čtení. Před zápisem stále použij verzi konkrétní objednávky.

V Přehledu otevři Nástroje MCP. Přihlášený webový klient provede inicializaci a celé `tools/list` v podepsané relaci. Lze vyhledat název, popis a vstupy. Tlačítka ověří oprávněné čtení dnešního přehledu pokojů a snídaní a ukážou čas bez zobrazení osobních údajů. `hotel_process_log_get` vrací vlastníkovi odkaz do CML, případně s referencí požadavku. Obsah zůstává chráněný v centrální službě.

### Úplné nastavení SMTP

`hotel_smtp_configure` vyžaduje podepsanou správu se zápisem. Zadej `operation_id`, `host`, `port`, `username`, `from_email`, `use_tls` a `use_ssl`. Při výměně hesla nebo změně cíle musí důvěryhodný klient vložit nové heslo z chráněného vstupu až při odeslání přes podepsané HTTPS, mimo model. V Python SDK volej `await session.call_tool("hotel_smtp_configure", fields, meta={"hcasc.cz/smtpPassword": private_input})`. Metadatům neposkytuje protokol vlastní šifrování. Použij jen přímého klienta bez protokolování těla, trasování hodnot nebo historie metadat. Pokud klient soukromý vstup nepodporuje, použij zabezpečený formulář CML. Nikdy nezadávej heslo do chatu.

Při opakování původního pokusu neměň ID ani žádný vstup. Záměrně se neukládá hodnota ani otisk hesla. Pro další výměnu vygeneruj nové ID. Při nejistém výsledku ověř účtenku. Služba kontroluje verzi a obsah v Secrets Library i opětovné čtení polí. Odeslání testu je samostatný krok.

Izolovaný rámec CML předává webovému vstupu jen hlavičky Accept a Content-Type doplněné o průkaz sekce a ochranu CSRF z prostředí CML. Klient vyjedná verzi v initialize. Ověř v prohlížeči i předběžnou žádost OPTIONS s izolovaným původem.

Při otevření Přehledu nebo volání `hotel_overview_get` připraví server pro aktivní roli s housekeeping:read na pozadí pouze dnešní pobyty a blokace. Přípravu lze znovu spustit po 31 sekundách při další aktivitě. Viditelná tabule se obnovuje po 34 sekundách. Stáří podkladů nesmí překročit 45 sekund. Při chybě se znovu načte zdroj při přímém přístupu. Stav pokoje se čte až na vyžádání. Souběžné dotazy se stejnou konfigurací, verzí přístupu, dnem, volbami a požadavkem na obnovu využijí tutéž dosud probíhající dávku. Po dokončení společná data stavů zaniknou. Po každém pokusu o zápis se rozpracované čtení zneplatní i při ztrátě potvrzení. Lokální doplnění a kontrola práv zůstává u každého žadatele. Do diagnostiky se zapisuje délka sestavení hotel.overview.read a čekání dalších čtenářů hotel.overview.join.

Klient sloučí události při návratu do okna v intervalu 160 ms. Ruční obnova při probíhajícím automatickém čtení se provede jednou po jeho dokončení, pokud je stále otevřen tentýž přehled bez detailu.

### Samostatné čtení stavů pokojů

S právem `housekeeping:read` volej `housekeeping_status_list` bez argumentů. Výsledek obsahuje čas čtení, identifikátory a čísla pokojů, patra a stavy úklidu. Neobsahuje hosty. Stav úklidu nevypovídá o obsazenosti. Pro pobyty, požadavky a blokace použij `housekeeping_board_list`.

Při `GET /api/v1/housekeeping/rooms?progressive=1` může první odpověď obsahovat pouze stavy s `pending_stays=true`. Pro dokončení zopakuj stejný dotaz bez `progressive`. Zachovej den i volbu `fresh`. Druhé čtení se připojí k dosud běžící operaci, jinak ověří data znovu. Bez příznaku `progressive` server vrací rovnou úplný výsledek. Po změně pokoje zahoď odpovědi staršího požadavku. Při chybě nedokončené ověření viditelně označ.

### Jednorázové žádosti ChatGPT

Při plném souhlasu vlastníka a registraci výhradně pro návrat do ChatGPT nabízí Hotel stejných 66 provozních funkcí jako vlastnická obrazovka s dostupnou integrací světel. Z nich 53 zpracuje vlastní OAuth. U zbývajících 13 je v popisu a v metadatech nástroje uvedeno potvrzení vlastníkem. Rozsahy OAuth zůstávají beze změny. Užší souhlas, MailAI, Flow, Recepce ani člen toto předání nezískají.

1. První volání vrátí `hotel_cml_approval_required` a jednorázový kód. V tomto okamžiku se chráněná akce ještě neprovedla.
2. Vlastník otevře Přehled v Hotelu, Nástroje MCP a ChatGPT. Vloží kód a zkontroluje jméno nástroje a veškeré argumenty. Nové heslo SMTP zadává pouze do soukromého pole v tomto dialogu.
3. Vlastník může odmítnout nebo zvolit provedení a předání výsledku. Pomocný nástroj `hotel_cml_request_review` vyžaduje čerstvý podepsaný kontext vlastníka se zápisem nastavení, přístup k dané funkci a poslední kód kontroly. Znovu se kontroluje původní přístup i jeho platnost v CML. Použije se stejná operace včetně původního ID a účtenky.
4. Výsledek vyzvedni jednou stejnou relací ChatGPT, stejným nástrojem a shodnými argumenty. Zkontroluj skutečný stav výsledku včetně zamítnutí nebo nejistoty. Dialog potvrzuje zpracování žádosti. Samotné zpracování nedokládá například doručení zprávy.
5. Fronta má nejvýše 32 žádostí v paměti jedné instance. Pět minut od zadání nebo restart ukončí možnost převzetí. Nová žádost nikdy automaticky nespouští zápis. Při ztrátě výsledku nejprve ověř účtenku a skutečný stav. Nepoužívej nové ID k opakování nejasného zápisu.

Vlastnický klient nezískává osobní jazyk jiného člena ani strojové funkce Recepce. Správa účtů a jejich oprávnění zůstává u centrálního CML.

Čekání na vlastníka vrací platný výsledek SDK s poli `status=hotel_cml_approval_required`, `ref`, `performed=false` a pokyny. Klient musí před použitím provozního výsledku rozlišit obě možnosti v `outputSchema`. Měřicí tlačítka v podepsaném přehledu procházejí všechny stránky. Volba Čerstvá data pokojů vyžádá nové podklady jednou na začátku čtení. Snídaně používají napříč stránkami stejnou revizi. Při chybě nebo opakování pokračovacího klíče se čas úspěchu nezobrazí.

### Přenos přehledů při předání provozu

Přehled a seznam pokojů, živé stavy a přehled výdeje vracejí plný
`structuredContent` i jeho kompaktní JSON v jediném textovém bloku.
Oficiální SDK ověřuje schéma. Vlastní klient v podepsané sekci při ztrátě
transportu nebo odpovědi 502, 503 či 504 bez Retry-After provede nejvýš
jeden nový pokus o čtení v původním časovém rozpočtu. Zachová stránku i
revizi. Neopakuje rozhodnutí o žádosti, chyby oprávnění ani 429.
V přístupovém logu brány sleduj u cesty mcp také počet bajtů a completion.
Hodnota OK potvrzuje dokončení požadavku na bráně. Přijetí výsledku
konektorem vyžaduje samostatný důkaz od klienta.

### MCP s metadaty požadavku

Pro 2026-07-28 použij server/discover, tools/list, tools/call nebo ping.
Každý požadavek vyžaduje novou kontrolu identity a oprávnění. Přenes
MCP-Protocol-Version a Mcp-Method shodně s obsahem, u volání též Mcp-Name.
V params._meta musí být io.modelcontextprotocol/protocolVersion a
io.modelcontextprotocol/clientCapabilities. Odpovědi katalogu jsou soukromé
s ttlMs 0. Předání do CML a jeho potvrzení zůstává stejné pro obě verze.
Adaptér ověřuje obálku, vlastní volání a seznam prochází přes původní
FastMCP SDK. Klient 2025-11-25 dál používá initialize. Při změnách ověř
všechny tři režimy oficiálního klienta 2.3 v izolovaném prostředí.
