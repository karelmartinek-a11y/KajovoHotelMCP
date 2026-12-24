# SSOT scope and status

## Autorita

- Produkční zdrojový kód, aktivní workflow a ověřený runtime jsou nejvyšší zdroj pravdy.
- Current-state dokumentace v `docs/` popisuje jen aktivní web, admin, API, CI a deploy řetězec.
- Pokud se dokumentace rozchází s kódem nebo runtime, opravuje se dokumentace, ne funkční produkční kód.

## Závazné current-state soubory

- `docs/SSOT_CURRENT.md`
- `docs/current-state-manifest.yaml`
- `docs/Kajovo_Design_Governance_Standard_SSOT.md`
- `docs/rbac.md`
- `docs/how-to-run.md`
- `docs/testing.md`
- `docs/voice-core.md`
- `docs/how-to-deploy.md`
- `docs/ci-gates.md`
- `docs/release-checklist.md`

## Mimo rozsah

- Historické audity, cutover plány, migrační poznámky a jednorázové reporty nejsou current-state autorita.
- Android release chain, APK workflow a parity pravidla nejsou součástí aktivního webového provozu.

Voice Core ukládá ciphertext pod samostatným `KAJOVO_API_VOICE_MASTER_KEY`. Volitelný stejnojmenný GitHub secret se přenáší pouze do API runtime; chybějící hodnota nepřepisuje existující serverový master klíč. Jeho změna vyžaduje opětovné zadání OpenAI klíče nebo naplánovanou migraci ciphertextu. Pouhé vytvoření pracovní větve funkci nenasazuje; hlasový smoke v CI není placený. Viz [Voice Core](voice-core.md).


## Nasazení API a administrace v CML

GitHub Actions pro testy a nasazení zůstávají vypnuté. Ověř aktuální
`main` v povoleném vývojovém prostředí a nasaď přes SSH podle [AGENTS.md](../AGENTS.md).
Trailer
`Hotel-Deploy-Scope: api-admin` omezuje výměnu na API/admin bez restartu webu,
PostgreSQL nebo ostatních služeb. Úplný chráněný snapshot používá stávající
Docker přístup deploy účtu, bez změny sudo, skupin, ACL či práv konfigurace.
Přesný mechanismus, odmítnuté stavy a matice dopadů jsou v
[DEPLOY_AUTOMATION.md](DEPLOY_AUTOMATION.md).

Pomocný nespouštěný snapshot kontejner přepisuje zděděné Compose project/service labely na prázdné; výměna API jej nesmí převzít ani odstranit. Docker test ověřuje skutečnou Compose výměnu i GC.

Snapshot runtime má po celou výměnu API vlastní dočasný image tag a nespouštěný kontejner; tag drží adresovatelnost původního image při přesměrování build tagu a kontejner jej chrání před image GC. EXIT trap odstraní oba dočasné objekty.

### Čtecí přejímka správy Hotelu v CML

Správcem Hotelu je hlavní správce KájovoCML. V jeho ověřené relaci otevři
`/#hotel` a zkontroluj „Hotel · přehled správce“, provozní údaje a přístupné
agendy. V téže správní roli otevři `/#users` a ověř načtení seznamu a akcí
správy účtů. Při čtecí kontrole žádnou změnu neprováděj.

CML podepisuje požadavky na profily a konkrétní účty. Zachovej omezení cest
v `app/security/cml_web.py`. Samostatný přihlašovací skript původního portálu
`verify_live_admin_users_smoke.mjs` se při přejímce CML nepoužívá. Nevytvářej
další správcovský účet a nepředávej Hotelu heslo ani přihlašovací token CML.
Bez ověření musí veřejné rozhraní správu účtů odmítnout.

### Ověření rozsahu při úpravě importů a testů Hotelu

Změna `74ebe9fb` upravuje jen importy API, jeho testy, prohlížečové
testy administrace a dokumentaci. Všechny cesty z rozsahu od `15469a3c`
ověř pomocí `select_scope` před nasazením. Pro tento rozsah platí
`Hotel-Deploy-Scope: api-admin`. V administraci se ověřuje přístup
ke čtení uživatelů bez založení účtu, resetu hesla nebo odeslání e-mailu.
Čistě technická úprava nemění pravidla směn, snídaní ani oprávnění.
Pokud se změnil základ nebo obsah nasazení, vyhodnoť rozsah znovu.

Při sestavení porovnej zdroj s obsahem běžícího kontejneru včetně
připojených souborů. Před výměnou zachovej jejich zdroje, soubory Compose,
svazky a možnost návratu. Po výměně porovnej skutečně načtené soubory
se sestaveným artefaktem. Starší připojený soubor může zakrýt obsah image.
