# Údržba zdrojů Hotelu po přesunu na CML3

| Oblast | Postup | Odůvodnění |
|---|---|---|
| Produkční aplikace | Ověřit beze změny | Zprávy patří CML. Migrace 0054 převádí hlášení do závad. Webové cesty se neobnovují. |
| Testy | Aktualizovat | V navigaci ověřit přesné moduly dle rolí a absenci původních cest. Odstranit testy vyřazeného hlasového hostitele. |
| Validace | Ověřit beze změny | Zachovat kontrolu rozměrů dlaždic a kontrolu oprávnění. |
| Dokumentace | Aktualizovat | Odkázat na přesný stav hlasových balíčků před odstraněním. Zachovat návod pro staging. |
| Poznámky | Odstranit | Samostatné staré protokoly se nevztahují k novému sestavení. |
| Pokyny | Aktualizovat | Sjednotit popis zápatí s přenosem zpráv do CML. |
| Testovací data | Odstranit | Verze testovací databáze v Gitu není vstupem žádné současné sady. |
| Sestavení | Aktualizovat | Zámek Pythonu pro podporované verze. API a kontrakty zůstávají stejné. |

Odložené chybové hlášení v pomocném nástroji pro kódování musí zachytit text výjimky ještě před návratem do smyčky GUI.

## Rozměry referenčních dlaždic

[Změna reference na 132 px](https://github.com/karelmartinek-a11y/KajovoHotelMCP/commit/8fbeb9f3) platí pro čtyři řádky rezervace s vlajkou vysokou 18 px. Referenční komponenta používá pro věkové počty stejnou základní šířku 14 px jako samostatné rozhraní CML. Kontrola ověřuje samostatně ikonu, počet číslic, rozměr písma a vzájemné překrytí. Produkční sekce čte soubory v `apps/kajovo-hotel-api/app/web_ui`.

Cesta `historical/voice-packages/` je v deklaraci nadále vyhrazena pro archiv podle KájovoMCPDevelopers. Zdroj hlasu se v této cestě nevydává.
