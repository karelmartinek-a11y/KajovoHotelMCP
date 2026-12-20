# KájovoRecepce v Hotelu

Sekce Hotelu rozpozná podepsané oprávnění hotel.recepce. Administrátor používá stávající CML přihlášení. Profil se nevytváří podle shody jmen. Zapnutí volby v centrální správě vyžaduje nejprve nasadit podporu grantu v Hotelu.

Přehledy a formuláře jsou pod api/v1/recepce. Přístup do sekce používá ověřenou identitu CML. Výsledek pokusu u nálezu zachová aktuální stav předmětu. Odeslání požadavku na pokojskou vyžaduje dokončenou integraci v CML. Čas stavu pokoje se zaznamená po ověření zápisu. U starých stavů je neznámý. Přehled v MCP vystavuje status_entered_at u ověřeného shodného stavu.

Migrace 0056_reception přidává časy stavů a první potvrzený pokus o kontakt. 0057_guest_diets přidává historii diet osoby v rámci pobytu. Diety pro kuchyň se počítají z ověřených identifikátorů v záznamu objednávky. Staré údaje bez vazby nelze měnit za osobu. Další synchronizace doplní vazby, pokud je poskytuje zdroj. Bez mléka a bez laktózy jsou samostatné pojmy. Změny jsou účinné od zítřka a nepřenášejí se do jiné rezervace.

Před návratem odebrat novou volbu v CML. Vrátit původní obraz a všechny jeho Compose soubory. Přidané tabulky ponechat kvůli uchování historie. Nepouštět destruktivní downgrade nad ostrými daty. Připojení Windows vyžaduje samostatný omezený profil MCP. Stávající grant Flow ani uživatelský web nesmí nahrazovat strojovou identitu.
