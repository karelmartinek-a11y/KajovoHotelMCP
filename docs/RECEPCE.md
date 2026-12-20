# KájovoRecepce

Nové čtecí cesty sekce Hotelu pod api/v1/recepce jsou rooms pro dnešek, breakfast pro zítřek a finds pro nové nálezy. Platí Europe/Prague. CML musí ověřit účet a podepsat grant hotel.recepce. Místní pracovní role bez grantu nestačí. Původní přístupy do modulů zůstávají oddělené.

Bez změny schématu. Hotel předchází zapnutí volby v CML. Před návratem odstraň přidělená oprávnění v CML a vrať katalog, až poté vrať Hotel. Testy test_cml_identity.py zahrnují izolované HTTP požadavky. Živý přístup a načtení provozních údajů nebyly ověřeny.
