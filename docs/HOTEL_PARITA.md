# Funkce KájovoHotelu a oprávnění CML

## Matice dopadů před úpravou

| Oblast | Rozhodnutí | Důvod |
|---|---|---|
| API a MCP | Aktualizovat katalog, čtení přehledu, volbu jazyka a světla. Sjednotit rozhodování o zápisu člena. | Web již tyto akce má. Místní příznak profilu nesmí přebít podepsaný grant. |
| Testy | Přidat testy oficiálním klientem, změny grantu, oddělení skladů a opakování. | Účinek světel simuluje adaptér. |
| Kontroly | Zachovat release_gate a doplnit kontrolu katalogu. | Spouští testy API i prohlížeče. |
| Dokumentace | Aktualizovat smlouvu MCP a seznam funkcí. | Odlišit skutečně připojené obrazovky od archivních. |
| Komentáře | Popsat hranici oprávnění a účinků. | Rozlišit zdroj identity od pracovního profilu. |
| Pokyny | Upřesnit pravomoci MCP v projektovém dodatku. | Zachovat společná pravidla. |
| Data a texty | Doplnit syntetická data a popisy nástrojů. | Bez změny formulářů, překladů a selektorů. |
| Sestavení a nasazení | Zachovat REST schéma, klienta, závislosti a databáze. | Přidávají se metody SDK. Výměna jediného procesu přeruší provoz. |

Kontrola stylů odhalila ve dvou původních přihlašovacích stránkách pevné hodnoty štítku verze. Oba klienty používají stejný štítek, proto jeho styl sdílejí v balíčku UI a text čtou při sestavení z cml-release.json. Admin Dockerfile musí mít k dispozici manifest. Generátor nadále obsluhuje samostatný styl aktivního UI CML. Kontrola zahrnuje sestavení obou klientů, pravidla designu a porovnání vykreslení.

## Co uživatel skutečně ovládá

[Seznam nástrojů](HOTEL_NASTROJE.md) se vytváří z registrace FastMCP. Rozlišení profilů je v [kontraktu](CML_HOTEL_MCP.md).
Aktivní sekci obsluhuje [app.js](../apps/kajovo-hotel-api/app/web_ui/app.js).
[Manifest](../apps/kajovo-hotel-api/app/web_ui/ui-manifest.json) obsahuje 97 položek pro 30 různých cest. Varianta pro člena a správce, překlad, přímý odkaz na detail ani odlišná šířka obrazovky nepředstavují další obchodní operaci.

| Agenda a oprávnění | Funkce v UI | Jak postupovat přes MCP |
|---|---|---|
| Přehled podle dostupných modulů | Dnešní a zítřejší porce, neopravené závady, všechny nové záznamy ztrát i nálezů, součty podle jednotek v každém skladu. | `hotel_overview_get` čte jen přidělené karty. Nedostupnou část uvádí v `unavailable`. Chybějící údaje nejsou nula. |
| Vlastní členský profil | Uložit jazyk cs, en, uk nebo ml a obnovit jej po návratu. Správce vybírá jazyk prohlížeče bez trvalého zápisu do členského profilu. | `hotel_locale_get`, `hotel_locale_set` v podepsaném CML. Nelze zvolit cizí ID. |
| Pokoje a úklid · `hotel.rooms` | Den, patro, vyhledání pokoje, obsazení, příjezdy, odjezdy, pokračující pobyty, opce, blokace, věkové skupiny, jména, firma, země, poznámky a požadavky. | `housekeeping_status_list` pro samostatné živé stavy, `housekeeping_rooms_list`, `housekeeping_room_get` s `include_reservations`. `housekeeping_board_list` filtruje patro a část čísla před stránkováním a zahrnuje pobyty. Opce se nepočítá jako přítomný host. |
| Pokoje a úklid | Osm stavů úklidu, potvrzení připraveného psa či postýlky u správného pobytu. | `housekeeping_room_status_set` s původním stavem a `housekeeping_requirement_confirm` s verzí. Znovu načti pokoj. `housekeeping_amenity_set` obsluhuje navíc ruční ikony původního API. |
| Snídaně · `hotel.breakfast` | Vybrat den, souhrn objednávek, vydané a zbývající porce, stav, rezervace, diety, země, firma, pobyt, věk, poznámka, denní PDF. | `breakfast_day_get`, `breakfast_order_get` s `include_reservations`, `breakfast_daily_export`. `breakfast_service_list` vrátí detailní stránku včetně diet a verzí. Počty porcí jsou za celý den, i když je seznam stránkovaný. |
| Snídaně | Ručně přidat, změnit, vydat, vrátit stav, odstranit objednávku, změnit dietu pobytu, reaktivovat den, smazat den či období. | `breakfast_order_create`, `breakfast_order_update` včetně status, `breakfast_order_delete`, `breakfast_diet_set`, `breakfast_orders_reactivate`, `breakfast_orders_delete`. Při změně použij verzi z detailu. |
| Snídaně a KájovoSmart | Zobrazit stav, zapnout, vypnout, znovu nastavit s aktuální revizí. | `breakfast_lighting_get`, `breakfast_lighting_set`. Pouze podepsané CML s právem zápisu snídaní a dostupnou konfigurací. Při částečném výsledku ověř stav před dalším rozhodnutím. |
| Ztráty a nálezy · `hotel.lostfound` | Hledat, filtrovat podle typu, stavu, dne, pokoje a popisu. Zobrazit údaje o předání, štítky a stav WhatsApp. Založit, upravit, zpracovat, odstranit. | `lost_found_list`, `lost_found_get` s `include_handover`, `lost_found_create`, `lost_found_update` včetně `claimed`, `lost_found_delete`. Stav odesílání je v detailu. |
| Závady · `hotel.issues` | Hledat, filtrovat podle pokoje, místa, priority a stavu, založit, změnit, přiřadit, sledovat průběh, vyřešit, uzavřít, odstranit. | `issue_list`, `issue_get`, `issue_create`, `issue_update`, `issue_delete`. Stav a přiřazení se mění přes aktualizaci. |
| Fotografie | Seznam, náhled, originál, stažení a připojení. | Detail záznamu vrátí ID. Dále `issue_photo_get`, `issue_photo_add`, `lost_found_photo_get`, `lost_found_photo_add`. Více fotek připoj po jedné s vlastními ID operací. |
| Sklad Snídaně a Sklad Drogerie · `hotel.inventory.snidane`, `hotel.inventory.drogerie` | Stav, vyhledávání, minimum, detail, historie, založení s počáteční zásobou, změna parametrů, smazání, piktogram a inventurní PDF. | `inventory_items_list`, `inventory_item_get`, `inventory_item_activity`, `inventory_item_create`, `inventory_item_update`, `inventory_item_delete`, `inventory_pictogram_get`, `inventory_pictogram_set`, `inventory_stocktake_pdf`. Parametr `warehouse` vybírá sklad. Filtr `below_minimum` odpovídá webu, původní `low_stock` zahrnuje i rovnost. Pohyby lze filtrovat podle typu a textu. |
| Oba sklady | Příjem, výdej, odpis, samostatný pohyb, seznam a detail dokladů, založení dokladu s řádky, vrácení pohybu nebo celého dokladu. | `inventory_movements_list`, `inventory_movement_get`, `inventory_movement_add`, `inventory_movement_delete`, `inventory_cards_list`, `inventory_card_get`, `inventory_card_create`, `inventory_card_delete`. |
| Objednání vajec | Poslední vlastní stav, objednávka 180 vajec, kontrola termínu při opakování, obnova výsledku po výpadku. | `inventory_egg_order_latest`, `inventory_egg_order_submit`, `inventory_egg_order_status`. Oba podepsané sklady sdílejí historii. Přímý OAuth zachovává rozsah Skladu Snídaně. |
| Obnova po přerušení | Zjistit výsledek původní operace a znovu načíst záznam. | `hotel_operation_get`, následně konkrétní čtení. Vejce a recepce mají zvláštní účtenky. |
| KájovoRecepce · samostatný konzument | Aktuálně přítomní hosté, zítřejší snídaně, nové nekontaktované nálezy, pokus o kontakt, dieta hosta, ověření pobytu pro zprávu pokojské. | Strojový profil používá `reception_panel` pro každou část zvlášť, `reception_contact`, `reception_diet`, `reception_receipt`, `reception_service_context`. Zprávu vlastní CML. Samotné zaznamenání kontaktu nikomu zprávu neposílá. |
| Nastavení Hotelu v podepsaném CML | Parametry a průběh synchronizace, poslední importy, denní souhrn, příjemci a čas, náhled zítřka. | `hotel_breakfast_sync_get`, `hotel_breakfast_imports_list`, `hotel_whatsapp_get`, `hotel_whatsapp_preview`, `hotel_whatsapp_set`. |
| Pošta Hotelu v podepsaném CML | Čtení bez hesla, nastavení serveru, portu, účtu, TLS, SSL, hesla, odesílatele a zkušební e-mail. | `hotel_smtp_get`, `hotel_smtp_status`, `hotel_smtp_sender_set`, `hotel_smtp_test`, `hotel_smtp_configure`. Heslo vkládá chráněný klient podle kontraktu SDK. |
| Vlastnický protokol a kontrola klienta | Otevření Logging, volitelný filtr korelace, zobrazení dostupných nástrojů a kontrola stavů pokojů přes `housekeeping_status_list` a dalších provozních čtení. | `hotel_process_log_get` vrátí odkaz do přihlášeného CML. CML ověřuje vlastníka při každém otevření. Katalog poskytuje přímo `tools/list`, čtení volají `housekeeping_board_list` a `breakfast_service_list`. |

### Hranice odpovědnosti

- Oprávnění sekcí vydává CML. [Mapování oprávnění](../apps/kajovo-hotel-api/app/security/web_access.py) a [ověření žádosti](../apps/kajovo-hotel-api/app/security/cml_web.py) platí pro každý vstup. Pracovní profil dodává jméno, ID a jazyk. Schválený OAuth, podepsané CML a služební účet recepce mají odlišné katalogy.
- Uživatele, přiřazení oprávnění, zprávy, nastavení SMTP, testovací e-mail, nastavení a náhled denního WhatsApp souhrnu, parametry synchronizace a historii importu spravuje CML. Tyto funkce nepatří do hotelového provozního grantu. Vlastní přihlášení, reset hesla, správa zařízení ani souhlas OAuth nejsou nástroje hotelového agenta.
- Automatická synchronizace snídaní, odeslání souhrnu a předání nových nálezů včetně fotografií jsou úlohy API na pozadí. Příjem zprávy poskytovatelem nedokládá doručení. Starý hlas, lokální chat, reporty mimo registraci a ruční import PDF do těchto operací nepatří.
- Změny rozložení, posun data, filtrování již načtených výsledků, lokální koncept, zvětšení fotografie a tisk jsou funkce klienta. Pro soubory použij přihlášené CML. Katalog nezískává univerzální přístup k URL ani ke správě účtů.

### Úplný den a vlastnická relace

Po ověření identity a práva číst pokoje začne při vstupu příprava dne. KájovoBetterHotelMCP nabízí v privátním schématu `hotel_operations_page` možnost `stay_board`. Ověřený den má devět skupin v pořadí původních filtrů. Každý ukazatel odkazuje na skutečný záznam v téže odpovědi. Ověřují se také datum, úplnost, duplicity, rozsah odkazů a pokrytí všech položek. Starší zdroj používá původní filtry. Neúplný den se neukládá. Ruční obnova vyžádá aktuální podklady. Aktuální stavy pokojů se čtou při každém novém přehledu.

[Třináct funkcí s potvrzením vlastníka](CML_HOTEL_MCP.md#jednorázové-žádosti-chatgpt) má stejné vstupy, zpracování, výsledky a kontrolu účtenek v obou klientech. Při úpravě otestuj každý nástroj přes obě spojení včetně zrušení, expirace, odvolání oprávnění a souběžného potvrzení.

Před změnou stavu pokoje se číselník a obě stránky aktuálních stavů čtou v jedné relaci SDK. Po ověření očekávaného stavu se relace uzavře. Zápis má vlastní připojení bez automatického opakování. Následující ověření znovu načte přístup i všechny stránky. Při vypršení rozpracovaného přehledu a při ověřování požadavků pobytu se využívá stejná dávka pobytů s ověřením úplnosti jako při načítání pokojů.
