# Automatické ověření API/admin deploye

Pro [kontrolu přístupu](CML3.md) spusť z Macu `ops/cml3 probe` a `python3 scripts/github_deploy_via_ssh.py check-helper`. Starší jméno skriptu zůstalo kvůli kompatibilitě. Používá pouze `CML3-dev` a místní `cml3-sudo`. Nasazovací klíč, heslo a adresu z nastavení GitHubu nepřebírá. Ověření přístupu nespouští úklid ani přepnutí. U balíčků s vlastní podepsanou konfigurací Compose zachovej odpovídající plán, připojené soubory a svazky. Při návratu ověř přesný zdroj původní konfigurace.

Aktuální pravidlo je v [AGENTS.md](../AGENTS.md). Testy a přejímka
artefaktu probíhají na developerském PC. GitHub workflow testů a navázaného
automatického produkčního nasazení jsou vypnuté. Popis níže slouží jako
reference validačních příkazů a provozních ochran.

Z developerského Macu publikuj otestovaný commit na GitHub `main`.
Archiv vytvoř ze stejného commitu příkazem `git archive --format=tar.gz --output "$RELEASE_ARCHIVE" "$DEPLOY_SHA"`.
Před prvním vzdáleným krokem ověří `scripts/github_deploy_via_ssh.py deploy`
původ repozitáře, HEAD, obsah archivu a aktuální SHA na GitHubu.
Archiv přenáší Mac přímo přes SSH. Server pracuje jen s přeneseným archivem.
GitHub Actions se k nasazování nepoužívají.

API/admin větev `infra/ops/deploy-production.sh` před buildem uloží neměnné
`sha256:` ID právě běžícího API image a použije stejný image pro oba snapshoty.
Změna tagu během buildu proto nemění měřicí prostředí. Dočasný kontejner
ve stavu `created` drží původní image proti garbage collection i po výměně API.
Zděděné Compose project/service labely jsou prázdné, aby jej Compose při výměně API nepřevzal ani neodstranil.
Nikdy se nespouští a EXIT trap jej odstraní při úspěchu i při selhání.
Samotné neměnné ID image není ochrana proti jeho odstranění.

`protected_runtime_snapshot.py --docker-image <immutable-id>` načítá veřejná
systemd metadata přes deploy účet. Soubory hashují standardní Python knihovny
v dočasném Docker kontejneru přes již existující Docker oprávnění téhož účtu.
Kontejner má `--network=none`, `--read-only`, `--cap-drop=ALL`,
`no-new-privileges`, omezení procesů/paměti/CPU a pevný seznam read-only bind
mountů bez rekurzivních submountů. Nemá Docker socket, zapisovatelný hostový mount
ani přístup k databázovým volumes. Účet, sudo, skupiny, ACL, Nginx a práva
chráněných souborů se nemění. Privátní obsah neopouští pomocný proces; výstupem
jsou pouze hashe, identity symlinků, seznam připojených kořenů a systemd metadata.

Snapshot zahrnuje Nginx konfiguraci, definice a drop-in soubory chráněných služeb,
aktuální release identity a jejich vyjmenované konfigurace/kód. Absolutní symlinky
zachovávají původní cesty; únik mimo připojené kořeny je chyba. Chybějící historická
cesta je explicitně `absent`. Nepřístupná cesta není absence: neúplná evidence,
neplatný JSON, chyba Dockeru nebo odlišné snapshoty zastaví deploy. Porovnávají
se také ID, image a čas startu chráněného webového a PostgreSQL kontejneru.

Po migraci a výměně pouze API/admin se ověřuje zdraví obou služeb a úplná shoda
snapshotů. Evidence je uložená v `artifacts/deploy-runtime/protected-before.txt`,
`protected-after.txt` a `latest.json` s `protected_runtime=complete_unchanged`
a `snapshot_transport=docker_readonly`. Nejde o náhradu aplikací spravovaných
mimo hotelový release ani o oprávnění měnit jejich data.

HTTP health kontrola zahazuje tělo do `/dev/null`, nemá společný zapisovatelný
soubor v `/tmp` a vyžaduje úspěšný curl transport i očekávaný status. HTTP 200
s přerušeným přenosem není úspěšná kontrola. Chybové tělo se nevypisuje.

Staré release zdrojové stromy se vybírají jen mezi skutečnými adresáři s přesným
40místným Git SHA; nejnovější zůstává. Symlinky a neznámé adresáře se nemažou.
Pokud minulý root deploy vytvořil neveřejný `artifacts/` pod starým releasem,
cleanup jej vyprázdní pomocí stávajícího API image bez sítě a capabilities,
s jediným zapisovatelným mountem přesně tohoto starého metadata adresáře.
Práva ani vlastnictví se nemění. Deploy účet pak odstraní prázdný adresář a
zbytek starého zdrojového stromu. Ostatní chyby oprávnění deploy zastaví.
Databázové a mediální volumes ani běžící image nejsou cílem úklidu.

## Dokončení a opakování běhu

Úspěch znamená dokončený GitHub deploy pro úspěšné CI aktuálního `main` SHA,
shodný nasazený commit a runtime artefakt s dokončenými kontrolami. Zdravé API
po částečném deployi samo o sobě neprokazuje úspěch celého workflow.
Při selhání kontrol oprav příčinu v repozitáři a nech nový push projít celým
CI → deploy řetězcem. Ruční root dokončení ani změna oprávnění nenahrazují
ověření automatické cesty. Pokud `main` posune souběžná změna, přijmi nový
commit jako základ a ověř navazující aktuální release; nevracej starý stav.

## Matice dopadů

| Kategorie | Rozhodnutí |
| --- | --- |
| Produkční zdroje | aktualizovat deploy/snapshot, cleanup starých artefaktů a HTTP kontrolu; aplikační chování beze změny |
| Testy | aktualizovat shell/protokolové regrese, přidat skutečný Docker test privátní konfigurace, read-only mountu, neúplné evidence, úklidu root artefaktů a zachování image při GC |
| CI/gates | doplnit Docker scénář do stávajícího api-runtime-image jobu, zachovat úplný validate plán |
| Dokumentace | aktualizovat deploy runbook a tento kontrakt |
| Komentáře | popsat úplný automatický snapshot bez požadavku na ruční root měření |
| AGENTS | aktualizovat závaznou hranici existujících oprávnění a odmítnutí neúplného snapshotu |
| Fixtures/texty | syntetické neveřejné soubory a symlinky pouze v izolovaném testu; UI beze změny |
| Build/OpenAPI/deploy | ověřit automatický GitHub release; OpenAPI, klient a UI nemají změněný kontrakt |

Snapshot runtime má po celou výměnu API vlastní dočasný image tag a nespouštěný kontejner; tag drží adresovatelnost původního image při přesměrování build tagu a kontejner jej chrání před image GC. EXIT trap odstraní oba dočasné objekty.

## Produkční ověření frontendových změn

`select_users_smoke_mode` určuje pro omezené frontendové změny a datovou projekci v housekeeping.py/housekeeping_reservations.py režim `read-only`. Uživatelský smoke pak ověří autentizaci, obnovu relace a čtení seznamu bez založení uživatele a implicitního onboardingového SMTP. Ostatní aplikační API změny a neznámé zdroje zachovávají plný režim; prázdný seznam není výjimka. Volba neomezuje full deploy, kontroly TLS/runtime artefaktu ani čtení pokojů a snídaní. Lokální a CI testy uživatelských zápisů zůstávají v izolovaném testovacím prostředí.
