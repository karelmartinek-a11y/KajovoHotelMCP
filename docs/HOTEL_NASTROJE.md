# Přehled nástrojů KájovoHotelu

Celkem 74 definic napříč profily. Připojení nabízí jen nástroje ve svém rozsahu. Pravidla přístupu a ověření výsledků popisuje [kontrakt MCP](CML_HOTEL_MCP.md).

Uvedené parametry jsou povinné na první úrovni. Úplná vnořená pole a volby poskytuje `tools/list` v aktuální relaci. Datum má tvar `YYYY-MM-DD`. Každý nový zápis má vlastní UUIDv4. Při ztrátě odpovědi čti původní účtenku.

## Přehled, jazyk a účtenky

| Nástroj | Režim | Povinné vstupy | Použití |
|---|---|---|---|
| `hotel_breakfast_imports_list` | čtení | — | Nastavení CML. Poslední běhy importu snídaní od nejnovějšího, časy, výsledek, rozsah a počty bez textů poskytovatele. |
| `hotel_breakfast_sync_get` | čtení | — | Nastavení CML. Zjisti parametry plánovače, dostupnost spojení a výsledek synchronizace snídaní. |
| `hotel_locale_get` | čtení | — | Zjisti uložený jazyk vlastního členského profilu v CML. |
| `hotel_operation_get` | čtení | `operation_id` | Ověř účtenku vlastního zápisu. Nejistý účinek neopakuj pod novým ID. |
| `hotel_overview_get` | čtení | — | Přehled podle práv. Snídaně dnes a zítra v Praze, otevřené závady, nové ztráty i nálezy a zásoby po jednotkách. Nedostupné karty uvádí unavailable. |
| `hotel_process_log_get` | čtení | — | Otevři chráněný provozní protokol Hotelu ve vlastnickém CML. Volitelné ref omezí zobrazení na korelaci požadavku. Protokol ověřuje CML při otevření. |
| `hotel_smtp_get` | čtení | — | Nastavení CML. Načti cílové připojení SMTP bez hesla. |
| `hotel_smtp_status` | čtení | — | Nastavení CML. Načti dostupnost a poslední výsledek SMTP bez surového textu chyby poskytovatele. |
| `hotel_whatsapp_get` | čtení | — | Nastavení CML. Načti čas, příjemce, revizi a stav posledního souhrnu snídaní. |
| `hotel_whatsapp_preview` | čtení | — | Nastavení CML. Ověř v BetterHotelu náhled zítřejšího souhrnu bez odeslání. |
| `hotel_cml_request_review` | zápis | `ref`, `action` | Pouze pro vlastníka v CML. Zkontroluj žádost ChatGPT a její argumenty, zruš ji nebo výslovně povol jediné provedení a předání výsledku původní relaci. Vyžaduje poslední potvrzovací kód z kontroly. |
| `hotel_locale_set` | zápis | `operation_id`, `locale` | Ulož jazyk vlastního členského profilu v CML. Výsledek ověř přes hotel_locale_get. |
| `hotel_smtp_configure` | zápis | `operation_id`, `from_email`, `host`, `port`, `username`, `use_tls`, `use_ssl` | Nastavení CML. Ulož kompletní připojení SMTP. Nové heslo vkládá výhradně chráněný klient mimo chat. Pro jiný server, účet nebo zabezpečení je povinné. Použij nové ID i při pouhé výměně hesla. |
| `hotel_smtp_sender_set` | zápis | `operation_id`, `from_email` | Nastavení CML. Změň odesílatele uloženého SMTP. Pro celé připojení použij hotel_smtp_configure. |
| `hotel_smtp_test` | zápis | `operation_id`, `recipient` | Nastavení CML. Odešli skutečný zkušební e-mail. Přijetí serverem nepotvrzuje doručení. |
| `hotel_whatsapp_set` | zápis | `operation_id`, `schedule` | Nastavení CML. Ulož rozvrh a příjemce denního WhatsAppu s aktuální revizí. Zapnutí povolí následné automatické zprávy. |

## Pokoje a úklid

| Nástroj | Režim | Povinné vstupy | Použití |
|---|---|---|---|
| `housekeeping_board_list` | čtení | `day` | Přehled úklidu včetně pobytů, hostů, blokací, požadavků a poznámek. Filtruj patrem a částí čísla pokoje. Pokračuj přes next_after_room_id. Stav úklidu je živý. Pro nové načtení pobytů i blokací do 45 s od minulého dotazu zvol fresh. Bez hostů použij housekeeping_rooms_list. |
| `housekeeping_room_get` | čtení | `day`, `room_id` | Přečti stav a blokace pokoje. include_reservations přidá podklady k pobytům. |
| `housekeeping_rooms_list` | čtení | `day` | Přečti stavy pokojů a součty pobytů. Pokračuj pomocí next_after_room_id. Stav úklidu je živý. Pro nové načtení pobytů i blokací do 45 s od minulého dotazu zvol fresh. |
| `housekeeping_status_list` | čtení | — | Rychle přečti současné stavy úklidu všech pokojů včetně čísel a pater. Bez hostů a pobytů. Stav úklidu neurčuje obsazenost. Pro pobyty použij housekeeping_board_list. |
| `housekeeping_amenity_set` | zápis | `operation_id`, `day`, `room_id`, `reservation_id`, `kind`, `action`, `version` | Přidej, označ nebo odeber ruční ikonu psa či postýlky. state patří k set_state. |
| `housekeeping_requirement_confirm` | zápis | `operation_id`, `day`, `room_id`, `reservation_id`, `kind`, `quantity`, `version` | Potvrď připravenou postýlku nebo psy u konkrétní rezervace a verze. |
| `housekeeping_room_status_set` | zápis | `operation_id`, `day`, `room_id`, `status`, `expected_status` | Změň stav úklidu pokoje. Použij aktuální housekeeping_status_key. |

## Snídaně

| Nástroj | Režim | Povinné vstupy | Použití |
|---|---|---|---|
| `breakfast_daily_export` | čtení | `day` | Vrať odkaz na aktuální denní PDF snídaní v přihlášeném CML. |
| `breakfast_day_get` | čtení | `day` | Přečti vydané a zbývající porce za celý den a stránku objednávek. Pokračuj pomocí next_after a revision. Při změně revize začni znovu. |
| `breakfast_lighting_get` | čtení | — | Zjisti stav světel snídaní v KájovoSmart a aktuální revision pro změnu. Jen podepsané CML. |
| `breakfast_order_get` | čtení | `order_id` | Přečti snídani a updated_at. include_reservations přidá pobyty, hosty, zemi a diety včetně verzí. |
| `breakfast_service_list` | čtení | `day` | Denní výdej včetně hostů, počtů podle věku, diet pobytů, poznámek a verzí pro změny. Pokračuj přes next_after a revision. Při změně revize začni znovu. Pro součty bez osobních údajů použij breakfast_day_get. |
| `breakfast_diet_set` | zápis | `operation_id`, `order_id`, `reservation_id`, `version`, `kind`, `enabled` | Nastav dietu ověřené rezervace. Její ID a verzi zjisti v detailu objednávky. |
| `breakfast_lighting_set` | zápis | `operation_id`, `change` | Nastav fyzická světla snídaní podle active a poslední revision. Jen podepsané CML. Stav příkazu je v lighting.status. Při nejistotě čti účtenku a stav světel. |
| `breakfast_order_create` | zápis | `operation_id`, `day`, `room_number`, `guest_name`, `guest_count` | Založ ruční objednávku snídaně pro den a pokoj. |
| `breakfast_order_delete` | zápis | `operation_id`, `order_id` | Smaž jednu objednávku podle ID z hotelového přehledu. |
| `breakfast_order_update` | zápis | `operation_id`, `order_id`, `expected_updated_at`, `changes` | Změň objednávku. Použij updated_at z detailu nebo breakfast_service_list. Diety mají vlastní nástroj. |
| `breakfast_orders_delete` | zápis | `operation_id`, `start_day` | Smaž objednávky snídaní za den nebo uzavřený interval. |
| `breakfast_orders_reactivate` | zápis | `operation_id`, `day` | Přepni vydané snídaně zadaného dne zpět na čekající. |

## Ztráty a nálezy

| Nástroj | Režim | Povinné vstupy | Použití |
|---|---|---|---|
| `lost_found_get` | čtení | `item_id` | Přečti popis, stav a fotografie. include_handover přidá údaje o převzetí. |
| `lost_found_list` | čtení | — | Najdi ztráty nebo nálezy podle dne události, stavu a pokoje. search hledá i v popisu a předání. Pokračuj pomocí next_before_id. |
| `lost_found_photo_get` | čtení | `item_id`, `photo_id` | Vrať odkaz na vybraný náhled nebo původní fotografii v přihlášeném CML. |
| `lost_found_create` | zápis | `operation_id`, `item` | Založ ztrátu nebo nález. Nový nález spouští oznámení přes WhatsApp. Stav ověř přes lost_found_get. |
| `lost_found_delete` | zápis | `operation_id`, `item_id` | Smaž jeden záznam a ukonči jeho čekající oznámení podle pravidel Hotelu. |
| `lost_found_photo_add` | zápis | `operation_id`, `item_id`, `file` | Připoj jednu fotografii k záznamu. U nálezu se fotografie předává i přes WhatsApp. |
| `lost_found_update` | zápis | `operation_id`, `item_id`, `expected_updated_at`, `changes` | Změň údaje záznamu. Použij aktuální updated_at z detailu. |

## Závady

| Nástroj | Režim | Povinné vstupy | Použití |
|---|---|---|---|
| `issue_get` | čtení | `issue_id` | Přečti popis závady, přiřazení, průběh a seznam fotografií. |
| `issue_list` | čtení | — | Najdi závady podle pokoje, stavu či priority. search hledá i v popisu, místě a přiřazení. Pokračuj pomocí next_before_id. |
| `issue_photo_get` | čtení | `issue_id`, `photo_id` | Vrať odkaz na náhled nebo původní fotografii závady v přihlášeném CML. |
| `issue_create` | zápis | `operation_id`, `issue` | Založ závadu s názvem a místem. Popis a fotografie lze doplnit. |
| `issue_delete` | zápis | `operation_id`, `issue_id` | Smaž záznam závady podle ID. |
| `issue_photo_add` | zápis | `operation_id`, `issue_id`, `file` | Připoj fotografii k vybrané závadě. Limit jsou tři fotografie. |
| `issue_update` | zápis | `operation_id`, `issue_id`, `expected_updated_at`, `changes` | Uprav údaje nebo stav závady podle updated_at z detailu. |

## Sklady a objednávky

| Nástroj | Režim | Povinné vstupy | Použití |
|---|---|---|---|
| `inventory_card_get` | čtení | `warehouse`, `card_id` | Přečti skladový doklad a stránku řádků. Pokračuj pomocí lines.next_id. |
| `inventory_cards_list` | čtení | `warehouse` | Najdi skladové doklady, případně jen zvolený typ. Pokračuj pomocí next_id. |
| `inventory_egg_order_latest` | čtení | — | Přečti poslední vlastní objednávku vajec. Oba sklady v CML sdílejí historii odeslání. |
| `inventory_egg_order_status` | čtení | `order_id` | Ověř odeslání podle původního ID objednávky vajec. Nový e-mail nevytvoří. |
| `inventory_item_activity` | čtení | `warehouse`, `item_id` | Přečti historii změn skladové položky. Pokračuj pomocí next_id. |
| `inventory_item_get` | čtení | `warehouse`, `item_id` | Přečti přesný stav, jednotku a minimum jedné skladové položky. |
| `inventory_items_list` | čtení | `warehouse` | Najdi skladové položky podle názvu. below_minimum odpovídá filtru Pod minimem v CML. low_stock zahrne i rovnost. Pokračuj pomocí next_id. |
| `inventory_movement_get` | čtení | `warehouse`, `movement_id` | Přečti skladový pohyb, označení dokladu a poznámku. |
| `inventory_movements_list` | čtení | `warehouse` | Filtruj pohyby podle položky, typu a textu v názvu, čísle dokladu, referenci či poznámce. Pokračuj přes next_id jako before_id. |
| `inventory_pictogram_get` | čtení | `warehouse`, `item_id` | Vrať odkaz na náhled nebo originál piktogramu v přihlášeném CML. |
| `inventory_stocktake_pdf` | čtení | `warehouse` | Vrať odkaz na aktuální inventurní PDF vybraného skladu v přihlášeném CML. |
| `inventory_card_create` | zápis | `warehouse`, `operation_id`, `card` | Ulož příjemku, výdejku nebo odpis s vybranými položkami v jednom dokladu. |
| `inventory_card_delete` | zápis | `warehouse`, `operation_id`, `card_id` | Smaž skladový doklad podle ID a vrať jeho pohyby. |
| `inventory_egg_order_submit` | zápis | `operation_id` | Odešli objednávku 180 vajec. Při opakované objednávce potvrď předchozí ID a nový den. |
| `inventory_item_create` | zápis | `warehouse`, `operation_id`, `item` | Založ skladovou položku s jednotkou, počátečním stavem a minimem. |
| `inventory_item_delete` | zápis | `warehouse`, `operation_id`, `item_id` | Smaž skladovou položku bez historie pohybů nebo dokladů. |
| `inventory_item_update` | zápis | `warehouse`, `operation_id`, `item_id`, `expected_updated_at`, `changes` | Uprav údaje položky podle updated_at. Změnu množství zaeviduj jako pohyb. |
| `inventory_movement_add` | zápis | `warehouse`, `operation_id`, `item_id`, `movement` | Zaúčtuj příjem, výdej nebo odpis jedné položky. Příjem vyžaduje číslo dokladu. |
| `inventory_movement_delete` | zápis | `warehouse`, `operation_id`, `item_id`, `movement_id` | Vrať samostatný skladový pohyb. Pro pohyb z dokladu použij smazání dokladu. |
| `inventory_pictogram_set` | zápis | `warehouse`, `operation_id`, `item_id`, `file` | Nahraj nebo nahraď piktogram vybrané skladové položky. |

## KájovoRecepce

| Nástroj | Režim | Povinné vstupy | Použití |
|---|---|---|---|
| `reception_panel` | čtení | `section` | Přehled recepce pro dnešek. Snídaně jsou na zítřek, nálezy bez kontaktu. |
| `reception_receipt` | čtení | `subject`, `operation_id`, `kind` | Ověř uložení konkrétního výsledku recepčního bez opakování zápisu. |
| `reception_service_context` | čtení | `selection` | Znovu ověř aktuální pobyt a zjisti aktivní pokojské pro zprávu CML. |
| `reception_contact` | zápis | `subject`, `item_id`, `contact` | Zaznamenej pokus recepčního o kontakt. Nález nevracej a nikoho nekontaktuj. |
| `reception_diet` | zápis | `subject`, `order_id`, `selection` | Změň dietu jednoho hosta od zítřka do konce stejného pobytu. |
