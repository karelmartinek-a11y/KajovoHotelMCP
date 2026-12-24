import { expect, test, type APIRequestContext } from '@playwright/test';
import { getAdminCredentials } from '../test-admin-credentials';

test('uživatelé mají oddělený editor, validace, zachování konceptu a responzivní seznam', async ({ page, request }) => {
  const credentials = getAdminCredentials();
  expect((await request.post('/api/auth/admin/login', { data: credentials })).ok()).toBeTruthy();
  const state = await request.storageState();
  await page.context().addCookies(state.cookies);
  const csrf = state.cookies.find((cookie) => cookie.name === 'kajovo_csrf')!.value;
  const email = `ui-${Date.now()}@example.com`;
  const created = await request.post('/api/v1/users', { headers: { 'x-csrf-token': csrf }, data: { first_name: 'Alexandra', last_name: 'Velmi Dlouhé Příjmení Pro Kontrolu', email, roles: ['pokojská', 'recepce', 'snídaně'] } });
  expect(created.status()).toBe(201);
  const user = await created.json();
  try {
    await page.goto('/admin/uzivatele');
    await expect(page.locator('.k-wordmark-mark')).toHaveAttribute('src', /kajovo-hotel_mark\.svg$/);
    await expect(page.locator('.k-wordmark-name')).toContainText('KájovoHotel');
    const row = page.getByRole('row').filter({ hasText: email });
    await expect(row).toBeVisible();
    await expect(page.getByLabel('Jméno *', { exact: true })).toHaveCount(0);
    for (const size of [{ width: 1440, height: 900 }, { width: 834, height: 1112 }, { width: 390, height: 844 }, { width: 844, height: 390 }]) {
      await page.setViewportSize(size);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
      await expect(row.getByRole('button', { name: /Upravit/ })).toBeVisible();
      await page.screenshot({ path: `/tmp/kajovo-users-${size.width}.png`, fullPage: true });
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await row.getByRole('button', { name: /Upravit/ }).click();
    await page.getByLabel('Jméno *', { exact: true }).fill('Změněné');
    await page.getByRole('button', { name: 'Další', exact: true }).click();
    await page.getByLabel('Sklad', { exact: true }).check();
    await page.getByRole('button', { name: 'Další', exact: true }).click();
    await page.getByLabel('Telefon', { exact: true }).fill('777123456');
    await page.getByLabel('Poznámka', { exact: true }).fill('Zachovaný koncept');
    await page.getByRole('button', { name: /Zpět na uživatele/ }).click();
    await expect(page.getByRole('dialog')).toContainText('neuložené');
    await page.getByRole('button', { name: 'Pokračovat v úpravách' }).click();
    await expect(page.getByLabel('Poznámka', { exact: true })).toHaveValue('Zachovaný koncept');
    await page.getByRole('button', { name: 'Uložit změny' }).click();
    await expect(page.getByRole('heading', { name: 'Uživatelé', exact: true })).toBeVisible();
    const saved = await (await request.get(`/api/v1/users/${user.id}`)).json();
    expect(saved.first_name).toBe('Změněné'); expect(saved.roles).toContain('sklad'); expect(saved.phone).toBe('+420777123456'); expect(saved.note).toBe('Zachovaný koncept');
    await row.getByRole('button', { name: /Upravit/ }).click();
    await page.getByRole('button', { name: 'Zakázat přístup', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Povolit přístup', exact: true })).toBeEnabled();
    await page.getByRole('button', { name: 'Povolit přístup', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Zakázat přístup', exact: true })).toBeEnabled();
    await page.getByRole('button', { name: 'Odeslat odkaz pro reset hesla' }).click();
    await expect(page.getByRole('dialog').getByRole('button', { name: 'Zavřít', exact: true })).toBeVisible();
    await expect(page.getByRole('dialog')).not.toContainText('Čekám na potvrzení');
    await page.getByRole('dialog').getByRole('button', { name: 'Zavřít', exact: true }).click();
    await page.getByRole('button', { name: /Zpět na uživatele/ }).click();
    await page.getByRole('button', { name: 'Nový uživatel', exact: true }).click();
    await page.getByRole('button', { name: 'Další', exact: true }).click();
    await expect(page.getByText('Vyplňte 1 až 120 znaků.')).toHaveCount(2);
    await page.getByLabel('Jméno *', { exact: true }).fill('Nový');
    await page.getByLabel('Příjmení *', { exact: true }).fill('Uživatel');
    await page.getByLabel('E-mail *', { exact: true }).fill(email);
    await page.getByRole('button', { name: 'Další', exact: true }).click();
    await page.getByLabel('Administrátor', { exact: true }).check();
    await page.getByRole('button', { name: 'Další', exact: true }).click();
    await expect(page.getByText('Potvrďte udělení administrátorských práv.')).toBeVisible();
    await page.getByLabel('Potvrzuji vědomé udělení administrátorských práv.').check();
    await page.getByRole('button', { name: 'Další', exact: true }).click();
    await page.getByRole('button', { name: 'Vytvořit uživatele', exact: true }).click();
    await expect(page.getByRole('alert')).toContainText('E-mail už používá');
    await page.getByRole('button', { name: '1 Údaje', exact: true }).click();
    await expect(page.getByLabel('E-mail *', { exact: true })).toHaveValue(email);
    await page.screenshot({ path: '/tmp/kajovo-user-editor-mobile.png', fullPage: true });
    await page.getByRole('button', { name: /Zpět na uživatele/ }).click();
    await page.getByRole('button', { name: 'Zahodit změny' }).click();
    await row.getByRole('button', { name: /Upravit/ }).click();
    await page.getByRole('button', { name: 'Smazat uživatele', exact: true }).click();
    await expect(page.getByRole('dialog')).toContainText(email);
    await page.getByRole('dialog').getByRole('button', { name: 'Zrušit', exact: true }).click();
    await page.getByRole('button', { name: 'Smazat uživatele', exact: true }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Smazat', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Uživatelé', exact: true })).toBeVisible();
    await expect(row).toHaveCount(0);
  } finally { await request.delete(`/api/v1/users/${user.id}`, { headers: { 'x-csrf-token': csrf } }); }
});

test('po předání chatu do CML nenabízí Hotel zprávy v portálu, v administraci ani v API', async ({ browser, page, request }) => {
  const credentials = getAdminCredentials();
  expect((await request.post('/api/auth/admin/login', { data: credentials })).ok()).toBeTruthy();
  const adminState = await request.storageState();
  const csrf = adminState.cookies.find((cookie) => cookie.name === 'kajovo_csrf')!.value;
  const email = `chat-${Date.now()}@example.com`;
  const displayName = `Chat Zaměstnanec ${Date.now()}`;
  const created = await request.post('/api/v1/users', {
    headers: { 'x-csrf-token': csrf },
    data: { first_name: 'Chat', last_name: displayName.slice('Chat '.length), email, password: 'Chat-test-pass-2026', roles: ['sklad'] },
  });
  expect(created.status()).toBe(201);
  const user = await created.json();
  const employeeContext = await browser.newContext({ baseURL: 'http://127.0.0.1:4173' });
  const employeePage = await employeeContext.newPage();
  try {
    await employeePage.setViewportSize({ width: 390, height: 844 });
    await employeePage.goto('/login');
    await employeePage.locator('#portal-email').fill(email);
    await employeePage.locator('#portal-password').fill('Chat-test-pass-2026');
    await Promise.all([
      employeePage.waitForResponse((response) => new URL(response.url()).pathname === '/api/auth/login' && response.status() === 200),
      employeePage.getByRole('button', { name: /přihlásit/i }).click(),
    ]);
    await employeePage.waitForURL((url) => url.pathname === '/' || url.pathname === '/sklad', { timeout: 10_000 });
    await employeePage.goto('/chat');
    const portalIcons = employeePage.locator('.k-portal-mobile-tabs__pictogram');
    await expect(portalIcons.first()).toBeVisible();
    await expect.poll(() => portalIcons.first().evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBeTruthy();
    await employeePage.screenshot({ path: '/tmp/kajovo-portal-footer-icons.png' });
    // The inbox and sending now belong to CML. The retired Hotel routes must
    // resolve to the authenticated not-found page for both kinds of user.
    await page.context().addCookies(adminState.cookies);
    for (const [client, route, fallback] of [
      [employeePage, '/chat', '/404'],
      [page, '/admin/chat', '/admin/404'],
    ] as const) {
      for (const suffix of ['', '/1']) {
        await client.goto(route + suffix);
        await expect(client).toHaveURL(url => url.pathname === fallback);
        await expect(client.getByRole('heading', { name: '404', exact: true })).toBeVisible();
        await expect(client.getByLabel('Napište zprávu')).toHaveCount(0);
        await expect(client.locator('a[href$="/chat"]')).toHaveCount(0);
      }
    }
    for (const path of ['/api/v1/chat/directory', '/api/v1/chat/conversations']) {
      expect((await request.get(path)).status()).toBe(404);
    }
  } finally {
    await employeeContext.close();
    await request.delete(`/api/v1/users/${user.id}`, { headers: { 'x-csrf-token': csrf } });
  }
});

test('pokoje mají provozní pořadí, čtyři dlaždice na mobilu, spodní detail a chyba nehlásí úspěch', async ({ page, request }) => {
  expect((await request.post('/api/auth/admin/login', { data: getAdminCredentials() })).ok()).toBeTruthy();
  await page.context().addCookies((await request.storageState()).cookies);
  const stay = { reservation_id: 'r1', guest_label: 'Alexandra Velmi Dlouhé Příjmení', display_name: 'Velmi Dlouhé Příjmení Alexandra', guests: [{name: 'Velmi Dlouhé Příjmení Alexandra', country_code:'GB', age:35, age_group:'adults'}, {name: 'Host Druhý', country_code:'GB', age:30, age_group:'adults'}, {name: 'Host Dítě', country_code:'GB', age:8, age_group:'children'}], country_code:'GB', country_code_alpha3:'GBR', reservation_state: 'confirmed', adults: 2, children: 1, infants: 0, dog_count: 1, cot_required: false, country_name: 'Spojené království Velké Británie a Severního Irska', persons: 3, arrival: '2026-09-17', departure: '2026-09-19', amenities: [{ kind: 'dog', state: 'red', version: 1, active: true }] };
  const expectedOrder = [101, 102, 103, 104, 105, 106, 107, 108, 109, 203, 204, 205, 206, 207, 208, 301, 302, 303, 304, 305, 306, 307, 308, 309, 310, 221, 222, 223, 224, 321, 322, 323, 324, 201, 202, 209, 210, 410];
  const rooms = expectedOrder.slice().reverse().map((number, i) => ({ room_id: String(number), room_number: String(number), room_name: String(number), floor: String(number)[0], housekeeping_status: 'Neuklizeno', housekeeping_status_key: 'dirty', operational_state: 'checkout_pending', occupancy_state: 'departing', occupied: number === 101 || i % 2 === 0, persons: number === 101 || i % 2 === 0 ? 3 : 0, departures: [stay], arrivals: [{ ...stay, reservation_id: 'r2', guest_label: 'Přijíždějící host', display_name: 'Přijíždějící host' }], stays: [], ready_for_arrival: false }));
  await page.route('**/api/v1/housekeeping/rooms**', async (route) => {
    if (route.request().method() === 'PATCH') { await route.fulfill({ status: 502, json: { detail: 'Ověření změny selhalo.' } }); return; }
    await route.fulfill({ json: { date: '2026-09-18', occupancy_date: '2026-09-18', loaded_at: new Date().toISOString(), housekeeping_status_is_current: true, rooms } });
  });
  await page.goto('/admin/pokojska');
  const cards = page.locator('.k-hk-room');
  await expect(cards).toHaveCount(38);
  expect(await cards.evaluateAll((nodes) => nodes.map((node) => node.querySelector('.k-hk-room__topline strong')?.textContent))).toEqual(expectedOrder.map(String));
  for (const size of [{ width: 1440, height: 900 }, { width: 834, height: 1112 }, { width: 390, height: 844 }, { width: 320, height: 700 }, { width: 844, height: 390 }, { width: 667, height: 375 }]) {
    await page.setViewportSize(size);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.locator('.k-hk-board').evaluate((node) => node.scrollTo({ top: 0 }));
    if (size.width <= 1023) {
      const board = await page.locator('.k-hk-board').boundingBox();
      const navigation = await page.locator('.k-housekeeping-toggle').boundingBox();
      expect(board!.y + board!.height).toBeLessThanOrEqual(navigation!.y + 1);
      const controls = page.locator('.k-hk-board__controls');
      const controlsY = (await controls.boundingBox())!.y;
      await page.locator('.k-hk-board').evaluate((node) => node.scrollTo({ top: 250 }));
      expect(Math.abs((await controls.boundingBox())!.y - controlsY)).toBeLessThan(2);
      await page.locator('.k-hk-board').evaluate((node) => node.scrollTo({ top: 0 }));
    }
    if (size.width <= 390) {
      await expect(page.getByTestId('admin-bottom-navigation').getByRole('link', { name: 'Profil' })).toBeVisible();
      const chatLink = page.getByTestId('admin-bottom-navigation').getByRole('link', { name: /^Chat(?: \d+\+? nepřečtených)?$/ });
      await expect(chatLink).toHaveCount(0);
      await page.getByTestId('admin-bottom-navigation').getByRole('link', { name: 'Přehled' }).click();
      await expect(page.getByTestId('dashboard-page')).toBeVisible();
      await page.goto('/admin/pokojska');
      await expect(cards).toHaveCount(38);
    }
    const boxes = await cards.evaluateAll((nodes) => nodes.slice(0, 5).map((node) => { const r = node.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; }));
    if (size.width <= 390) {
      expect(boxes.slice(0, 4).every((box) => Math.abs(box.y - boxes[0].y) < 2)).toBeTruthy();
      expect(boxes[4].y).toBeGreaterThan(boxes[0].y + boxes[0].h);
    }
    expect(boxes.every((box) => box.h === 132)).toBeTruthy();
    expect(boxes.every((box) => Math.abs(box.w - boxes[0].w) < 1)).toBeTruthy();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
    await page.screenshot({ path: `/tmp/kajovo-rooms-${size.width}.png`, fullPage: false });
    await cards.first().screenshot({ path: `/tmp/kajovo-room-card-${size.width}.png` });
    await cards.first().click();
    const modal = page.getByRole('dialog');
    await expect(modal).toBeVisible();
    expect(await modal.evaluate((node) => { const r = node.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight + 1 && Math.abs(r.bottom - innerHeight) <= 2; })).toBeTruthy();
    await expect(modal).toContainText('Velmi Dlouhé Příjmení Alexandra');
    await expect(modal).toContainText('Uvnitř teď');
    await page.screenshot({ path: `/tmp/kajovo-status-${size.width}.png` });
    await modal.getByRole('button', { name: 'Zavřít dialog' }).click();
  }
  await cards.first().click();
  await page.getByRole('dialog').getByRole('button', { name: /^Uklizeno pro nájezd/ }).click();
  await expect(page.getByRole('dialog')).toContainText('Změnu se nepodařilo ověřit');
  await expect(page.getByRole('dialog').getByRole('button', { name: /^Uklizeno pro nájezd/ })).toHaveCount(0);
  expect(await page.getByRole('dialog').evaluate((node) => node.getBoundingClientRect().bottom <= innerHeight + 1)).toBeTruthy();
  await page.getByRole('button', { name: 'Zavřít dialog' }).click();
  await cards.first().click();
  await expect(page.getByRole('dialog').getByRole('button', { name: /^Uklizeno pro nájezd/ })).toHaveCount(0);
  await page.getByRole('button', { name: 'Obnovit stav' }).click();
  await expect(page.getByRole('dialog').getByRole('button', { name: /^Uklizeno pro nájezd/ })).toBeEnabled();
});

const { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } = getAdminCredentials();
const ADMIN_EMAIL_LABEL = /e-mail administrátora/i;

async function csrfHeaderFor(context: APIRequestContext) {
  const state = await context.storageState();
  const csrf = state.cookies.find((cookie: { name: string; value: string }) => cookie.name === 'kajovo_csrf')?.value;
  expect(csrf, 'Expected CSRF cookie after login').toBeTruthy();
  return { 'x-csrf-token': csrf! };
}

test.describe('CI smoke auth flows', () => {
  test('admin login + hint email + user create + portal login', async ({ request }) => {
    const adminLoginResponse = await request.post('/api/auth/admin/login', {
      data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD },
    });
    expect(adminLoginResponse.ok()).toBeTruthy();
    await expect(adminLoginResponse.json()).resolves.toMatchObject({
      email: ADMIN_EMAIL,
      actor_type: 'admin',
      role: 'admin',
    });

    const csrfHeaders = await csrfHeaderFor(request);

    const hintResponse = await request.post('/api/auth/admin/hint', {
      data: { email: ADMIN_EMAIL },
      headers: csrfHeaders,
    });
    expect(hintResponse.ok()).toBeTruthy();
    const hintBody = await hintResponse.json();
    expect(hintBody.ok).toBeTruthy();
    expect(typeof hintBody.connected).toBe('boolean');
    expect(typeof hintBody.send_attempted).toBe('boolean');

    const suffix = `${Date.now()}`;
    const userEmail = `smoke+${suffix}@kajovohotel.local`;
    const userPassword = `Smoke-${suffix}-pass`;

    const createUserResponse = await request.post('/api/v1/users', {
      data: {
        email: userEmail,
        password: userPassword,
        first_name: 'Smoke',
        last_name: 'User',
        roles: ['recepce'],
      },
      headers: csrfHeaders,
    });
    expect(createUserResponse.status()).toBe(201);
    await expect(createUserResponse.json()).resolves.toMatchObject({
      email: userEmail,
      is_active: true,
    });

    const portalLoginResponse = await request.post('/api/auth/login', {
      data: { email: userEmail, password: userPassword },
    });
    expect(portalLoginResponse.ok()).toBeTruthy();
    await expect(portalLoginResponse.json()).resolves.toMatchObject({
      email: userEmail,
      actor_type: 'portal',
    });
  });

  test('admin profil uz nenabizi zmenu hesla', async ({ page, request }) => {
    const adminLoginResponse = await request.post('/api/auth/admin/login', {
      data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD },
    });
    expect(adminLoginResponse.ok()).toBeTruthy();

    const storageState = await request.storageState();
    await page.context().addCookies(storageState.cookies);

    await page.goto('/admin/', { waitUntil: 'networkidle' });
    await page.getByRole('link', { name: /profil/i }).click();
    await expect(page.getByTestId('admin-profile-page')).toBeVisible();
    await expect(page.getByRole('heading', { name: /profil administrátora/i })).toBeVisible();
    await expect(page.getByText(/admin účet nemá reset hesla/i)).toHaveCount(0);
    await expect(page.getByRole('heading', { name: /změna hesla/i })).toHaveCount(0);
    await expect(page.getByRole('button', { name: /změnit heslo/i })).toHaveCount(0);
  });

  test('admin vidí pokojský přehled a může změnit stav pokoje', async ({ page, request }) => {
    const adminLoginResponse = await request.post('/api/auth/admin/login', {
      data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD },
    });
    expect(adminLoginResponse.ok()).toBeTruthy();
    const storageState = await request.storageState();
    await page.context().addCookies(storageState.cookies);
    let patchBody: unknown = null;
    let finishWrite: (() => void) | undefined;
    const pendingWrite = new Promise<void>((resolve) => { finishWrite = resolve; });
    const room = {
      room_id: 'room-301', room_number: '301', room_name: '301 KOMFORT', floor: '3',
      housekeeping_status_id: 'dirty-id', housekeeping_status: 'Neuklizeno',
      housekeeping_status_key: 'dirty', housekeeping_color: '#F57621',
      operational_state: 'checkout_pending', arrival_today: false, departure_today: true,
      occupancy_state: 'departing', departures: [], arrivals: [], stays: [],
      checked_out: false, occupied: false, guest_label: 'Novák', persons: 1,
    };
    await page.route('**/api/v1/housekeeping/rooms**', async (route) => {
      if (route.request().method() === 'PATCH') {
        patchBody = route.request().postDataJSON();
        await pendingWrite;
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ ...room, housekeeping_status: 'Technický problém', housekeeping_status_id: 'technical-id', housekeeping_status_key: 'technical_issue' }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          date: new URL(route.request().url()).searchParams.get('date'),
          occupancy_date: new URL(route.request().url()).searchParams.get('date'),
          housekeeping_status_is_current: true,
          loaded_at: '2026-09-17T12:00:00Z',
          rooms: [{ ...room, housekeeping_status_key: patchBody ? 'technical_issue' : 'dirty', housekeeping_status: patchBody ? 'Technický problém' : room.housekeeping_status }],
        }),
      });
    });
    await page.goto('/admin/pokojska', { waitUntil: 'networkidle' });
    await expect(page.getByTestId('housekeeping-rooms-view')).toBeVisible();
    await page.getByRole('button', { name: /pokoj 301/i }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByRole('button', { name: /^Technický problém /i }).click();
    await expect(dialog).toContainText('Zapisuji změnu');
    await expect(dialog.getByRole('button')).toHaveCount(0);
    finishWrite!();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByRole('button', { name: /pokoj 301/i }).locator('.k-hk-room__topline')).toHaveClass(/--technical_issue/);
    expect(patchBody).toEqual({ status: 'technical_issue', expected_status: 'dirty' });
  });

  test('admin mění dietu celého pobytu bez přepsání ostatních příznaků', async ({ page, request }) => {
    const login = await request.post('/api/auth/admin/login', { data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } });
    expect(login.ok()).toBeTruthy();
    await page.context().addCookies((await request.storageState()).cookies);
    const reservation = { reservation_id: 'stay-a', guest_name: 'Host', arrival: '2026-09-15', departure: '2026-09-19', diet_no_gluten: false, diet_no_milk: false, diet_no_pork: true, version: 1 };
    await page.route('**/api/v1/breakfast/daily-overview?*', async (route) => {
      const day = new URL(route.request().url()).searchParams.get('service_date');
      await route.fulfill({ json: { orders: [{ id: 900, service_date: day, room_number: '101', guest_name: 'Host', guest_names: 'Host; Druhý host', country_code: 'CZ', guest_count: 1, status: 'pending', note: 'Přistýlka', reservations: [reservation] }], summary: { service_date: day, total_orders: 1, total_guests: 1, status_counts: { pending: 1 } } } });
    });
    await page.route('**/api/v1/breakfast/900/reservations/stay-a/diet', async (route) => {
      expect(route.request().postDataJSON()).toEqual({ kind: 'diet_no_milk', enabled: true, version: 1 });
      reservation.diet_no_milk = true;
      reservation.version = 2;
      await route.fulfill({ json: { id: 900, reservations: [reservation] } });
    });
    await page.goto('/admin/snidane');
    await expect(page.locator('.k-hk-datebar')).toHaveCount(1);
    await expect(page.getByRole('button', { name: 'Dnes' })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Export snídaní (PDF)' })).toBeVisible();
    const visibleList = await page.getByTestId('breakfast-serving-mobile-list').isVisible()
      ? page.getByTestId('breakfast-serving-mobile-list')
      : page.locator('.k-breakfast-serving-page .k-table-wrap');
    await expect(visibleList.getByText('Host; Druhý host')).toBeVisible();
    await expect(visibleList.getByText('Česko')).toBeVisible();
    await expect(visibleList.getByText('Přistýlka')).toBeVisible();
    await expect(page.getByLabel('Poznámka pro pokoj 101')).toHaveCount(0);
    await expect(page.locator('.k-breakfast-reservation-diets')).toHaveCount(2);
    if (await page.getByTestId('breakfast-serving-mobile-list').isVisible()) await page.getByText('Diety pobytu', { exact: true }).click();
    const controls = page.locator('.k-breakfast-reservation-diets:visible');
    await controls.getByRole('button', { name: 'Bez laktózy', exact: true }).click();
    await expect(controls.getByRole('button', { name: 'Bez laktózy', exact: true })).toHaveAttribute('aria-pressed', 'true');
    expect(reservation.diet_no_pork).toBe(true);
  });

  test('admin login hint zobrazi blokujici dialog az do potvrzeni odeslani', async ({ page }) => {
    await page.goto('/admin/login', { waitUntil: 'networkidle' });
    await page.getByLabel(ADMIN_EMAIL_LABEL).fill(ADMIN_EMAIL);
    await page.getByRole('button', { name: /zapomenuté heslo/i }).click();

    const dialog = page.getByRole('alertdialog');
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText(/připomenutí bylo odesláno|odeslání připomenutí selhalo/i);
  });
});

test('admin razítka pokojů mají vlastní barvy a pevný mobilní detail', async ({ page, request }, testInfo) => {
  const login = await request.post('/api/auth/admin/login', { data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } });
  expect(login.ok()).toBeTruthy();
  await page.context().addCookies((await request.storageState()).cookies);
  const keys = ['clean', 'dirty', 'technical_issue', 'do_not_disturb', 'stay_no_linen', 'stay_with_linen', 'windows_cleaned', 'painted'];
  const stay = { reservation_id: 'depart', guest_label: 'Host', display_name: 'Novák Jan', main_guest_name: 'RezervujícíNezobrazit', company_name: 'Firma v detailu', guests: [{name: 'Ubytovaný Jeden'}, {name: 'Ubytovaný Dva'}, {name: 'Ubytovaný Tři'}], persons: 3, adults: 2, children: 1, infants: 0, country_code: 'CZ', country_code_alpha3: 'CZE', arrival: '2026-10-01', departure: '2026-10-03', reservation_state: 'checked_out', departure_time: '10:30', dog_count: 2, cot_required: true, housekeeping_note: 'Poznámka odjezdu', amenities: [] };
  await page.route('**/api/v1/housekeeping/rooms**', async (route) => {
    expect(new URL(route.request().url()).searchParams.get('include_options')).toBe('true');
    const date = new URL(route.request().url()).searchParams.get('date');
    await route.fulfill({ json: { date, occupancy_date: date, housekeeping_status_is_current: true, loaded_at: new Date().toISOString(), rooms: keys.map((key, i) => ({ room_id: String(101+i), room_number: String(101+i), housekeeping_status_key: key, housekeeping_status: key, operational_state: 'free', occupied: false, persons: 0, departures: i === 7 ? [] : [stay], arrivals: i === 7 ? [] : [{ ...stay, reservation_id: 'arrive', reservation_state: 'checked_in', display_name: 'Dvořák Petr', housekeeping_note: 'Poznámka příjezdu' }], stays: i === 7 ? [{ ...stay, reservation_state: 'checked_in' }] : [] })) } });
  });
  await page.goto('/admin/pokojska');
  for (const [name,width,height] of [['desktop',1440,900],['tablet',834,1112],['phone',390,844]] as const) {
    await page.setViewportSize({ width, height });
    const card = page.locator('.k-hk-room').first();
    await expect(card).toBeVisible();
    await expect(page.locator('.k-hk-help, .k-hk-legend')).toHaveCount(0);
    await expect(card).not.toContainText(stay.display_name);
    await expect(card).not.toHaveAttribute('aria-label', new RegExp(stay.display_name));
    await expect(card).not.toContainText(stay.company_name);
    await expect(page.locator('[data-room-id="108"] .k-hk-room__stay-label')).toHaveText('POBYT');
    await expect(page.locator('[data-room-id="108"] .k-hk-reservation__time')).toBeEmpty();
    await expect(card.locator('.k-hk-reservation__country').first()).toHaveAttribute('title', 'Česko');
    await expect(card.locator('.k-hk-country-flag')).toHaveCount(2);
    await expect(card.locator('.k-hk-reservation__name').first()).toHaveText(stay.guests[0].name);
    expect(await card.evaluate(el => el.getBoundingClientRect().height)).toBe(132);
    await expect(card.locator('[data-stay-kind="departure"]')).toHaveCSS('background-color','rgb(104, 107, 115)');
    await expect(card.locator('[data-stay-kind="arrival"]')).toHaveCSS('background-color','rgb(84, 173, 241)');
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    expect(overflow).toBe(false);
    await page.screenshot({ path: testInfo.outputPath(`admin-stamps-${name}.png`), fullPage: true });
    await card.click();
    const detail = page.getByRole('dialog');
    await expect(detail.locator('.k-hk-status-actions button')).toHaveCount(8);
    await expect(detail).toContainText('Poznámka odjezdu');
    for (const guest of stay.guests) await expect(detail).toContainText(guest.name);
    await expect(detail).toContainText(stay.company_name);
    await expect(detail).not.toContainText(stay.main_guest_name);
    await expect(detail).not.toContainText(stay.display_name);
    await expect(detail).toContainText('Poznámka příjezdu');
    await expect(detail.getByRole('button', { name: /Pobyty a ikony|Přidat:|Odebrat:/ })).toHaveCount(0);
    await page.screenshot({ path: testInfo.outputPath(`admin-detail-${name}.png`), fullPage: true });
    await detail.getByRole('button', { name: 'Zavřít dialog' }).click();
  }
});


test('admin potvrzení automatické postýlky zůstane zelené po obnovení', async ({page,request},testInfo) => {
  expect((await request.post('/api/auth/admin/login',{data:getAdminCredentials()})).ok()).toBeTruthy();
  await page.context().addCookies((await request.storageState()).cookies);
  let confirmed = false;
  await page.route('**/api/v1/housekeeping/reservations/r/requirements/cot/confirm**', async route => {
    expect(route.request().postDataJSON()).toEqual({version:0,quantity:1});
    expect(new URL(route.request().url()).searchParams.get('room_id')).toBe('101');
    expect(route.request().headers()['x-csrf-token']).toBeTruthy();
    confirmed = true; await route.fulfill({json:{kind:'cot',state:'green',version:1,active:true}});
  });
  await page.route('**/api/v1/housekeeping/rooms**', async route => {
    const date = new URL(route.request().url()).searchParams.get('date');
    const stay = {reservation_id:'r', persons:2, adults:2, children:0, infants:0, country_code:'CZ',country_code_alpha3:'CZE', reservation_state:'confirmed',arrival:date,departure:'2026-10-10',dog_count:1,cot_required:true,amenities:confirmed?[{kind:'cot',state:'green',version:1,active:true}]:[]};
    await route.fulfill({json:{date,occupancy_date:date,housekeeping_status_is_current:true,loaded_at:new Date().toISOString(),rooms:[{room_id:'101',room_number:'101',housekeeping_status:'Neuklizeno',housekeeping_status_key:'dirty',operational_state:'free',occupied:false,persons:0,departures:[],arrivals:[stay],stays:[]}]}});
  });
  await page.setViewportSize({width:390,height:844}); await page.goto('/admin/pokojska');
  const card = page.locator('.k-hk-room').first(); await card.click();
  const dialog = page.getByRole('dialog'); await dialog.getByRole('button',{name:'Potvrdit: Dětská postýlka',exact:true}).click();
  await expect(dialog.locator('[data-request-kind="cot"][data-request-state="green"]')).toHaveCount(1);
  await expect(dialog.getByRole('button',{name:'Potvrzeno: Dětská postýlka',exact:true})).toBeDisabled();
  await dialog.getByRole('button',{name:'Zavřít dialog'}).click();
  await expect(card.locator('[data-request-kind="dog"][data-request-state="red"]')).toHaveCount(1);
  await page.screenshot({path:testInfo.outputPath('admin-confirmed-phone.png'),fullPage:true});
  await page.reload(); await expect(card.locator('[data-request-kind="cot"][data-request-state="green"]')).toHaveCount(1);
});
