#!/usr/bin/env node

const baseUrl = process.env.VERIFY_BASE_URL;
const adminEmail = process.env.VERIFY_ADMIN_EMAIL;
const adminPassword = process.env.VERIFY_ADMIN_PASSWORD;
const deploySha = process.env.VERIFY_DEPLOY_SHA ?? 'unknown';
const runId = process.env.GITHUB_RUN_ID ?? 'local';
const deploymentScope = process.env.HOTEL_DEPLOY_SCOPE ?? 'full';
const usersSmokeMode = process.env.HOTEL_USERS_SMOKE_MODE ?? 'full';
if (!['full', 'read-only'].includes(usersSmokeMode)) throw new Error('Invalid users smoke mode.');
if (!['full', 'api-admin'].includes(deploymentScope)) throw new Error('Invalid deployment scope.');

if (!baseUrl) {
  throw new Error('VERIFY_BASE_URL is required.');
}
if (!adminEmail || !adminPassword) {
  throw new Error('VERIFY_ADMIN_EMAIL and VERIFY_ADMIN_PASSWORD are required.');
}

const normalizeBaseUrl = (value) => (value.endsWith('/') ? value.slice(0, -1) : value);
const origin = normalizeBaseUrl(baseUrl);
const assertStatus = (result, expected, label) => {
  if (result.response.status !== expected) {
    throw new Error(`${label} failed with ${result.response.status}, expected ${expected}`);
  }
};

const assertJsonOk = async (response, label) => {
  if (!response.ok) {
    throw new Error(`${label} failed with ${response.status}`);
  }
  return response.json();
};

const parseCookieHeader = (headers) => {
  const values = [];
  const raw = typeof headers.getSetCookie === 'function' ? headers.getSetCookie() : [];
  for (const header of raw) {
    const first = header.split(';', 1)[0]?.trim();
    if (first) {
      values.push(first);
    }
  }
  if (values.length > 0) {
    return values.join('; ');
  }

  const setCookieHeader = headers.get('set-cookie');
  if (!setCookieHeader) {
    return '';
  }

  return setCookieHeader
    .split(/,(?=[^;]+=[^;]+)/)
    .map((part) => part.split(';', 1)[0]?.trim())
    .filter(Boolean)
    .join('; ');
};

const readCookieValue = (cookieHeader, name) => {
  for (const part of cookieHeader.split(';')) {
    const trimmed = part.trim();
    if (trimmed.startsWith(`${name}=`)) {
      return decodeURIComponent(trimmed.slice(name.length + 1));
    }
  }
  return '';
};

const sessionSetCookie = (headers) => {
  const values = typeof headers.getSetCookie === 'function'
    ? headers.getSetCookie() : [headers.get('set-cookie') ?? ''];
  return values.find((value) => value.startsWith('kajovo_session=')) ?? '';
};

const createSession = async () => {
  const loginResponse = await fetch(`${origin}/api/auth/admin/login`, {
    method: 'POST',
    redirect: 'manual',
    headers: {
      'content-type': 'application/json',
      'user-agent': 'kajovo-live-users-smoke/1.0',
    },
    body: JSON.stringify({ email: adminEmail, password: adminPassword, web_activity_session: true }),
  });
  const loginPayload = await assertJsonOk(loginResponse, 'POST /api/auth/admin/login');
  if (loginPayload.email !== adminEmail || loginPayload.actor_type !== 'admin') {
    throw new Error("Unexpected admin login payload");
  }

  const cookieHeader = parseCookieHeader(loginResponse.headers);
  const csrfToken = readCookieValue(cookieHeader, 'kajovo_csrf');
  if (!cookieHeader.includes('kajovo_session=')) {
    throw new Error('Admin login did not issue kajovo_session cookie.');
  }
  if (!csrfToken) {
    throw new Error('Admin login did not issue kajovo_csrf cookie.');
  }

  const adminSessionCookie = sessionSetCookie(loginResponse.headers);
  if (!adminSessionCookie?.includes('Max-Age=172800')) {
    throw new Error('Admin web session does not have a 48-hour cookie.');
  }

  const activityResponse = await fetch(`${origin}/api/auth/activity`, {
    method: 'POST',
    headers: { cookie: cookieHeader, 'x-csrf-token': csrfToken, 'user-agent': 'kajovo-live-users-smoke/1.0' },
  });
  await assertJsonOk(activityResponse, 'Admin web activity');
  if (!sessionSetCookie(activityResponse.headers).includes('Max-Age=172800')) {
    throw new Error('Admin activity did not renew its 48-hour cookie.');
  }

  return { cookieHeader, csrfToken };
};

const requestJson = async (session, path, { method = 'GET', payload } = {}) => {
  const headers = {
    cookie: session.cookieHeader,
    'user-agent': 'kajovo-live-users-smoke/1.0',
  };
  if (payload !== undefined) {
    headers['content-type'] = 'application/json';
  }
  if (method !== 'GET' && method !== 'HEAD') {
    headers['x-csrf-token'] = session.csrfToken;
  }
  const response = await fetch(`${origin}${path}`, {
    method,
    headers,
    body: payload !== undefined ? JSON.stringify(payload) : undefined,
  });
  const raw = await response.text();
  let parsed = null;
  if (raw) {
    try {
      parsed = JSON.parse(raw);
    } catch {
      parsed = { raw };
    }
  }
  return { response, payload: parsed, raw };
};

// Account writes are exercised in the isolated release gate. In production
// an ordinary Hotel administrator must never change rights or send invitations.
const session = await createSession();
const overview = await requestJson(session, '/api/v1/users');
assertStatus(overview, 403, 'GET /api/v1/users');
if (overview.payload?.detail?.code !== 'cml_browser_entry_required') {
  throw new Error('Legacy access was not refused by the CML boundary');
}
const checkWrites = deploymentScope === 'full' && usersSmokeMode === 'full';
if (checkWrites) {
  // An empty document cannot create an account even on a pre-cutover deployment.
  const denied = await requestJson(session, '/api/v1/users', {method: 'POST', payload: {}});
  assertStatus(denied, 403, 'Direct account administration');
  if (denied.payload?.detail?.code !== 'cml_account_management_required') {
    throw new Error('Missing CML account boundary');
  }
}
console.log(JSON.stringify({ok:true, smoke:'admin-users-'+usersSmokeMode, sha:deploySha, run_id:runId,
  direct_read:'DENIED', direct_write:checkWrites?'DENIED':'NOT_RUN',
  crud:'NOT_RUN',reset_link_status:'NOT_RUN',smtp_send_excluded:true}));
