import {translations} from './translations.js';
const languageOrder = ["cs", "en", "uk", "ml"];
const fragment = new URLSearchParams(location.hash.slice(1));
const chosen = fragment.get('lang') ?? navigator.language.split('-')[0];
const locale = languageOrder.includes(chosen) ? chosen : 'cs';
const t = source => translations[source]?.[languageOrder.indexOf(locale)-1] ?? source;
document.documentElement.lang = locale;
document.title = t(document.title);
document.querySelector('h1').textContent = document.title;
const select = document.createElement('select');
select.setAttribute('aria-label', t('Jazyk'));
const names = {cs:'Čeština',en:'English',sk:'Slovenčina',de:'Deutsch',hi:'हिन्दी',uk:'Українська',ml:'മലയാളം'};
for (const code of languageOrder) select.add(new Option(names[code],code,false,code===locale));
select.addEventListener('change', () => {
  fragment.set('lang',select.value);
  history.replaceState(null,'','#'+fragment);
  location.reload();
});
document.querySelector('h1').after(select);
const button = document.getElementById("connect");
button.textContent = t("Povolit připojení");
const status = document.getElementById("status");
const scope = document.getElementById("requested-scope");
const ticket = new URLSearchParams(location.hash.slice(1)).get("ticket");

async function consent(action) {
  const response = await fetch("/sections/hotel/oauth/consent", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({ticket, action}),
  });
  if (!response.ok) throw new Error(t("Připojení vypršelo nebo se ho nepodařilo povolit."));
  return response.json();
}

async function showScope() {
  try {
    if (!ticket) throw new Error(t("Chybí žádost o připojení."));
    const {scopes, client} = await consent("inspect");
    const labels = {
      "breakfast:read": t("čtení snídaní"), "breakfast:write": t("změny snídaní"),
      "lost_found:read": t("čtení ztrát a nálezů"), "lost_found:write": t("změny ztrát a nálezů"),
      "issues:read": t("čtení závad"), "issues:write": t("změny závad"),
      "housekeeping:read": t("čtení pokojů a úklidu"), "housekeeping:write": t("změny úklidu a přípravy pokojů"),
      "inventory_snidane:read": t("čtení Skladu Snídaně"), "inventory_drogerie:read": t("čtení Skladu Drogerie"),
      "inventory_snidane:write": t("změny ve Skladu Snídaně"), "inventory_drogerie:write": t("změny ve Skladu Drogerie"),
    };
    scope.textContent = t("ChatGPT žádá o: ").replace("ChatGPT", client === "MailAI" ? "MailAI" : "ChatGPT") + scopes.map(value => labels[value]).join(", ") + ".";
    button.disabled = false;
  } catch (error) {
    status.textContent = error.message;
  }
}

button.addEventListener("click", async () => {
  button.disabled = true;
  try {
    const {redirect} = await consent("approve");
    const callback = new URL(redirect);
    const mailAI = callback.origin === "http://127.0.0.1:39761" && callback.pathname === "/mailai/callback" && !callback.username && !callback.password && !callback.hash;
    if (!mailAI && callback.origin !== "https://chatgpt.com") throw new Error(t("Návratová adresa není platná."));
    const link = document.createElement("a");
    link.href = callback.href;
    if (mailAI) link.target = "_top";
    link.textContent = t("Dokončit připojení v ChatGPT").replace("ChatGPT", mailAI ? "MailAI" : "ChatGPT");
    status.replaceChildren(link);
  } catch (error) {
    status.textContent = error.message;
    button.disabled = false;
  }
});

void showScope();
