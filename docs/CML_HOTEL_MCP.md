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
