# Přístup do Hotelu přes KájovoCML

## Matice dopadů před úpravou

| Oblast | Rozhodnutí |
|---|---|
| Provozní zdroje | Aktualizovat registraci tras, identitu služeb, kontrolu souhlasu a výběr adresátů v CML. |
| Testy | Aktualizovat testy skutečného vstupu SDK a webové hranice. Ověřit odebrání práv a výpadek autority. |
| Kontroly | Ověřit stávající sady Hotelu a CML v izolaci, včetně aktivních konzumentů. |
| Dokumentace | Aktualizovat pravidla přístupu, provozní předání a kontrakty. |
| Komentáře | Odstranit tvrzení, že Hotel rozhoduje o adresátech. |
| Pokyny | Aktualizovat dodatky obou projektů a zachovat společná pravidla. |
| Příklady a data | Aktualizovat syntetické identity. Ověřit beze změny formuláře a překlady. |
| Vydání | Oddělit předání HTTP od úloh na pozadí. Ověřit beze změny sestavení archivních klientů. |

## Provozní kontrakt

Web přijímá podepsané požadavky CML. Členovi určuje moduly konkrétní grant. Rozvinutí starého společného skladu zajišťuje CML. Jazyk je osobní preference. Vytvoření profilu vyžaduje smlouvu CML. Uživatelé, hesla, zařízení a volba práv patří CML. Historické tabulky zůstávají pro návaznost dat. Nativní přihlášení je dostupné jen při izolovaném režimu test. Pro staré klienty se z tohoto režimu generuje samostatné vývojové schéma. Skutečné OpenAPI běžného procesu žádné nativní přihlášení neobsahuje.

Pro přímé MCP rozhoduje nástroj CML hotel_authorize. Volá ho oficiální SDK s úzce vymezeným klientem kajovohotel-access na kanonické adrese CML. Dočasně se uchovává jen přístupové pověření služby. Každý požadavek vyžaduje nové rozhodnutí. Výpadek CML neuděluje oprávnění. Připojení vlastníka vyžaduje původní souhlas a shodnou epochu CML i při obnově. Změna epochy vyžaduje nový souhlas. Recepce a Flow mají vlastní přístup. Osobní úkony Recepce navíc vyžadují aktuální oprávnění předaného účtu k recepci. Ověření relace konkrétního člověka obstarává server Recepce.

Původní účtenky mají společný klíč vlastníka a dřívějšího Flow. Neobsahují spolehlivou informaci o původu. Vlastník si ponechává přístup. Flow při shodě původního ID vrátí nejistý výsledek bez obsahu účtenky a bez opakování. Další pokusy vede pod vlastní identitou.

## Předání provozu

Nejdříve ověř vydání CML a jeho klienta. Při prvním přechodu zafixuj aktuální epochy pro stará pověření v HOTEL_LEGACY_OWNER_EPOCH, HOTEL_LEGACY_KAJOVOFLOW_EPOCH a HOTEL_LEGACY_KAJOVORECEPCE_EPOCH. Tyto hodnoty při dalším nasazení neobnovuj. Nová pověření mají vlastní epochu. Soubor /run/hotel-authority připoj pouze pro čtení. Žádné údaje pro místního správce API nepotřebuje.

Spusť novou kopii proti již připravenému schématu. HOTEL_WORKER_GATE označuje cestu k souboru v adresáři určeném jen tomuto vydání. Dokud soubor nevznikne, proces obsluhuje HTTP bez inicializace databází a plánovačů. Ověř připravenost, pod zámkem přepni Nginx po kontrole konfigurace a nech doběhnout předchozí požadavky. Aktivuj plánovače až po zastavení původního procesu. Při návratu zachovej jediného zpracovatele a aktuální data. Před vyřazením vydání zkontroluj všechny zdroje svazků, připojené soubory a runtime_guard.

## Pověření při předání z Recepce

CML vystaví doklad na 30 sekund pro subjekt, účel, druh a UUID operace. Doklad pouze na čtení neopravňuje k zápisu. Hotel jej předá zpět CML při každém pokusu i při čtení účtenky. Samotné jméno neopravňuje. Flow má oddělené účtenky pod service:kajovoflow. Před nasazením Hotelu ověř CML s reception_proof a kompatibilní server Recepce. Zachovej původní procesy do předání provozu a použij společné přepnutí proxy.

## Přístupy

Účelový klient kajovohotel-runtime má samostatnou identitu připojenou jen pro čtení. Přesné sloty, účely a cíle obsahuje app/security/hotel_library.py. KájovoCML Secrets Library rozhoduje při použití o přístupu k BetterHotelu, světlům, vajíčkům, oběma druhům oznámení a SMTP. Jen SMTP umožňuje verzovanou změnu, po zápisu se porovnává uložená konfigurace. Starý záznam SMTP slouží pro historii výsledku zkoušky. Lokální soubory integrací se v produkčním režimu nepoužívají.

## Přerušené čtení

U přerušeného čtení lze jednou načíst tutéž stránku se stejným kurzorem. Pouze při čtení stránky lze rovněž jednou obnovit HTTP 408, 500, 502, 503 nebo 504 bez Retry-After. Při skupině výjimek musí být přechodné všechny její složky. Doménové odmítnutí, limit, odmítnutí autorizace a neověřený zápis se neopakují. Pro korelaci slouží identifikátor auditu BetterHotelu a kód bez těla odpovědi.

O přerušení musí být jasno nejpozději do 50 s od začátku čtení stránky. Druhý pokus trvá nejvýše 45 s a jeho limit se zkrátí podle času zbývajícího do 100 s od začátku stránky včetně obnovení pověření. Limit se týká jednotlivé stránky. Celý přehled může vyžadovat více stránek.
