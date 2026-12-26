import React from 'react';
import { createRoot } from 'react-dom/client';
import {
  BrowserRouter,
  Link,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useParams,
} from 'react-router-dom';
import ia from '../../kajovo-hotel/ux/ia.json';
import { AppShell, Badge, Card, DataTable, FormField, HousekeepingRooms, KajovoStartupSplash, SkeletonPage, StateView, Timeline } from '@kajovo/ui';
import {
  apiClient,
  getAuthBundle,
  attachWebActivity,
  type BreakfastDailySummary,
  type BreakfastOrderCreate,
  type BreakfastOrderRead,
  type BreakfastStatus,
  type InventoryItemCreate,
  type InventoryItemRead,
  type InventoryItemWithAuditRead,
  type InventoryMovementRead,
  type InventoryMovementType,
  type IssueCreate,
  type IssuePriority,
  type IssueRead,
  type IssueStatus,
  type LostFoundItemCreate,
  type LostFoundItemRead,
  type LostFoundItemType,
  type LostFoundStatus,
} from '@kajovo/shared';
import '@kajovo/ui/src/tokens.css';
import '@kajovo/ui/src/release';
import './login.css';
import '@kajovo/ui/src/workspace.css';
import { DateNavigation } from '@kajovo/ui';
import { UsersAdmin } from './UsersAdmin';
import { toLocalDateInputValue } from './dateDefaults';
import noGlutenIcon from './assets/diets/no-gluten.png';
import noMilkIcon from './assets/diets/no-milk.png';
import noPorkIcon from './assets/diets/no-pork.png';
import {
  ADMIN_SWITCHABLE_ROLES,
  ROLE_MODULES,
  canReadModule,
  canWriteModule,
  normalizeRole,
  rolePermissions,
  resolveAuthProfile,
  type AuthProfile,
  type ResolvedAuthState,
  type Role,
} from './rbac';
import { currentDateForTimeZone, currentDateTimeInputValue, currentMinutesForTimeZone, isoUtcToLocalDateTimeInput, localDateTimeInputToIsoUtc } from './lib/date';

const brandWordmark = '/brand/apps/kajovo-hotel/logo/exports/wordmark/svg/kajovo-hotel_wordmark.svg';

type LostFoundType = LostFoundItemType;

type BreakfastOrder = BreakfastOrderRead & {
  diet_no_gluten?: boolean;
  diet_no_milk?: boolean;
  diet_no_pork?: boolean;
};

type BreakfastPayload = BreakfastOrderCreate & {
  diet_no_gluten?: boolean;
  diet_no_milk?: boolean;
  diet_no_pork?: boolean;
};

type BreakfastSummary = BreakfastDailySummary;

type BreakfastDailyOverview = {
  orders: BreakfastOrder[];
  summary: BreakfastSummary;
};

type LostFoundItem = LostFoundItemRead;

type LostFoundPayload = LostFoundItemCreate;

type Issue = IssueRead;

type IssuePayload = IssueCreate;

type InventoryItem = InventoryItemRead;

type InventoryMovement = InventoryMovementRead & {
  item_name?: string | null;
  unit?: string | null;
  card_id?: number | null;
  card_item_id?: number | null;
  card_number?: string | null;
  document_number?: string | null;
  document_reference?: string | null;
  document_date?: string | null;
  quantity_pieces?: number;
};

type InventoryCardType = 'in' | 'out' | 'adjust';

type InventoryCardItemReadModel = {
  id: number;
  card_id: number;
  ingredient_id: number;
  ingredient_name?: string | null;
  unit?: string | null;
  quantity_base: number;
  quantity_pieces: number;
  note?: string | null;
  created_at?: string | null;
};

type InventoryCardReadModel = {
  id: number;
  card_type: InventoryCardType;
  number: string;
  card_date: string;
  supplier?: string | null;
  reference?: string | null;
  note?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};

type InventoryCardDetail = InventoryCardReadModel & {
  items: InventoryCardItemReadModel[];
};

type InventoryCardLinePayload = {
  ingredient_id: number;
  quantity_base: number;
  quantity_pieces: number;
  note?: string | null;
};

type InventoryCardPayload = {
  card_type: InventoryCardType;
  card_date: string;
  supplier?: string | null;
  reference?: string | null;
  note?: string | null;
  items: InventoryCardLinePayload[];
};

type InventoryDetail = Omit<InventoryItemWithAuditRead, 'movements'> & { movements: InventoryMovement[] };

type InventoryItemPayload = InventoryItemCreate;

type MediaPhoto = {
  id: number;
  sort_order: number;
  mime_type: string;
  size_bytes: number;
  file_path: string;
  thumb_path: string;
  created_at: string | null;
};

const HOUSEKEEPING_ROOMS = [
  '101', '102', '103', '104', '105', '106', '107', '108', '109',
  '203', '204', '205', '206', '207', '208',
  '301', '302', '303', '304', '305', '306', '307', '308', '309', '310',
  '201', '202', '209', '210',
  '221', '222', '223', '224',
  '321', '322', '323', '324',
];

const AuthContext = React.createContext<AuthProfile | null>(null);

function useAuth(): AuthProfile | null {
  return React.useContext(AuthContext);
}

function readCsrfToken(): string {
  return document.cookie
    .split('; ')
    .find((item) => item.startsWith('kajovo_csrf='))
    ?.split('=')[1] ?? '';
}

function hasAuthCookieHint(): boolean {
  return readCsrfToken().length > 0;
}

function toAdminNavRoute(route: string): string {
  if (!route.startsWith('/')) {
    return route;
  }
  if (route === '/admin') {
    return '/';
  }
  if (route.startsWith('/admin/')) {
    return route.slice('/admin'.length);
  }
  return route;
}

const ADMIN_PERSISTENT_MODULE_KEYS = new Set(['users', 'settings', 'profile', 'voice_core']);
const ADMIN_PERSISTENT_PERMISSION_PREFIXES = ['users:', 'settings:', 'voice_core:'];
function metricValue(value: number | null): string {
  return value === null ? '—' : String(value);
}

function roleViewPermissionSet(roleView: Role, adminPermissions: Set<string>): Set<string> {
  if (roleView === 'admin') {
    return new Set(adminPermissions);
  }
  return rolePermissions(roleView);
}

function mergeAdminViewPermissions(roleViewPermissions: Set<string>, adminPermissions: Set<string>): Set<string> {
  const merged = new Set(roleViewPermissions);
  for (const permission of adminPermissions) {
    if (ADMIN_PERSISTENT_PERMISSION_PREFIXES.some((prefix) => permission.startsWith(prefix))) {
      merged.add(permission);
    }
  }
  return merged;
}


type SmtpSettingsReadModel = {
  from_email: string;
  host: string;
  port: number;
  username: string;
  use_tls: boolean;
  use_ssl: boolean;
  password_masked: string;
};

type SmtpSettingsSnapshot = {
  fromEmail: string;
  host: string;
  port: number;
  username: string;
  useTls: boolean;
  useSsl: boolean;
};

type MailActionDialogState = {
  phase: 'saving' | 'sending' | 'success' | 'error';
  title: string;
  description: string;
  progressLabel?: string;
};

type SmtpOperationalStatusReadModel = {
  configured: boolean;
  smtp_enabled: boolean;
  delivery_mode: string;
  can_send_real_email: boolean;
  last_test_connected: boolean | null;
  last_test_send_attempted: boolean | null;
  last_tested_at: string | null;
  last_test_success: boolean | null;
  last_test_recipient: string | null;
  last_test_error: string | null;
};

type BreakfastSyncRuntimeStatusReadModel = {
  ok: boolean;
  range_start: string;
  range_end: string;
  attempt: number;
  imported: boolean;
  imported_days: number;
  imported_rows: number;
  replaced_future_count: number;
  reservations_count: number;
  processed_days: number;
  generated_at?: string | null;
  error?: string | null;
};

type BreakfastSyncSettingsReadModel = {
  provider: string;
  connector_base_url: string;
  scheduler_enabled: boolean;
  access_token_configured: boolean;
  client_token_configured: boolean;
  breakfast_window_days_forward: number;
  breakfast_food_codes: number[];
  scheduler_interval_seconds: number;
  scheduler_retry_seconds: number;
  scheduler_max_retries: number;
  runtime_status?: BreakfastSyncRuntimeStatusReadModel | null;
};

type BreakfastImportLogEntryReadModel = {
  id: number;
  started_at: string;
  finished_at: string;
  ok: boolean;
  trigger: string;
  details_json: string;
};

function smtpSecurityHint(port: number, useTls: boolean, useSsl: boolean): string {
  if (useTls && useSsl) {
    return 'TLS i SSL nelze pouzit soucasne. Zvolte pouze jeden rezim.';
  }
  if (port === 465 && !useSsl) {
    return 'Port 465 obvykle vyzaduje SSL.';
  }
  if (port === 587 && !useTls) {
    return 'Port 587 obvykle pouziva TLS/STARTTLS.';
  }
  return 'Bezny provoz: port 587 = TLS/STARTTLS, port 465 = SSL.';
}

function describeSmtpLastResult(status: SmtpOperationalStatusReadModel | null): string {
  if (!status) return 'Bez záznamu';
  if (status.delivery_mode !== 'smtp') {
    return status.delivery_mode === 'disabled' ? 'SMTP není aktivní' : 'Nenakonfigurováno';
  }
  if (status.last_test_success === true && status.last_test_connected && status.last_test_send_attempted) {
    return 'SMTP aktivní, zpráva skutečně odeslána';
  }
  if (status.last_test_success === false && status.last_test_connected && status.last_test_send_attempted) {
    return 'SMTP aktivní, test selhal';
  }
  if (status.last_test_connected === true && status.last_test_send_attempted === false) {
    return 'SMTP aktivní, připojení proběhlo, ale k odeslání nedošlo';
  }
  if (status.last_test_success == null) {
    return 'Bez záznamu';
  }
  return 'SMTP aktivní, bez potvrzeného odeslání';
}

function MailActionDialog({
  dialog,
  onClose,
  idBase,
}: {
  dialog: MailActionDialogState | null;
  onClose: () => void;
  idBase: string;
}): JSX.Element | null {
  if (!dialog) {
    return null;
  }
  const titleId = `${idBase}-title`;
  const descriptionId = `${idBase}-description`;
  return (
    <div className="k-modal-backdrop" role="presentation">
      <div
        className="k-modal-card"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
      >
        <h2 id={titleId}>{dialog.title}</h2>
        <p id={descriptionId}>{dialog.description}</p>
        {dialog.phase === 'saving' || dialog.phase === 'sending' ? (
          <div className="k-modal-progress" aria-live="polite">
            <span className="k-modal-spinner" aria-hidden="true" />
            <span>{dialog.progressLabel ?? 'Probíhá odesílání…'}</span>
          </div>
        ) : (
          <div className="k-toolbar">
            <button className="k-button" type="button" onClick={onClose}>Zavřít</button>
          </div>
        )}
      </div>
    </div>
  );
}

type AdminProfileReadModel = {
  email: string;
  display_name: string;
  password_changed_at: string | null;
  updated_at: string | null;
};

type AuthProfileReadModel = {
  email: string;
  first_name: string;
  last_name: string;
  phone: string | null;
  note: string | null;
  roles: string[];
  actor_type: string;
};

type ErrorBoundaryProps = { children: React.ReactNode };
type ErrorBoundaryState = { hasError: boolean; message?: string };

class ClientErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, message: error.message };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo): void {
    const payload = {
      message: error.message,
      stack: error.stack,
      componentStack: errorInfo.componentStack,
      path: window.location.pathname,
      timestamp: new Date().toISOString(),
    };
    console.error('client.error_boundary', payload);

    const endpoint = (window as Window & { __KAJOVO_ERROR_ENDPOINT__?: string }).__KAJOVO_ERROR_ENDPOINT__;
    if (endpoint) {
      void fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }).catch(() => {
        console.warn('client.error_boundary.report_failed');
      });
    }
  }

  render(): React.ReactNode {
    if (this.state.hasError) {
      return (
        <main className="k-page">
          <StateView
            title="Chyba"
            description={this.state.message ?? 'Aplikace narazila na neočekávanou chybu.'}
            stateKey="error"
            action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>}
          />
        </main>
      );
    }
    return this.props.children;
  }
}

const defaultServiceDate = currentDateForTimeZone();

const IntroRoute = React.lazy(async () => {
  const module = await import('./routes/utilityStates');
  return { default: module.IntroRoute };
});

const OfflineRoute = React.lazy(async () => {
  const module = await import('./routes/utilityStates');
  return { default: module.OfflineRoute };
});

const MaintenanceRoute = React.lazy(async () => {
  const module = await import('./routes/utilityStates');
  return { default: module.MaintenanceRoute };
});

const NotFoundRoute = React.lazy(async () => {
  const module = await import('./routes/utilityStates');
  return { default: module.NotFoundRoute };
});

const statusLabels: Record<BreakfastStatus, string> = {
  pending: 'Čeká',
  preparing: 'Připravuje se',
  served: 'Vydáno',
  cancelled: 'Zrušeno',
};

const lostFoundStatusLabels: Record<LostFoundStatus, string> = {
  new: 'Nový',
  stored: 'Uskladněno',
  disposed: 'Zlikvidovat',
  claimed: 'Nárokováno',
  returned: 'Vráceno',
};

const lostFoundTypeLabels: Record<LostFoundType, string> = {
  lost: 'Ztraceno',
  found: 'Nalezeno',
};

const issuePriorityLabels: Record<IssuePriority, string> = {
  low: 'Nízká',
  medium: 'Střední',
  high: 'Vysoká',
  critical: 'Kritická',
};

const issueStatusLabels: Record<IssueStatus, string> = {
  new: 'Nová',
  in_progress: 'V řešení',
  resolved: 'Odstraněno',
  closed: 'Uzavřena',
};

const inventoryMovementLabels: Record<InventoryMovementType, string> = {
  in: 'Příjem',
  out: 'Výdej',
  adjust: 'Odpis',
};

const inventoryCardTypeLabels: Record<InventoryCardType, string> = {
  in: 'Příjemka',
  out: 'Výdejka',
  adjust: 'Odpis',
};

function breakfastStatusLabel(status: BreakfastStatus | null | undefined): string {
  return status ? statusLabels[status] : '-';
}

function lostFoundStatusLabel(status: LostFoundStatus | null | undefined): string {
  return status ? lostFoundStatusLabels[status] : '-';
}

const lostFoundTagLabels: Record<string, string> = {
  kontaktova: 'Kontaktová',
  nezastizen: 'Nezastižen',
  vyzvedne: 'Vyzvedne',
  odesleme: 'Odešleme',
};

function lostFoundTagLabel(tag: string): string {
  return lostFoundTagLabels[tag] ?? tag;
}

function lostFoundTypeLabel(itemType: LostFoundType | null | undefined): string {
  return itemType ? lostFoundTypeLabels[itemType] : '-';
}

function issuePriorityLabel(priority: IssuePriority | null | undefined): string {
  return priority ? issuePriorityLabels[priority] : '-';
}

function issueStatusLabel(status: IssueStatus | null | undefined): string {
  return status ? issueStatusLabels[status] : '-';
}

function inventoryMovementLabel(movementType: InventoryMovementType | null | undefined): string {
  return movementType ? inventoryMovementLabels[movementType] : '-';
}

function inventoryCardTypeLabel(cardType: InventoryCardType | null | undefined): string {
  return cardType ? inventoryCardTypeLabels[cardType] : '-';
}

function compareRoomNumbers(left: string, right: string): number {
  const leftMatch = left.match(/\d+/);
  const rightMatch = right.match(/\d+/);
  if (leftMatch && rightMatch) {
    const numericDiff = Number(leftMatch[0]) - Number(rightMatch[0]);
    if (numericDiff !== 0) {
      return numericDiff;
    }
  } else if (leftMatch) {
    return -1;
  } else if (rightMatch) {
    return 1;
  }
  return left.localeCompare(right, 'cs-CZ', { numeric: true, sensitivity: 'base' });
}

function prepareBreakfastListItems(items: BreakfastOrder[]): BreakfastOrder[] {
  return [...items]
    .filter((item) => item.guest_count > 0)
    .sort((left, right) => compareRoomNumbers(left.room_number, right.room_number));
}

type BreakfastOverviewStats = {
  totalBreakfasts: number;
  servedBreakfasts: number;
  remainingBreakfasts: number;
};

function buildBreakfastOverviewStats(items: BreakfastOrder[]): BreakfastOverviewStats {
  const totalBreakfasts = items.reduce((sum, item) => sum + item.guest_count, 0);
  const servedBreakfasts = items
    .filter((item) => item.status === 'served')
    .reduce((sum, item) => sum + item.guest_count, 0);
  return {
    totalBreakfasts,
    servedBreakfasts,
    remainingBreakfasts: Math.max(0, totalBreakfasts - servedBreakfasts),
  };
}

function countOpenIssues(items: Issue[]): number {
  return items.filter((item) => item.status !== 'resolved' && item.status !== 'closed').length;
}

function countCriticalIssues(items: Issue[]): number {
  return items.filter((item) => item.priority === 'critical' && item.status !== 'closed').length;
}

function countStoredLostFound(items: LostFoundItem[]): number {
  return items.filter((item) => item.status === 'stored' || item.status === 'new').length;
}

class HttpError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, message: string, detail: unknown = null) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

async function buildHttpError(response: Response): Promise<HttpError> {
  const status = response.status;
  const raw = await response.text();
  let detail: unknown = null;
  let message = raw || `HTTP ${status}`;
  if (raw) {
    try {
      const parsed = JSON.parse(raw) as { detail?: unknown };
      detail = parsed;
      if (parsed && typeof parsed.detail === 'string') {
        message = parsed.detail;
      } else if (parsed && Array.isArray(parsed.detail)) {
        const messages = parsed.detail
          .map((item) => (typeof item === 'object' && item && 'msg' in item && typeof item.msg === 'string' ? item.msg : null))
          .filter((item): item is string => item !== null);
        if (messages.length > 0) {
          message = messages.join(' ');
        }
      }
    } catch {
      detail = raw;
    }
  }
  return new HttpError(status, message, detail);
}

function normalizeHeaders(headers?: HeadersInit): Record<string, string> {
  if (!headers) {
    return {};
  }
  if (headers instanceof Headers) {
    const entries: Record<string, string> = {};
    headers.forEach((value, key) => {
      entries[key] = value;
    });
    return entries;
  }
  if (Array.isArray(headers)) {
    return headers.reduce<Record<string, string>>((acc, [key, value]) => {
      acc[key] = value;
      return acc;
    }, {});
  }
  return { ...headers };
}

async function fetchJson<T>(input: string, init?: RequestInit): Promise<T> {
  const method = init?.method ?? 'GET';
  const url = new URL(input, window.location.origin);
  const path = url.pathname;
  let body: Record<string, unknown> | undefined;
  if (typeof init?.body === 'string') {
    try {
      body = JSON.parse(init.body) as Record<string, unknown>;
    } catch {
      body = undefined;
    }
  }

  if (path === '/api/v1/breakfast' && method === 'GET') return (await apiClient.listBreakfastOrdersApiV1BreakfastGet({ service_date: url.searchParams.get('service_date'), status: url.searchParams.get('status') as BreakfastStatus | null })) as T;
  if (path === '/api/v1/breakfast/daily-summary' && method === 'GET') return (await apiClient.getDailySummaryApiV1BreakfastDailySummaryGet({ service_date: url.searchParams.get('service_date') ?? '' })) as T;
  const breakfastId = path.match(/^\/api\/v1\/breakfast\/(\d+)$/);
  if (breakfastId && method === 'GET') return (await apiClient.getBreakfastOrderApiV1BreakfastOrderIdGet(Number(breakfastId[1]))) as T;
  if (breakfastId && method === 'PUT') return (await apiClient.updateBreakfastOrderApiV1BreakfastOrderIdPut(Number(breakfastId[1]), body as BreakfastOrderCreate)) as T;
  if (path === '/api/v1/breakfast' && method === 'POST') return (await apiClient.createBreakfastOrderApiV1BreakfastPost(body as BreakfastOrderCreate)) as T;

  if (path === '/api/v1/lost-found' && method === 'GET') return (await apiClient.listLostFoundItemsApiV1LostFoundGet({ type: url.searchParams.get('type') as LostFoundItemType | null, status: url.searchParams.get('status') as LostFoundStatus | null, category: url.searchParams.get('category') })) as T;
  const lostFoundId = path.match(/^\/api\/v1\/lost-found\/(\d+)$/);
  if (lostFoundId && method === 'GET') return (await apiClient.getLostFoundItemApiV1LostFoundItemIdGet(Number(lostFoundId[1]))) as T;
  if (lostFoundId && method === 'PUT') return (await apiClient.updateLostFoundItemApiV1LostFoundItemIdPut(Number(lostFoundId[1]), body as LostFoundItemCreate)) as T;
  if (path === '/api/v1/lost-found' && method === 'POST') return (await apiClient.createLostFoundItemApiV1LostFoundPost(body as LostFoundItemCreate)) as T;

  if (path === '/api/v1/issues' && method === 'GET') return (await apiClient.listIssuesApiV1IssuesGet({ priority: url.searchParams.get('priority') as IssuePriority | null, status: url.searchParams.get('status') as IssueStatus | null, location: url.searchParams.get('location'), room_number: url.searchParams.get('room_number') })) as T;
  const issueId = path.match(/^\/api\/v1\/issues\/(\d+)$/);
  if (issueId && method === 'GET') return (await apiClient.getIssueApiV1IssuesIssueIdGet(Number(issueId[1]))) as T;
  if (issueId && method === 'PUT') return (await apiClient.updateIssueApiV1IssuesIssueIdPut(Number(issueId[1]), body as IssueCreate)) as T;
  if (path === '/api/v1/issues' && method === 'POST') return (await apiClient.createIssueApiV1IssuesPost(body as IssueCreate)) as T;

  if (path === '/api/v1/inventory' && method === 'GET') {
    const response = await fetch(`${path}${url.search}`, { credentials: 'include' });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  const inventoryId = path.match(/^\/api\/v1\/inventory\/(\d+)$/);
  if (inventoryId && method === 'GET') {
    const response = await fetch(path, { credentials: 'include' });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (inventoryId && method === 'PUT') {
    const csrf = readCsrfToken();
    const headers = normalizeHeaders(init?.headers);
    headers['Content-Type'] = 'application/json';
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'PUT',
      credentials: 'include',
      headers,
      body: init?.body,
    });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (path === '/api/v1/inventory' && method === 'POST') {
    const csrf = readCsrfToken();
    const headers = normalizeHeaders(init?.headers);
    headers['Content-Type'] = 'application/json';
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'POST',
      credentials: 'include',
      headers,
      body: init?.body,
    });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  const inventoryMoveId = path.match(/^\/api\/v1\/inventory\/(\d+)\/movements$/);
  if (inventoryMoveId && method === 'POST') {
    const csrf = readCsrfToken();
    const headers = normalizeHeaders(init?.headers);
    headers['Content-Type'] = 'application/json';
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'POST',
      credentials: 'include',
      headers,
      body: init?.body,
    });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }


  if (path === '/api/v1/users' && method === 'GET') {
    const response = await fetch(path, { credentials: 'include' });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (path === '/api/v1/users' && method === 'POST') {
    const csrf = readCsrfToken();
    const headers = normalizeHeaders(init?.headers);
    headers['Content-Type'] = 'application/json';
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'POST',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  const userId = path.match(/^\/api\/v1\/users\/(\d+)$/);
  if (userId && method === 'PATCH') {
    const csrf = readCsrfToken();
    const headers = normalizeHeaders(init?.headers);
    headers['Content-Type'] = 'application/json';
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'PATCH',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (userId && method === 'DELETE') {
    const csrf = readCsrfToken();
    const headers = normalizeHeaders(init?.headers);
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method,
      credentials: 'include',
      headers,
    });
    if (!response.ok) throw await buildHttpError(response);
    return undefined as T;
  }
  const userActiveId = path.match(/^\/api\/v1\/users\/(\d+)\/active$/);
  if (userActiveId && method === 'PATCH') {
    const csrf = readCsrfToken();
    const headers = normalizeHeaders(init?.headers);
    headers['Content-Type'] = 'application/json';
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'PATCH',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  const userPasswordId = path.match(/^\/api\/v1\/users\/(\d+)\/password(\/reset)?$/);
  if (userPasswordId && method === 'POST') {
    const csrf = readCsrfToken();
    const headers = normalizeHeaders(init?.headers);
    headers['Content-Type'] = 'application/json';
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'POST',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw await buildHttpError(response);
    if (response.status === 204) {
      return undefined as T;
    }
    return (await response.json()) as T;
  }

  if (path === '/api/auth/admin/hint' && method === 'POST') {
    const csrf = readCsrfToken();
    const headers = normalizeHeaders(init?.headers);
    headers['Content-Type'] = 'application/json';
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'POST',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }

  if (path === '/api/v1/admin/settings/smtp' && method === 'GET') {
    const response = await fetch(path, { credentials: 'include' });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (path === '/api/v1/admin/settings/smtp/status' && method === 'GET') {
    const response = await fetch(path, { credentials: 'include' });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (path === '/api/v1/admin/settings/smtp' && method === 'PUT') {
    const csrf = readCsrfToken();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'PUT',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (path === '/api/v1/admin/settings/smtp/test-email' && method === 'POST') {
    const csrf = readCsrfToken();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'POST',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (path === '/api/v1/admin/settings/breakfast-sync' && method === 'GET') {
    const response = await fetch(path, { credentials: 'include' });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (path === '/api/v1/admin/settings/breakfast-import-logs' && method === 'GET') {
    const response = await fetch(`${path}${url.search}`, { credentials: 'include' });
    if (!response.ok) throw await buildHttpError(response);
    return (await response.json()) as T;
  }
  if (path === '/api/v1/admin/profile' && method === 'GET') {
    const response = await fetch(path, { credentials: 'include' });
    if (!response.ok) throw new Error(await response.text());
    return (await response.json()) as T;
  }
  if (path === '/api/v1/admin/profile' && method === 'PUT') {
    const csrf = readCsrfToken();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (csrf) {
      headers['x-csrf-token'] = csrf;
    }
    const response = await fetch(path, {
      method: 'PUT',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await response.text());
    return (await response.json()) as T;
  }
  const directHeaders = normalizeHeaders(init?.headers);
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    const csrf = readCsrfToken();
    if (csrf) {
      directHeaders['x-csrf-token'] = csrf;
    }
  }
  const directResponse = await fetch(path + url.search, {
    ...init,
    credentials: 'include',
    headers: directHeaders,
  });
  if (!directResponse.ok) {
    throw await buildHttpError(directResponse);
  }
  if (directResponse.status === 204) {
    return undefined as T;
  }
  return (await directResponse.json()) as T;
}

function formatDateTime(value: string | null): string {
  if (!value) {
    return '-';
  }
  return new Date(value).toLocaleString('cs-CZ');
}


function formatShortDateTime(value: string | null): string {
  if (!value) {
    return '-';
  }
  return new Date(value).toLocaleString('cs-CZ', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function hoursOpenSince(value: string | null): string {
  if (!value) {
    return '-';
  }
  const diffMs = Date.now() - new Date(value).getTime();
  return `${Math.max(0, Math.floor(diffMs / 3_600_000))} h`;
}

function inventoryThumbSrc(item: { id: number; pictogram_thumb_path?: string | null }): string | null {
  return item.pictogram_thumb_path ? `/api/v1/inventory/${item.id}/pictogram/thumb` : null;
}

async function uploadInventoryPictogram(itemId: number, file: File): Promise<void> {
  const formData = new FormData();
  formData.append('file', file);
  await fetchJson<InventoryItem>(`/api/v1/inventory/${itemId}/pictogram`, {
    method: 'POST',
    body: formData,
  });
}

function InventoryThumb({
  item,
  alt,
  size = 'list',
}: {
  item: { id: number; name: string; pictogram_thumb_path?: string | null };
  alt?: string;
  size?: 'list' | 'detail' | 'form';
}): JSX.Element {
  const src = inventoryThumbSrc(item);
  return (
    <div className={`k-inventory-thumb k-inventory-thumb--${size}`} aria-hidden={src ? undefined : 'true'}>
      {src ? (
        <img src={src} alt={alt ?? `Miniatura položky ${item.name}`} />
      ) : (
        <span className="k-inventory-thumb-letter">{item.name.slice(0, 1).toUpperCase()}</span>
      )}
    </div>
  );
}

type DietKey = 'diet_no_gluten' | 'diet_no_milk' | 'diet_no_pork';

const dietIconSources: Record<DietKey, string> = {
  diet_no_gluten: noGlutenIcon,
  diet_no_milk: noMilkIcon,
  diet_no_pork: noPorkIcon,
};

type DietToggleProps = {
  active: boolean;
  label: string;
  disabled?: boolean;
  onToggle: () => void;
  children: React.ReactNode;
};

function DietToggleButton({ active, label, disabled, onToggle, children }: DietToggleProps): JSX.Element {
  return (
    <button
      type="button"
      className={`k-diet-toggle${active ? ' k-diet-toggle--active' : ''}`}
      aria-pressed={active}
      aria-label={label}
      title={label}
      onClick={onToggle}
      disabled={disabled}
    >
      {children}
    </button>
  );
}

function DietIcon({ kind }: { kind: DietKey }): JSX.Element {
  return (
    <img className="k-diet-pictogram" src={dietIconSources[kind]} alt="" aria-hidden="true" />
  );
}

function breakfastActorRole(auth: AuthProfile | null | undefined): Role | null {
  return auth?.activeRole ?? auth?.role ?? null;
}

function isBreakfastManager(auth: AuthProfile | null | undefined): boolean {
  const actorRole = breakfastActorRole(auth);
  const roles = auth?.roles ?? [];
  return actorRole === 'admin' || actorRole === 'recepce' || roles.includes('recepce');
}

function isBreakfastOperator(auth: AuthProfile | null | undefined): boolean {
  const actorRole = breakfastActorRole(auth);
  const roles = auth?.roles ?? [];
  return actorRole === 'admin' || actorRole === 'snídaně' || roles.includes('snídaně');
}

function issueActorRole(auth: AuthProfile | null | undefined): Role | null {
  return auth?.activeRole ?? auth?.role ?? null;
}

function isIssueAdmin(auth: AuthProfile | null | undefined): boolean {
  return issueActorRole(auth) === 'admin';
}

function isIssueMaintenance(auth: AuthProfile | null | undefined): boolean {
  return issueActorRole(auth) === 'údržba';
}

function DashboardLive(): JSX.Element {
  const [todayCount, setTodayCount] = React.useState<number | null>(null);
  const [tomorrowCount, setTomorrowCount] = React.useState<number | null>(null);
  const [unresolvedIssuesCount, setUnresolvedIssuesCount] = React.useState<number | null>(null);
  const [unprocessedLostFoundCount, setUnprocessedLostFoundCount] = React.useState<number | null>(null);
  const [stockTotal, setStockTotal] = React.useState<number | null>(null);
  const [stockItemCount, setStockItemCount] = React.useState<number | null>(null);

  React.useEffect(() => {

    const today = currentDateForTimeZone();
    const tomorrowDate = new Date();
    tomorrowDate.setDate(tomorrowDate.getDate() + 1);
    const tomorrow = currentDateForTimeZone(tomorrowDate);

    let active = true;
    Promise.all([
      fetchJson<BreakfastSummary>(`/api/v1/breakfast/daily-summary?service_date=${today}`),
      fetchJson<BreakfastSummary>(`/api/v1/breakfast/daily-summary?service_date=${tomorrow}`),
      fetchJson<Issue[]>('/api/v1/issues'),
      fetchJson<LostFoundItem[]>('/api/v1/lost-found?status=new'),
      fetchJson<InventoryItem[]>('/api/v1/inventory'),
    ])
      .then(([todaySummary, tomorrowSummary, issues, lostFoundItems, inventoryItems]) => {
        if (!active) {
          return;
        }
        setTodayCount(todaySummary.total_guests);
        setTomorrowCount(tomorrowSummary.total_guests);
        setUnresolvedIssuesCount(issues.filter((item) => item.status !== 'resolved').length);
        setUnprocessedLostFoundCount(lostFoundItems.length);
        setStockTotal(inventoryItems.reduce((total, item) => total + item.current_stock, 0));
        setStockItemCount(inventoryItems.length);
      })
      .catch(() => {
        if (!active) {
          return;
        }
        setTodayCount(null);
        setTomorrowCount(null);
        setUnresolvedIssuesCount(null);
        setUnprocessedLostFoundCount(null);
        setStockTotal(null);
        setStockItemCount(null);
      });

    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="k-page" data-testid="dashboard-page">
      
      <h1>Přehled</h1>
      
      {(
        <div className="k-grid cards-4 k-dashboard-cards">
          <Card title="Snídaně dnes a zítra">
            <strong>{metricValue(todayCount)}</strong>
            <p>Zítra: {metricValue(tomorrowCount)}</p>
          </Card>
          <Card title="Neopravené závady">
            <strong>{metricValue(unresolvedIssuesCount)}</strong>
            <p>Aktuálně otevřené závady</p>
          </Card>
          <Card title="Nezpracované nálezy">
            <strong>{metricValue(unprocessedLostFoundCount)}</strong>
            <p>Položky čekající na zpracování</p>
          </Card>
          <Card title="Stav skladu">
            <strong>{metricValue(stockTotal)}</strong>
            <p>Položek v evidenci: {metricValue(stockItemCount)}</p>
          </Card>
        </div>
      )}
    </main>
  );
}

function BreakfastList(): JSX.Element {
  const auth = useAuth();
  const actorRole = auth?.activeRole ?? auth?.role ?? null;
  const roles = (auth?.roles ?? []).map((role) => normalizeRole(role));
  const breakfastRole = normalizeRole('snidane');
  const isAdmin = actorRole === 'admin';
  const isRecepce = isAdmin || actorRole === 'recepce' || roles.includes('recepce');
  const isBreakfast = isAdmin || actorRole === breakfastRole || roles.includes(breakfastRole);
  const isServingView = actorRole === breakfastRole && !isRecepce && !isAdmin;
  const canImport = isRecepce || isAdmin;
  const canReactivate = isRecepce || isAdmin;
  const canEditDiet = actorRole === 'recepce' || isAdmin;
  const today = currentDateForTimeZone(new Date(), 'Europe/Prague');
  const minutesNow = currentMinutesForTimeZone(new Date(), 'Europe/Prague');

  const [serviceDate, setServiceDate] = React.useState(() => toLocalDateInputValue());
  const canServe = isAdmin || ((isBreakfast || isRecepce) && serviceDate === today && minutesNow >= 300 && minutesNow <= 660);
  const [items, setItems] = React.useState<BreakfastOrder[]>([]);
  const [summary, setSummary] = React.useState<BreakfastSummary | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [search, setSearch] = React.useState('');
  const [saveBusy, setSaveBusy] = React.useState(false);
  const [saveInfo, setSaveInfo] = React.useState<string | null>(null);

  const breakfastRequestSequence = React.useRef(0);
  const displayedDate = React.useRef(serviceDate);
  displayedDate.current = serviceDate;
  const loadDay = React.useCallback((targetDate: string) => {
    const sequence = ++breakfastRequestSequence.current;
    let active = true;
    fetchJson<BreakfastDailyOverview>(`/api/v1/breakfast/daily-overview?service_date=${targetDate}`)
      .then(({ orders, summary: dailySummary }) => {
        if (!active || sequence !== breakfastRequestSequence.current || targetDate !== displayedDate.current) {
          return;
        }
        setItems(orders);
        setSummary(dailySummary);
        setError(null);
      })
      .catch(() => {
        if (!active || sequence !== breakfastRequestSequence.current || targetDate !== displayedDate.current) {
          return;
        }
        setError('Nepodařilo se načíst seznam snídaní.');
      });
    return () => {
      active = false;
    };
  }, []);

  React.useEffect(() => {
    setSaveInfo(null);
    const cleanup = loadDay(serviceDate);
    return () => {
      if (cleanup) cleanup();
    };
  }, [loadDay, serviceDate]);

  React.useEffect(() => {
    const refresh = () => { if (document.visibilityState === 'visible') loadDay(serviceDate); };
    const timer = window.setInterval(refresh, 60_000);
    window.addEventListener('focus', refresh);
    window.addEventListener('pageshow', refresh);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', refresh);
      window.removeEventListener('pageshow', refresh);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [loadDay, serviceDate]);

  const visibleItems = React.useMemo(() => prepareBreakfastListItems(items), [items]);

  const mergeOrderWithDraft = (order: BreakfastOrder): BreakfastOrder => order;

  const effectiveVisibleItems = React.useMemo(
    () => visibleItems.map((item) => mergeOrderWithDraft(item)),
    [mergeOrderWithDraft, visibleItems],
  );
  const overviewStats = React.useMemo(
    () => buildBreakfastOverviewStats(effectiveVisibleItems),
    [effectiveVisibleItems],
  );

  const filteredItems = visibleItems.filter((item) => {
    const effectiveItem = mergeOrderWithDraft(item);
    const term = search.trim().toLowerCase();
    if (!term || isServingView) {
      return true;
    }
    return effectiveItem.room_number.toLowerCase().includes(term) || (effectiveItem.guest_name ?? '').toLowerCase().includes(term);
  });

  const updateOrder = async (order: BreakfastOrder, updates: Partial<BreakfastPayload>): Promise<BreakfastOrder> => {
    const updated = await fetchJson<BreakfastOrder>(`/api/v1/breakfast/${order.id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updates),
    });
    setItems((prev) => prev.map((item) => (item.id === order.id ? updated : item)));
    return updated;
  };

  const saveOrderUpdates = (order: BreakfastOrder, updates: Partial<BreakfastPayload>, successMessage?: string): void => {
    setError(null);
    void updateOrder(order, updates)
      .then(() => {
        if (successMessage) setSaveInfo(successMessage);
      })
      .catch((saveError) => {
        setError(saveError instanceof Error ? saveError.message : 'Uložení změn snídaní selhalo.');
      });
  };

  const dietBusy = React.useRef(false);
  const [dietSaving, setDietSaving] = React.useState(false);
  const [dietError, setDietError] = React.useState<string | null>(null);
  const toggleDiet = async (order: BreakfastOrder, reservation: NonNullable<BreakfastOrder['reservations']>[number], key: DietKey): Promise<void> => {
    if (!canEditDiet || dietBusy.current) return;
    dietBusy.current = true;
    setDietSaving(true);
    setDietError(null);
    try {
      await apiClient.updateReservationDietApiV1BreakfastOrderIdReservationsReservationIdDietPatch(order.id, reservation.reservation_id, {
        kind: key, enabled: !reservation[key], version: reservation.version,
      });
    } catch {
      setDietError('Dietu se nepodařilo uložit. Pobyt mohl mezitím změnit jiný uživatel; přehled se obnoví.');
    } finally {
      if (displayedDate.current === serviceDate) loadDay(serviceDate);
      dietBusy.current = false;
      setDietSaving(false);
    }
  };

  const markServed = (order: BreakfastOrder): void => {
    const effectiveOrder = mergeOrderWithDraft(order);
    if (!canServe || effectiveOrder.status === 'served') {
      return;
    }
    saveOrderUpdates(order, { status: 'served' });
  };

  const reactivate = (order: BreakfastOrder): void => {
    const effectiveOrder = mergeOrderWithDraft(order);
    if (!canReactivate || effectiveOrder.status !== 'served') {
      return;
    }
    saveOrderUpdates(order, { status: 'pending' });
  };

  const reactivateAll = async (): Promise<void> => {
    if (!canReactivate) {
      return;
    }
    const csrf = readCsrfToken();
    await fetchJson<void>(`/api/v1/breakfast/reactivate-all?service_date=${serviceDate}`, {
      method: 'POST',
      headers: csrf ? { 'x-csrf-token': csrf } : undefined,
    });
    loadDay(serviceDate);
  };

  const renderDietToggles = (
    data: { diet_no_gluten?: boolean; diet_no_milk?: boolean; diet_no_pork?: boolean },
    onToggle: (key: DietKey) => void,
    disabled: boolean,
  ): JSX.Element => (
    <div className="k-diet-toggle-group">
      <DietToggleButton active={Boolean(data.diet_no_gluten)} label="Bez lepku" disabled={disabled} onToggle={() => onToggle('diet_no_gluten')}>
        <DietIcon kind="diet_no_gluten" />
      </DietToggleButton>
      <DietToggleButton active={Boolean(data.diet_no_milk)} label="Bez laktózy" disabled={disabled} onToggle={() => onToggle('diet_no_milk')}>
        <DietIcon kind="diet_no_milk" />
      </DietToggleButton>
      <DietToggleButton active={Boolean(data.diet_no_pork)} label="Bez vepřového" disabled={disabled} onToggle={() => onToggle('diet_no_pork')}>
        <DietIcon kind="diet_no_pork" />
      </DietToggleButton>
    </div>
  );

  const renderReservationDiets = (item: BreakfastOrder): JSX.Element => <span>{(item.reservations ?? []).length ? item.reservations!.map((reservation) => <span className="k-breakfast-reservation-diets" key={reservation.reservation_id}>
    {item.reservations!.length > 1 ? <strong>{reservation.guest_name ?? `Pobyt ${reservation.reservation_id}`}</strong> : null}
    {renderDietToggles(reservation, (key) => void toggleDiet(item, reservation, key), !canEditDiet || dietSaving)}
    <small>Pro celý pobyt{reservation.arrival && reservation.departure ? ` ${reservation.arrival} – ${reservation.departure}` : ''}</small>
  </span>) : <span title="Obnovte rezervace z Better Hotel API.">Chybí vazba na pobyt</span>}</span>;

  const renderActiveDiets = (data: { diet_no_gluten?: boolean; diet_no_milk?: boolean; diet_no_pork?: boolean }): JSX.Element | null => {
    const active = [
      data.diet_no_gluten ? <span key="gluten" className="k-diet-icon k-diet-icon--active" title="Bezlepková strava"><DietIcon kind="diet_no_gluten" /></span> : null,
      data.diet_no_milk ? <span key="milk" className="k-diet-icon k-diet-icon--active" title="Bez laktózy"><DietIcon kind="diet_no_milk" /></span> : null,
      data.diet_no_pork ? <span key="pork" className="k-diet-icon k-diet-icon--active" title="Strava bez vepřového masa"><DietIcon kind="diet_no_pork" /></span> : null,
    ].filter(Boolean);
    return active.length ? <span className="k-diet-toggle-group">{active}</span> : null;
  };

  const renderActionButton = (order: BreakfastOrder, effectiveItem: BreakfastOrder): JSX.Element => {
    if (effectiveItem.status === 'served') {
      if (canReactivate) {
        return <button className="k-button secondary" type="button" onClick={() => reactivate(order)}>Vrátit výdej</button>;
      }
      return <button className="k-button secondary" type="button" disabled aria-pressed="true">Vydáno</button>;
    }
    if (effectiveItem.status === 'cancelled') {
      return <button className="k-button secondary" type="button" disabled>Zrušeno</button>;
    }
    return <button className="k-button" type="button" onClick={() => markServed(order)} disabled={!canServe}>Vydat</button>;
  };


  const listItems = isServingView ? visibleItems : filteredItems;
  const guestDisplay = (order: BreakfastOrder): string => order.guest_names || order.guest_name || `Pokoj ${order.room_number}`;
  const countryDisplay = (order: BreakfastOrder): string => order.country_code
    ? new Intl.DisplayNames(['cs-CZ'], { type: 'region' }).of(order.country_code) ?? order.country_code
    : '—';
  const breakfastImportStamp = summary?.source_imported_at
    ? formatShortDateTime(summary.source_imported_at)
    : 'nenalezeno';
  const compactList = (
    <div className="k-breakfast-serving-list" data-testid="breakfast-serving-mobile-list">
      {listItems.map((item) => {
        const effectiveItem = mergeOrderWithDraft(item);
        return (
          <article key={item.id} className={`k-breakfast-serving-row${effectiveItem.status === 'served' ? ' k-breakfast-serving-row--served' : ''}`} data-testid="breakfast-serving-mobile-row">
            <div className="k-breakfast-serving-row__main">
              <strong className="k-breakfast-serving-row__room" title={effectiveItem.room_number}>{effectiveItem.room_number}</strong>
              <span className="k-breakfast-serving-row__guest" title={guestDisplay(effectiveItem)}>{guestDisplay(effectiveItem)}</span>
              <span className="k-breakfast-serving-row__country">{countryDisplay(effectiveItem)}</span>
              <span className="k-breakfast-serving-row__count">Snídaní: {effectiveItem.guest_count}</span>
              <span className="k-breakfast-serving-row__note-inline" title={effectiveItem.note ?? ''}>{effectiveItem.note || '—'}</span>
              <span className="k-breakfast-serving-row__diets">{renderActiveDiets(effectiveItem)}</span>
              <span className="k-breakfast-serving-row__action">{renderActionButton(item, effectiveItem)}</span>
            </div>
            {canEditDiet ? <details><summary>Diety pobytu</summary>{renderReservationDiets(item)}</details> : null}
          </article>
        );
      })}
    </div>
  );

  return (
    <main className="k-page k-breakfast-serving-page" data-testid="breakfast-list-page">
      <h1>Snídaně</h1>
      
      {error ? (
        <StateView title="Chyba" description={error} stateKey="error" action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>} />
      ) : (
        <>
          <DateNavigation value={serviceDate} onChange={setServiceDate} />
          {saveInfo ? <p className="k-text-success">{saveInfo}</p> : null}
          {dietError ? <p className="k-text-error" role="alert">{dietError}</p> : null}
          {listItems.length === 0 ? (
            <StateView title="Prázdný stav" description={isServingView ? 'Na vybraný den nejsou naplánované žádné snídaně.' : 'Nebyly nalezeny žádné objednávky.'} stateKey="empty" />
          ) : (
            <>
              {compactList}
              <DataTable
              headers={['Pokoj', 'Ubytovaní', 'Národnost', 'Snídaní', 'Diety', 'Poznámka', 'Akce']}
              rows={listItems.map((item) => {
                const effectiveItem = mergeOrderWithDraft(item);
                const rowClass = effectiveItem.status === 'served' ? 'k-row-muted' : '';
                const action = renderActionButton(item, effectiveItem);

                if (isServingView) {
                  return [
                    <span className={rowClass}>{effectiveItem.room_number}</span>,
                    <span className={rowClass}>{guestDisplay(effectiveItem)}</span>,
                    <span className={rowClass}>{countryDisplay(effectiveItem)}</span>,
                    <span className={rowClass}>{effectiveItem.guest_count}</span>,
                    <span className={rowClass}>{renderActiveDiets(effectiveItem)}</span>,
                    <span className={rowClass}>{effectiveItem.note || '-'}</span>,
                    action,
                  ];
                }

                return [
                  <span className={rowClass}>{effectiveItem.room_number}</span>,
                  <span className={rowClass}>{guestDisplay(effectiveItem)}</span>,
                  <span className={rowClass}>{countryDisplay(effectiveItem)}</span>,
                  <span className={rowClass}>{effectiveItem.guest_count}</span>,
                    <span className={rowClass}>{renderReservationDiets(item)}</span>,
                  <span className={rowClass}>{effectiveItem.note || '-'}</span>,
                  action,
                ];
              })}
            />
            </>
          )}
          <div className="k-grid cards-3">
            <Card title="Snídaní celkem"><strong>{overviewStats.totalBreakfasts}</strong></Card>
            <Card title="Vydáno"><strong>{overviewStats.servedBreakfasts}</strong></Card>
            <Card title="Zbývá vydat"><strong>{overviewStats.remainingBreakfasts}</strong></Card>
          </div>
          <p className="k-text-muted k-breakfast-overview-updated-at">
            Data aktualizována: {breakfastImportStamp}
          </p>
          <div className="k-toolbar"><a className="k-button secondary" href={`/api/v1/breakfast/export/daily?service_date=${encodeURIComponent(serviceDate)}`} target="_blank" rel="noopener noreferrer">Export snídaní (PDF)</a></div>
        </>
      )}
    </main>
  );
}

function BreakfastForm({ mode }: { mode: 'create' | 'edit' }): JSX.Element {
  const auth = useAuth();
  const canManage = isBreakfastManager(auth);
  const navigate = useNavigate();
  const { id } = useParams();
  const [payload, setPayload] = React.useState<BreakfastPayload>({
    service_date: toLocalDateInputValue(),
    room_number: '',
    guest_name: '',
    guest_count: 1,
    status: 'pending',
  });
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (mode !== 'edit' || !id) {
      return;
    }

    fetchJson<BreakfastOrder>(`/api/v1/breakfast/${id}`)
      .then((order) => {
        setPayload({
          service_date: order.service_date,
          room_number: order.room_number,
          guest_name: order.guest_name,
          guest_count: order.guest_count,
          status: order.status,
        });
      })
      .catch(() => {
        setError('Objednávku se nepodařilo načíst.');
      });
  }, [id, mode]);

  const save = async (): Promise<void> => {
    setError(null);
    const body: BreakfastPayload = payload;

    const init: RequestInit = {
      method: mode === 'create' ? 'POST' : 'PUT',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(body),
    };

    const target = mode === 'create' ? '/api/v1/breakfast' : `/api/v1/breakfast/${id}`;

    try {
      const saved = await fetchJson<BreakfastOrder>(target, init);
      navigate(`/snidane/${saved.id}`);
    } catch {
      setError('Objednávku se nepodařilo uložit.');
    }
  };

  return (
    <main className="k-page" data-testid={mode === 'create' ? 'breakfast-create-page' : 'breakfast-edit-page'}>
      
      <h1>{mode === 'create' ? 'Nová snídaně' : 'Upravit snídani'}</h1>
      
      {!canManage ? (
        <StateView
          title="Přístup odepřen"
          description="Snídaně může vytvářet a upravovat jen recepce nebo admin."
          stateKey="error"
          action={<Link className="k-button secondary" to="/snidane">Zpět na seznam</Link>}
        />
      ) : error ? (
        <StateView title="Chyba" description={error} stateKey="error" action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>} />
      ) : (
        <div className="k-card">
          <div className="k-toolbar">
            <Link className="k-nav-link" to="/snidane">
              Zpět na seznam
            </Link>
            <button className="k-button" type="button" onClick={() => void save()}>
              Uložit
            </button>
          </div>
          <div className="k-form-grid">
            <FormField id="service_date" label="Datum služby">
              <input
                id="service_date"
                type="date"
                className="k-input"
                value={payload.service_date}
                onChange={(event) => setPayload((prev) => ({ ...prev, service_date: event.target.value }))}
              />
            </FormField>
            <FormField id="room_number" label="Pokoj">
              <input
                id="room_number"
                className="k-input"
                value={payload.room_number}
                onChange={(event) => setPayload((prev) => ({ ...prev, room_number: event.target.value }))}
              />
            </FormField>
            <FormField id="guest_name" label="Host">
              <input
                id="guest_name"
                className="k-input"
                value={payload.guest_name}
                onChange={(event) => setPayload((prev) => ({ ...prev, guest_name: event.target.value }))}
              />
            </FormField>
            <FormField id="guest_count" label="Počet hostů">
              <input
                id="guest_count"
                type="number"
                min={1}
                className="k-input"
                value={payload.guest_count}
                onChange={(event) =>
                  setPayload((prev) => ({ ...prev, guest_count: Number(event.target.value) || 1 }))
                }
              />
            </FormField>
            <FormField id="status" label="Stav">
              <select
                id="status"
                className="k-select"
                value={payload.status}
                onChange={(event) =>
                  setPayload((prev) => ({ ...prev, status: event.target.value as BreakfastStatus }))
                }
              >
                <option value="pending">Čeká</option>
                <option value="preparing">Připravuje se</option>
                <option value="served">Vydáno</option>
                <option value="cancelled">Zrušeno</option>
              </select>
            </FormField>
          </div>
        </div>
      )}
    </main>
  );
}

function BreakfastDetail(): JSX.Element {
  const auth = useAuth();
  const canManage = isBreakfastManager(auth);
  const { id } = useParams();
  const [item, setItem] = React.useState<BreakfastOrder | null>(null);
  const [notFound, setNotFound] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!id) {
      return;
    }

    fetchJson<BreakfastOrder>(`/api/v1/breakfast/${id}`)
      .then((order) => {
        setItem(order);
        setNotFound(false);
      })
      .catch(() => {
        setNotFound(true);
        setError('Objednávka nebyla nalezena.');
      });
  }, [id]);

  return (
    <main className="k-page" data-testid="breakfast-detail-page">
      
      <h1>Detail snídaně</h1>
      
      {notFound ? (
        <StateView title="404" description={error ?? 'Objednávka neexistuje.'} stateKey="404" action={<Link className="k-button secondary" to="/snidane">Zpět na seznam</Link>} />
      ) : item ? (
        <div className="k-card">
          <div className="k-toolbar">
            <Link className="k-nav-link" to="/snidane">
              Zpět na seznam
            </Link>
            {canManage ? (
              <Link className="k-button" to={`/snidane/${item.id}/edit`}>
                Upravit
              </Link>
            ) : null}
          </div>
          <DataTable
            headers={['Položka', 'Hodnota']}
            rows={[
              ['Datum služby', item.service_date],
              ['Pokoj', item.room_number],
              ['Host', item.guest_name],
              ['Počet hostů', item.guest_count],
              ['Stav', breakfastStatusLabel(item.status)],
              ['Poznámka', item.note ?? '-'],
            ]}
          />
        </div>
      ) : (
        <SkeletonPage />
      )}
    </main>
  );
}

function HousekeepingAdmin(): JSX.Element {
  const auth = useAuth();
  const [activeView, setActiveView] = React.useState<'rooms' | 'issue' | 'lost_found'>('rooms');
  const [mode, setMode] = React.useState<'issue' | 'lost_found'>('issue');
  const [selectedRoom, setSelectedRoom] = React.useState('');
  const [description, setDescription] = React.useState('');
  const [photos, setPhotos] = React.useState<File[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const [success, setSuccess] = React.useState<string | null>(null);
  const [saving, setSaving] = React.useState(false);
  const galleryInputRef = React.useRef<HTMLInputElement | null>(null);
  const cameraInputRef = React.useRef<HTMLInputElement | null>(null);

  const resetForm = React.useCallback(() => {
    setSelectedRoom('');
    setDescription('');
    setPhotos([]);
    setError(null);
    setSuccess(null);
  }, []);

  const updatePhotos = React.useCallback((files: File[], append: boolean): void => {
    setPhotos((current) => {
      const merged = append ? [...current, ...files] : files;
      if (merged.length > 3) {
        setError('Lze připojit nejvýše 3 fotografie.');
        return merged.slice(0, 3);
      }
      setError((previous) => (previous === 'Lze připojit nejvýše 3 fotografie.' ? null : previous));
      return merged;
    });
  }, []);

  const onGalleryChange = (event: React.ChangeEvent<HTMLInputElement>): void => {
    updatePhotos(Array.from(event.target.files ?? []), true);
    event.target.value = '';
  };

  const onCameraChange = (event: React.ChangeEvent<HTMLInputElement>): void => {
    updatePhotos(Array.from(event.target.files ?? []), true);
    event.target.value = '';
  };

  const submit = async (): Promise<void> => {
    const shortDescription = description.trim();
    const roomValue = selectedRoom.trim();
    if (!roomValue) {
      setError('Vyberte pokoj.');
      return;
    }
    if (!shortDescription) {
      setError('Vyplňte krátký popis.');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      if (mode === 'issue') {
        const created = await fetchJson<Issue>('/api/v1/issues', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            title: shortDescription,
            description: shortDescription,
            location: `Pokoj ${roomValue}`,
            room_number: roomValue,
            status: 'new',
            priority: 'medium',
          }),
        });
        if (photos.length > 0) {
          const formData = new FormData();
          photos.forEach((file) => formData.append('photos', file));
          await fetchJson<MediaPhoto[]>(`/api/v1/issues/${created.id}/photos`, { method: 'POST', body: formData });
        }
      } else {
        const created = await fetchJson<LostFoundItem>('/api/v1/lost-found', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            item_type: 'found',
            category: 'Nález',
            description: shortDescription,
            location: `Pokoj ${roomValue}`,
            room_number: roomValue,
            event_at: new Date().toISOString(),
            status: 'new',
            tags: [],
          }),
        });
        if (photos.length > 0) {
          const formData = new FormData();
          photos.forEach((file) => formData.append('photos', file));
          await fetchJson<MediaPhoto[]>(`/api/v1/lost-found/${created.id}/photos`, { method: 'POST', body: formData });
        }
      }
      setSuccess(mode === 'issue' ? 'Závada byla odeslána.' : 'Nález byl odeslán.');
      resetForm();
    } catch {
      setError('Uložení záznamu selhalo.');
    } finally {
      setSaving(false);
    }
  };

  if (success) {
    return (
      <main className="k-page" data-testid="housekeeping-admin-page">
        
        <h1>Pokojská</h1>
        
        {<StateView title="Hotovo" description={success} stateKey="info" action={<button className="k-button" type="button" onClick={resetForm}>Nový záznam</button>} />}
      </main>
    );
  }

  return (
    <main className="k-page" data-testid="housekeeping-admin-page">
      
      <h1>Pokojská</h1>
      <div className="k-housekeeping-toggle" role="tablist" aria-label="Pohled pokojské">
        <button className={`k-housekeeping-toggle__button${activeView === 'rooms' ? ' k-housekeeping-toggle__button--active' : ''}`} type="button" role="tab" onClick={() => setActiveView('rooms')} aria-selected={activeView === 'rooms'}>Pokoje</button>
        <button className={`k-housekeeping-toggle__button${activeView === 'lost_found' ? ' k-housekeeping-toggle__button--active' : ''}`} type="button" role="tab" onClick={() => { setMode('lost_found'); setActiveView('lost_found'); }} aria-selected={activeView === 'lost_found'}>Nález</button>
        <button className={`k-housekeeping-toggle__button${activeView === 'issue' ? ' k-housekeeping-toggle__button--active' : ''}`} type="button" role="tab" onClick={() => { setMode('issue'); setActiveView('issue'); }} aria-selected={activeView === 'issue'}>Závada</button>
      </div>
      {activeView === 'rooms' ? <HousekeepingRooms /> : (
        <div className="k-card k-card--compact">
          {error ? <p className="k-text-error">{error}</p> : null}
          <div className="k-form-grid">
            <FormField id="housekeeping_room" label="Pokoj">
              <div className="k-housekeeping-room-grid" role="group" aria-label="Výběr pokoje">
                {HOUSEKEEPING_ROOMS.map((room) => (
                  <button
                    key={room}
                    className={`k-housekeeping-room-grid__button${selectedRoom === room ? ' k-housekeeping-room-grid__button--active' : ''}`}
                    type="button"
                    onClick={() => setSelectedRoom(room)}
                    aria-pressed={selectedRoom === room}
                  >
                    {room}
                  </button>
                ))}
              </div>
            </FormField>
            <FormField id="housekeeping_description" label={mode === 'issue' ? 'Krátký popis závady' : 'Krátký popis nálezu'}>
              <input id="housekeeping_description" className="k-input" maxLength={160} value={description} onChange={(event) => setDescription(event.target.value)} />
            </FormField>
            <FormField id="housekeeping_photos" label="Fotografie (max. 3)">
              <>
                <input ref={galleryInputRef} id="housekeeping_photos" type="file" className="k-input" multiple accept="image/*" onChange={onGalleryChange} hidden />
                <input ref={cameraInputRef} id="housekeeping_camera" type="file" className="k-input" accept="image/*" capture="environment" onChange={onCameraChange} hidden />
                <div className="k-toolbar">
                  <button className="k-button secondary" type="button" onClick={() => galleryInputRef.current?.click()} disabled={photos.length >= 3 || saving}>Vybrat fotografie</button>
                  <button className="k-button secondary" type="button" onClick={() => cameraInputRef.current?.click()} disabled={photos.length >= 3 || saving}>Vyfotit</button>
                </div>
              </>
            </FormField>
            {photos.length > 0 ? <p className="k-subtle">Vybráno fotografií: {photos.length}</p> : null}
          </div>
          <div className="k-toolbar">
            <button className="k-button" type="button" onClick={() => void submit()} disabled={saving}>Odeslat</button>
            <button className="k-button secondary" type="button" onClick={resetForm} disabled={saving}>Vyčistit</button>
          </div>
        </div>
      )}
    </main>
  );
}

function LostFoundList(): JSX.Element {
  const [items, setItems] = React.useState<LostFoundItem[]>([]);
  const [statusFilter, setStatusFilter] = React.useState<'all' | LostFoundStatus>('all');
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    const params = new URLSearchParams();
    if (statusFilter !== 'all') {
      params.set('status', statusFilter);
    }
    const query = params.toString();
    const url = query ? `/api/v1/lost-found?${query}` : '/api/v1/lost-found';
    fetchJson<LostFoundItem[]>(url)
      .then((response) => {
        setItems(response);
        setError(null);
      })
      .catch(() => setError('Nepodařilo se načíst nálezy.'));
  }, [statusFilter]);

  return (
    <main className="k-page" data-testid="lost-found-list-page">
      
      <h1>Ztráty a nálezy</h1>
      
      {error ? <StateView title="Chyba" description={error} stateKey="error" action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>} /> : items.length === 0 ? <StateView title="Prázdný stav" description="Žádný evidovaný nález." stateKey="empty" /> : (
        <>
          <div className="k-toolbar">
            <select className="k-select" aria-label="Filtr stavu" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as 'all' | LostFoundStatus)}>
              <option value="all">Všechny stavy</option>
              <option value="new">Nezpracováno</option>
              <option value="claimed">Zpracováno</option>
            </select>
          </div>
          <DataTable headers={['Stav', 'Pokoj', 'Popis', 'Vznik', 'Akce']} rows={items.map((item) => [lostFoundStatusLabel(item.status), item.room_number ?? '-', item.description, formatShortDateTime(item.event_at), <Link className="k-nav-link" key={item.id} to={`/ztraty-a-nalezy/${item.id}`}>Detail</Link>])} />
        </>
      )}
    </main>
  );
}

function LostFoundForm({ mode }: { mode: 'create' | 'edit' }): JSX.Element {
  const { id } = useParams();
  const navigate = useNavigate();
  const [payload, setPayload] = React.useState<LostFoundPayload>({
    item_type: 'found',
    description: '',
    category: '',
    location: '',
    room_number: '',
    event_at: localDateTimeInputToIsoUtc(currentDateTimeInputValue()),
    status: 'new',
    tags: [],
    claimant_name: '',
    claimant_contact: '',
    handover_note: '',
    claimed_at: null,
    returned_at: null,
  });
  const [error, setError] = React.useState<string | null>(null);
  const [photos, setPhotos] = React.useState<File[]>([]);

  React.useEffect(() => {
    if (mode !== 'edit' || !id) {
      return;
    }

    fetchJson<LostFoundItem>(`/api/v1/lost-found/${id}`)
      .then((item) => {
        setPayload({
          ...item,
          room_number: item.room_number ?? '',
          tags: item.tags ?? [],
          claimant_name: item.claimant_name ?? '',
          claimant_contact: item.claimant_contact ?? '',
          handover_note: item.handover_note ?? '',
        });
      })
      .catch(() => setError('Položku se nepodařilo načíst.'));
  }, [id, mode]);

  const save = async (): Promise<void> => {
    const body: LostFoundPayload = {
      ...payload,
      room_number: payload.room_number || null,
      claimant_name: payload.claimant_name || null,
      claimant_contact: payload.claimant_contact || null,
      handover_note: payload.handover_note || null,
    };

    const target = mode === 'create' ? '/api/v1/lost-found' : `/api/v1/lost-found/${id}`;
    const method = mode === 'create' ? 'POST' : 'PUT';

    try {
      const saved = await fetchJson<LostFoundItem>(target, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (photos.length > 0) {
        const formData = new FormData();
        photos.forEach((photo) => formData.append('photos', photo));
        await fetchJson<MediaPhoto[]>(`/api/v1/lost-found/${saved.id}/photos`, {
          method: 'POST',
          body: formData,
        });
      }
      navigate(`/ztraty-a-nalezy/${saved.id}`);
    } catch {
      setError('Položku se nepodařilo uložit.');
    }
  };

  return (
    <main className="k-page" data-testid={mode === 'create' ? 'lost-found-create-page' : 'lost-found-edit-page'}>
      
      <h1>{mode === 'create' ? 'Nová položka' : 'Upravit položku'}</h1>
      
      {error ? (
        <StateView title="Chyba" description={error} stateKey="error" action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>} />
      ) : (
        <div className="k-card">
          <div className="k-toolbar">
            <Link className="k-nav-link" to="/ztraty-a-nalezy">
              Zpět na seznam
            </Link>
            <button className="k-button" type="button" onClick={() => void save()}>
              Uložit
            </button>
          </div>
          <div className="k-form-grid">
            <FormField id="item_type" label="Typ záznamu">
              <select
                id="item_type"
                className="k-select"
                value={payload.item_type}
                onChange={(event) => setPayload((prev) => ({ ...prev, item_type: event.target.value as LostFoundType }))}
              >
                <option value="found">Nalezeno</option>
                <option value="lost">Ztraceno</option>
              </select>
            </FormField>
            <FormField id="category" label="Kategorie">
              <input
                id="category"
                className="k-input"
                value={payload.category}
                onChange={(event) => setPayload((prev) => ({ ...prev, category: event.target.value }))}
              />
            </FormField>
            <FormField id="location" label="Místo nálezu/ztráty">
              <input
                id="location"
                className="k-input"
                value={payload.location}
                onChange={(event) => setPayload((prev) => ({ ...prev, location: event.target.value }))}
              />
            </FormField>
            <FormField id="room_number" label="Číslo pokoje (volitelné)">
              <input
                id="room_number"
                className="k-input"
                value={payload.room_number ?? ''}
                onChange={(event) => setPayload((prev) => ({ ...prev, room_number: event.target.value }))}
              />
            </FormField>
            <FormField id="event_at" label="Datum a čas">
              <input
                id="event_at"
                type="datetime-local"
                className="k-input"
                value={isoUtcToLocalDateTimeInput(payload.event_at ?? '')}
                onChange={(event) =>
                  setPayload((prev) => ({ ...prev, event_at: localDateTimeInputToIsoUtc(event.target.value) }))
                }
              />
            </FormField>
            <FormField id="status" label="Stav workflow">
              <select
                id="status"
                className="k-select"
                value={payload.status}
                onChange={(event) =>
                  setPayload((prev) => ({ ...prev, status: event.target.value as LostFoundStatus }))
                }
              >
                <option value="new">Nová</option>
                <option value="stored">Uskladněno</option>
                <option value="disposed">Zlikvidovat</option>
                <option value="claimed">Nárokováno</option>
                <option value="returned">Vráceno</option>
              </select>
            </FormField>
            <FormField id="tags" label="Tagy">
              <div className="k-toolbar">
                {Object.keys(lostFoundTagLabels).map((tag) => (
                  <label className="k-role-label" key={tag}>
                    <input
                      type="checkbox"
                      checked={(payload.tags ?? []).includes(tag)}
                      onChange={(event) => {
                        setPayload((prev) => {
                          const current = new Set(prev.tags ?? []);
                          if (event.target.checked) {
                            current.add(tag);
                          } else {
                            current.delete(tag);
                          }
                          return { ...prev, tags: Array.from(current) };
                        });
                      }}
                    />
                    {lostFoundTagLabel(tag)}
                  </label>
                ))}
              </div>
            </FormField>
            <FormField id="description" label="Popis položky">
              <textarea
                id="description"
                className="k-textarea"
                rows={3}
                value={payload.description}
                onChange={(event) => setPayload((prev) => ({ ...prev, description: event.target.value }))}
              />
            </FormField>
            <FormField id="claimant_name" label="Jméno nálezce/žadatele (volitelné)">
              <input
                id="claimant_name"
                className="k-input"
                value={payload.claimant_name ?? ''}
                onChange={(event) => setPayload((prev) => ({ ...prev, claimant_name: event.target.value }))}
              />
            </FormField>
            <FormField id="claimant_contact" label="Kontakt (volitelné)">
              <input
                id="claimant_contact"
                className="k-input"
                value={payload.claimant_contact ?? ''}
                onChange={(event) => setPayload((prev) => ({ ...prev, claimant_contact: event.target.value }))}
              />
            </FormField>
            <FormField id="handover_note" label="Předávací záznam (volitelné)">
              <textarea
                id="handover_note"
                className="k-textarea"
                rows={2}
                value={payload.handover_note ?? ''}
                onChange={(event) => setPayload((prev) => ({ ...prev, handover_note: event.target.value }))}
              />
            </FormField>
            <FormField id="lost_found_photos" label="Fotodokumentace (volitelné)">
              <input
                id="lost_found_photos"
                type="file"
                className="k-input"
                multiple
                accept="image/*"
                onChange={(event) => { const files = Array.from(event.target.files ?? []); setPhotos(files.slice(0, 3)); }}
              />
            </FormField>
          </div>
        </div>
      )}
    </main>
  );
}

function LostFoundDetail(): JSX.Element {
  const { id } = useParams();
  const [item, setItem] = React.useState<LostFoundItem | null>(null);
  const [photos, setPhotos] = React.useState<MediaPhoto[]>([]);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!id) {
      return;
    }
    fetchJson<LostFoundItem>(`/api/v1/lost-found/${id}`)
      .then((response) => {
        setItem(response);
        setError(null);
        return fetchJson<MediaPhoto[]>(`/api/v1/lost-found/${id}/photos`);
      })
      .then((media) => setPhotos(media ?? []))
      .catch(() => setError('Položka nebyla nalezena.'));
  }, [id]);

  const setWorkflowStatus = async (status: LostFoundStatus): Promise<void> => {
    if (!id) return;
    try {
      const updated = await fetchJson<LostFoundItem>(`/api/v1/lost-found/${id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status }),
      });
      setItem(updated);
    } catch {
      setError('Změna stavu nálezu selhala.');
    }
  };

  const deleteItem = async (): Promise<void> => {
    if (!id) return;
    const confirmed = window.confirm('Opravdu chcete smazat tento nález? Záznam zmizí ze seznamu nálezů a operaci nelze vrátit.');
    if (!confirmed) return;
    try {
      await fetchJson(`/api/v1/lost-found/${id}`, { method: 'DELETE' });
      window.location.assign('/admin/ztraty-a-nalezy');
    } catch {
      setError('Smazání položky selhalo.');
    }
  };

  return (
    <main className="k-page" data-testid="lost-found-detail-page">
      
      <h1>Detail nálezu</h1>
      
      {error ? <StateView title="404" description={error} /> : item ? (
        <div className="k-card">
          <div className="k-toolbar">
            <Link className="k-nav-link" to="/ztraty-a-nalezy">Zpět na seznam</Link>
            {item.status !== 'claimed' ? <button className="k-button" type="button" onClick={() => void setWorkflowStatus('claimed')}>Označit jako zpracováno</button> : null}
            {item.status !== 'new' ? <button className="k-button" type="button" onClick={() => void setWorkflowStatus('new')}>Vrátit do nezpracovaných</button> : null}
            <button className="k-button secondary danger" type="button" onClick={() => void deleteItem()}>Smazat</button>
          </div>
          <DataTable headers={['Položka', 'Hodnota']} rows={[[ 'Pokoj', item.room_number ?? '-'],[ 'Místo', item.location],[ 'Popis', item.description],[ 'Vznik', formatDateTime(item.event_at)],[ 'Stav', lostFoundStatusLabel(item.status)] ]} />
          {photos.length > 0 ? <div className="k-grid cards-3">{photos.map((photo) => <img key={photo.id} src={`/api/v1/lost-found/${item.id}/photos/${photo.id}/thumb`} alt={`Fotografie nálezu ${photo.id}`} className="k-photo-thumb" />)}</div> : null}
        </div>
      ) : <SkeletonPage />}
    </main>
  );
}

function IssuesList(): JSX.Element {
  const auth = useAuth();
  const isMaintenance = isIssueMaintenance(auth);
  const isAdmin = isIssueAdmin(auth);
  const canCreateIssue = isAdmin;
  const canMarkDone = isMaintenance || isAdmin;
  const [items, setItems] = React.useState<Issue[]>([]);
  const [statusFilter, setStatusFilter] = React.useState<'all' | IssueStatus>('all');
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    const params = new URLSearchParams();
    if (statusFilter !== 'all') params.set('status', statusFilter);
    const query = params.toString();
    fetchJson<Issue[]>(query ? `/api/v1/issues?${query}` : '/api/v1/issues')
      .then((response) => { setItems(response); setError(null); })
      .catch(() => setError('Nepodařilo se načíst seznam závad.'));
  }, [statusFilter]);

  const markDone = async (issueId: number): Promise<void> => {
    try {
      const updated = await fetchJson<Issue>(`/api/v1/issues/${issueId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: 'resolved' }),
      });
      setItems((prev) => prev.map((item) => (item.id === issueId ? updated : item)));
      setError(null);
    } catch {
      setError('Označení závady jako hotové selhalo.');
    }
  };

  return (
    <main className="k-page" data-testid="issues-list-page">
      
      <h1>Závady</h1>
      
      {error ? <StateView title="Chyba" description={error} stateKey="error" action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>} /> : items.length === 0 ? <StateView title="Prázdný stav" description="Žádná evidovaná závada." stateKey="empty" /> : (
        <>
          <div className="k-toolbar">
            <select className="k-select" aria-label="Filtr stavu" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as 'all' | IssueStatus)}>
              <option value="all">Všechny stavy</option>
              <option value="new">Otevřené</option>
              <option value="resolved">Odstraněné</option>
            </select>
          </div>
          <DataTable headers={['Stav', 'Pokoj', 'Popis', 'Vznik', 'Otevřeno', 'Akce']} rows={items.map((item) => [issueStatusLabel(item.status), item.room_number ?? '-', item.description ?? item.title, formatShortDateTime(item.created_at), hoursOpenSince(item.created_at), <Link className="k-nav-link" key={item.id} to={`/zavady/${item.id}`}>Detail</Link>])} />
        </>
      )}
    </main>
  );
}

function IssuesForm({ mode }: { mode: 'create' | 'edit' }): JSX.Element {
  const auth = useAuth();
  const canManage = isIssueAdmin(auth);
  const { id } = useParams();
  const navigate = useNavigate();
  const [payload, setPayload] = React.useState<IssuePayload>({
    title: '', description: '', location: '', room_number: '', priority: 'medium', status: 'new', assignee: '',
  });
  const [error, setError] = React.useState<string | null>(null);
  const [photos, setPhotos] = React.useState<File[]>([]);

  React.useEffect(() => {
    if (mode !== 'edit' || !id) return;
    fetchJson<Issue>(`/api/v1/issues/${id}`).then((item) => setPayload({
      title: item.title, description: item.description ?? '', location: item.location, room_number: item.room_number ?? '', priority: item.priority, status: item.status, assignee: item.assignee ?? '',
    })).catch(() => setError('Závadu se nepodařilo načíst.'));
  }, [id, mode]);

  const save = async (): Promise<void> => {
    try {
      const saved = await fetchJson<Issue>(mode === 'create' ? '/api/v1/issues' : `/api/v1/issues/${id}`, {
        method: mode === 'create' ? 'POST' : 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...payload, description: payload.description || null, room_number: payload.room_number || null, assignee: payload.assignee || null }),
      });
      if (photos.length > 0) {
        const formData = new FormData();
        photos.forEach((photo) => formData.append('photos', photo));
        await fetchJson<MediaPhoto[]>(`/api/v1/issues/${saved.id}/photos`, {
          method: 'POST',
          body: formData,
        });
      }
      navigate(`/zavady/${saved.id}`);
    } catch { setError('Závadu se nepodařilo uložit.'); }
  };

  return <main className="k-page" data-testid={mode === 'create' ? 'issues-create-page' : 'issues-edit-page'}><h1>{mode === 'create' ? 'Nová závada' : 'Upravit závadu'}</h1>{!canManage ? <StateView title="Přístup odepřen" description="Závadu může upravovat nebo znovu zakládat jen admin." stateKey="error" action={<Link className="k-button secondary" to="/zavady">Zpět na seznam</Link>} /> : error ? <StateView title="Chyba" description={error} stateKey="error" action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>} /> : <div className="k-card"><div className="k-toolbar"><Link className="k-nav-link" to="/zavady">Zpět na seznam</Link><button className="k-button" type="button" onClick={() => void save()}>Uložit</button></div><div className="k-form-grid">
<FormField id="issue_title" label="Název"><input id="issue_title" className="k-input" value={payload.title} onChange={(e) => setPayload((prev) => ({ ...prev, title: e.target.value }))} /></FormField>
<FormField id="issue_location" label="Lokalita"><input id="issue_location" className="k-input" value={payload.location} onChange={(e) => setPayload((prev) => ({ ...prev, location: e.target.value }))} /></FormField>
<FormField id="issue_room_number" label="Pokoj (volitelné)"><input id="issue_room_number" className="k-input" value={payload.room_number ?? ''} onChange={(e) => setPayload((prev) => ({ ...prev, room_number: e.target.value }))} /></FormField>
<FormField id="issue_priority" label="Priorita"><select id="issue_priority" className="k-select" value={payload.priority} onChange={(e) => setPayload((prev) => ({ ...prev, priority: e.target.value as IssuePriority }))}><option value="low">Nízká</option><option value="medium">Střední</option><option value="high">Vysoká</option><option value="critical">Kritická</option></select></FormField>
<FormField id="issue_status" label="Stav"><select id="issue_status" className="k-select" value={payload.status} onChange={(e) => setPayload((prev) => ({ ...prev, status: e.target.value as IssueStatus }))}><option value="new">Nová</option><option value="in_progress">V řešení</option><option value="resolved">Vyřešena</option><option value="closed">Uzavřena</option></select></FormField>
<FormField id="issue_assignee" label="Přiřazeno (volitelné)"><input id="issue_assignee" className="k-input" value={payload.assignee ?? ''} onChange={(e) => setPayload((prev) => ({ ...prev, assignee: e.target.value }))} /></FormField>
<FormField id="issue_description" label="Popis"><textarea id="issue_description" className="k-textarea" rows={3} value={payload.description ?? ''} onChange={(e) => setPayload((prev) => ({ ...prev, description: e.target.value }))} /></FormField>
<FormField id="issue_photos" label="Fotodokumentace (volitelné)"><input id="issue_photos" type="file" className="k-input" multiple accept="image/*" onChange={(e) => { const files = Array.from(e.target.files ?? []); setPhotos(files.slice(0, 3)); }} /></FormField>
</div></div>}</main>;
}

function IssuesDetail(): JSX.Element {
  const { id } = useParams();
  const [item, setItem] = React.useState<Issue | null>(null);
  const [photos, setPhotos] = React.useState<MediaPhoto[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const auth = useAuth();
  const canDelete = isIssueAdmin(auth);
  const canEdit = isIssueAdmin(auth);
  const canReopen = isIssueAdmin(auth);
  const canMarkDone = isIssueAdmin(auth) || isIssueMaintenance(auth);

  React.useEffect(() => {
    if (!id) return;
    fetchJson<Issue>(`/api/v1/issues/${id}`)
      .then((response) => {
        setItem(response);
        setError(null);
        return fetchJson<MediaPhoto[]>(`/api/v1/issues/${id}/photos`);
      })
      .then((media) => setPhotos(media ?? []))
      .catch(() => setError('Závada nebyla nalezena.'));
  }, [id]);

  const updateStatusLegacy = async (status: IssueStatus): Promise<void> => {
    if (!id) return;
    try {
      const updated = await fetchJson<Issue>(`/api/v1/issues/${id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status }),
      });
      setItem(updated);
    } catch {
      setError('Změna stavu závady selhala.');
    }
  };

  const deleteIssue = async (): Promise<void> => {
    if (!id) return;
    const confirmed = window.confirm('Opravdu chcete smazat tuto závadu? Záznam a připojené informace se odstraní a operaci nelze vrátit.');
    if (!confirmed) return;
    try {
      await fetchJson(`/api/v1/issues/${id}`, { method: 'DELETE' });
      window.location.assign('/admin/zavady');
    } catch {
      setError('Smazání závady selhalo.');
    }
  };

  const updateStatus = async (nextStatus: IssueStatus): Promise<void> => {
    if (!id) return;
    try {
      const updated = await fetchJson<Issue>(`/api/v1/issues/${id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: nextStatus }),
      });
      setItem(updated);
      setError(null);
    } catch {
      setError(nextStatus === 'new' ? 'Znovuotevření závady selhalo.' : 'Označení závady jako hotové selhalo.');
    }
  };

  return (
    <main className="k-page" data-testid="issues-detail-page">
      
      <h1>Detail závady</h1>
      {error ? <StateView title="404" description={error} stateKey="404" action={<Link className="k-button secondary" to="/zavady">Zpět na seznam</Link>} /> : item ? <div className="k-card"><div className="k-toolbar"><Link className="k-nav-link" to="/zavady">Zpět na seznam</Link>{item.status !== 'resolved' ? <button className="k-button" type="button" onClick={() => void updateStatus('resolved')}>Označit jako odstraněnou</button> : null}{item.status === 'resolved' ? <button className="k-button" type="button" onClick={() => void updateStatus('new')}>Znovu otevřít</button> : null}<button className="k-button secondary danger" type="button" onClick={() => void deleteIssue()}>Smazat</button></div><DataTable headers={['Položka', 'Hodnota']} rows={[[ 'Pokoj', item.room_number ?? '-'],[ 'Místo', item.location],[ 'Popis', item.description ?? item.title],[ 'Stav', issueStatusLabel(item.status)],[ 'Vznik', formatDateTime(item.created_at)],[ 'Otevřeno', hoursOpenSince(item.created_at)] ]} />{photos.length > 0 ? <div className="k-grid cards-3">{photos.map((photo) => <img key={photo.id} src={`/api/v1/issues/${item.id}/photos/${photo.id}/thumb`} alt={`Fotografie závady ${photo.id}`} className="k-photo-thumb" />)}</div> : null}</div> : <SkeletonPage />}
    </main>
  );
}

function InventoryList(): JSX.Element {
  const auth = useAuth();
  const actorRole = auth?.activeRole ?? auth?.role ?? null;
  const isAdmin = actorRole === 'admin';
  const [items, setItems] = React.useState<InventoryItem[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const [movementItemId, setMovementItemId] = React.useState<string>('');
  const [movementType, setMovementType] = React.useState<InventoryMovementType>('out');
  const [movementQuantity, setMovementQuantity] = React.useState<number>(1);
  const [movementDate, setMovementDate] = React.useState<string>(currentDateForTimeZone());
  const [movementReference, setMovementReference] = React.useState<string>('');
  const [movementNote, setMovementNote] = React.useState<string>('');
  const [movementInfo, setMovementInfo] = React.useState<string | null>(null);
  const [savingMovement, setSavingMovement] = React.useState(false);

  const loadItems = React.useCallback(() => {
    fetchJson<InventoryItem[]>('/api/v1/inventory')
      .then((response) => {
        setItems(response);
        setError(null);
      })
      .catch(() => setError('Položky skladu se nepodařilo načíst.'));
  }, []);

  React.useEffect(() => {
    loadItems();
  }, [loadItems]);

  React.useEffect(() => {
    if (!movementItemId && items.length > 0) {
      setMovementItemId(String(items[0].id));
    }
  }, [items, movementItemId]);

  const downloadStocktakePdf = (): void => {
    window.open('/api/v1/inventory/stocktake/pdf', '_blank', 'noopener');
  };

  const submitMovement = async (): Promise<void> => {
    const selectedItem = items.find((item) => String(item.id) === movementItemId);
    setMovementInfo(null);
    if (!selectedItem) {
      setError('Vyberte položku skladu.');
      return;
    }
    if (!Number.isInteger(movementQuantity) || movementQuantity <= 0) {
      setError('Množství musí být celé číslo větší než nula.');
      return;
    }
    if (!movementDate) {
      setError('Vyplňte datum dokladu.');
      return;
    }
    if (movementType === 'in' && movementReference.trim().length === 0) {
      setError('U příjmu vyplňte číslo dokladu.');
      return;
    }
    if ((movementType === 'out' || movementType === 'adjust') && movementQuantity > selectedItem.current_stock) {
      setError('Množství nelze vydat ani odepsat, protože je vyšší než aktuální skladový stav.');
      return;
    }
    setSavingMovement(true);
    try {
      const response = await fetchJson<InventoryDetail>(`/api/v1/inventory/${movementItemId}/movements`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          movement_type: movementType,
          quantity: movementQuantity,
          document_date: movementDate,
          document_reference: movementReference.trim() || null,
          note: movementNote.trim() || null,
        }),
      });
      const latestMovement = [...response.movements].sort((left, right) => right.id - left.id)[0];
      setItems((prev) => prev.map((item) => (item.id === response.id ? { ...item, current_stock: response.current_stock } : item)));
      setMovementInfo(latestMovement?.document_number
        ? `Pohyb uložen. Interní číslo ${latestMovement.document_number}.`
        : 'Pohyb uložen.');
      setMovementQuantity(1);
      setMovementReference('');
      setMovementNote('');
      loadItems();
      setError(null);
    } catch (err) {
      if (err instanceof HttpError) {
        setError(err.status === 422 ? 'Zadaná data skladového pohybu nejsou platná.' : err.message || 'Pohyb skladu se nepodařilo uložit.');
      } else {
        setError('Pohyb skladu se nepodařilo uložit.');
      }
    } finally {
      setSavingMovement(false);
    }
  };

  const movementCard = items.length > 0 ? (
    <div className="k-card">
      <h2>Nový pohyb skladu</h2>
      <div className="k-form-grid">
        <FormField id="inventory_movement_type" label="Druh pohybu *">
          <select id="inventory_movement_type" className="k-select" value={movementType} onChange={(event) => setMovementType(event.target.value as InventoryMovementType)}>
            <option value="in">Příjem</option>
            <option value="out">Výdej</option>
            <option value="adjust">Odpis</option>
          </select>
        </FormField>
        <FormField id="inventory_movement_item" label="Položka *">
          <select id="inventory_movement_item" className="k-select" value={movementItemId} onChange={(event) => setMovementItemId(event.target.value)}>
            {items.map((item) => (
              <option key={item.id} value={item.id}>{item.name}</option>
            ))}
          </select>
        </FormField>
        <FormField id="inventory_movement_quantity" label="Množství *">
          <input id="inventory_movement_quantity" type="number" min={1} step={1} className="k-input" value={movementQuantity} onChange={(event) => setMovementQuantity(Number(event.target.value))} />
        </FormField>
        <FormField id="inventory_movement_date" label="Datum dokladu *">
          <input id="inventory_movement_date" type="date" className="k-input" value={movementDate} onChange={(event) => setMovementDate(event.target.value)} />
        </FormField>
        <FormField id="inventory_movement_reference" label={movementType === 'in' ? 'Číslo dokladu *' : 'Číslo dokladu (volitelné)'}>
          <input id="inventory_movement_reference" className="k-input" value={movementReference} onChange={(event) => setMovementReference(event.target.value)} />
        </FormField>
        <FormField id="inventory_movement_note" label="Poznámka (volitelná)">
          <input id="inventory_movement_note" className="k-input" value={movementNote} onChange={(event) => setMovementNote(event.target.value)} />
        </FormField>
      </div>
      <div className="k-toolbar">
        <button className="k-button" type="button" onClick={() => void submitMovement()} disabled={savingMovement}>{savingMovement ? 'Ukládám pohyb…' : 'Potvrdit pohyb'}</button>
      </div>
      {movementInfo ? <p className="k-text-success" aria-live="polite">{movementInfo}</p> : null}
    </div>
  ) : null;

  return (
    <main className="k-page" data-testid="inventory-list-page">
      
      <h1>Skladové hospodářství</h1>
      
      {error ? (
        <StateView title="Chyba" description={error} stateKey="error" action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>} />
      ) : items.length === 0 ? (
        <StateView
          title="Prázdný stav"
          description="Ve skladu zatím nejsou položky."
          stateKey="empty"
          action={isAdmin ? <Link className="k-button" to="/sklad/nova">Nová položka</Link> : undefined}
        />
      ) : (
        <>
          <div className="k-toolbar">
            {isAdmin ? <button className="k-button secondary" type="button" onClick={downloadStocktakePdf}>Inventurní protokol (PDF)</button> : null}
            {isAdmin ? <Link className="k-button" to="/sklad/nova">Nová položka</Link> : null}
          </div>
          {movementCard}
          <DataTable
            headers={isAdmin ? ['Položka', 'Skladem', 'Minimum', 'Jednotka', 'Status', 'Akce'] : ['Položka', 'Jednotka', 'Akce']}
            rows={items.map((item) => {
              const itemLabel = (
                <div key={`inventory-cell-${item.id}`} className="k-inventory-item-cell">
                  <InventoryThumb item={item} />
                  <strong>{item.name}</strong>
                </div>
              );
              if (!isAdmin) {
                return [
                  itemLabel,
                  item.unit,
                  <span key={`inventory-action-${item.id}`} className="k-subtle">Pohyb vytvořte nahoře.</span>,
                ];
              }
              return [
                itemLabel,
                item.current_stock,
                item.min_stock,
                item.unit,
                item.current_stock <= item.min_stock
                  ? <Badge key={`low-${item.id}`} tone="danger">Pod minimem</Badge>
                  : <Badge key={`ok-${item.id}`} tone="success">OK</Badge>,
                <Link className="k-nav-link" key={item.id} to={`/sklad/${item.id}`}>Detail</Link>,
              ];
            })}
          />
        </>
      )}
    </main>
  );
}

function InventoryForm({ mode }: { mode: 'create' | 'edit' }): JSX.Element {
  const { id } = useParams();
  const navigate = useNavigate();
  const [payload, setPayload] = React.useState<InventoryItemPayload>({
    name: '',
    unit: 'ks',
    min_stock: 0,
    current_stock: 0,
    amount_per_piece_base: 1,
  });
  const [error, setError] = React.useState<string | null>(null);
  const [pictogramFile, setPictogramFile] = React.useState<File | null>(null);
  const [pictogramPreview, setPictogramPreview] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (mode !== 'edit' || !id) return;
    fetchJson<InventoryDetail>(`/api/v1/inventory/${id}`)
      .then((item) =>
        setPayload({
          name: item.name,
          unit: item.unit,
          min_stock: item.min_stock,
          current_stock: item.current_stock,
          amount_per_piece_base: item.amount_per_piece_base,
          pictogram_path: item.pictogram_path,
          pictogram_thumb_path: item.pictogram_thumb_path,
        })
      )
      .catch(() => setError('Položku se nepodařilo načíst.'));
  }, [id, mode]);

  React.useEffect(() => {
    if (!pictogramFile) {
      setPictogramPreview(null);
      return;
    }
    const nextPreview = URL.createObjectURL(pictogramFile);
    setPictogramPreview(nextPreview);
    return () => URL.revokeObjectURL(nextPreview);
  }, [pictogramFile]);

  const normalizedPayload: InventoryItemPayload = {
    ...payload,
    name: payload.name.trim(),
    unit: payload.unit.trim().toLowerCase(),
  };

  const validationError =
    normalizedPayload.name.length === 0
      ? 'Název položky je povinný.'
      : !Number.isInteger(normalizedPayload.amount_per_piece_base) || (normalizedPayload.amount_per_piece_base ?? 0) < 1
        ? 'Hodnota veličiny v 1 ks musí být alespoň 1.'
        : !Number.isInteger(normalizedPayload.min_stock) || normalizedPayload.min_stock < 0
          ? 'Minimální stav musí být nula nebo vyšší.'
          : !Number.isInteger(normalizedPayload.current_stock) || normalizedPayload.current_stock < 0
            ? 'Počáteční stav musí být nula nebo vyšší.'
            : null;

  const save = async (): Promise<void> => {
    if (validationError) {
      setError(validationError);
      return;
    }
    try {
      const saved = await fetchJson<InventoryItem>(mode === 'create' ? '/api/v1/inventory' : `/api/v1/inventory/${id}`, {
        method: mode === 'create' ? 'POST' : 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(normalizedPayload),
      });
      if (pictogramFile) {
        await uploadInventoryPictogram(saved.id, pictogramFile);
      }
      navigate(`/sklad/${saved.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Položku se nepodařilo uložit.');
    }
  };

  return (
    <main className="k-page" data-testid={mode === 'create' ? 'inventory-create-page' : 'inventory-edit-page'}>
      
      <h1>{mode === 'create' ? 'Nová skladová položka' : 'Upravit skladovou položku'}</h1>
      
      {error ? (
        <StateView title="Chyba" description={error} stateKey="error" action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>} />
      ) : (
        <div className="k-card">
          <div className="k-toolbar">
            <Link className="k-nav-link" to="/sklad">Zpět na seznam</Link>
            <button className="k-button" type="button" onClick={() => void save()}>Uložit</button>
          </div>
          <div className="k-inventory-form-media">
            {pictogramPreview ? (
              <img className="k-inventory-thumb-preview" src={pictogramPreview} alt={payload.name ? `Náhled položky ${payload.name}` : 'Náhled položky'} />
            ) : (
              <InventoryThumb item={{ id: Number(id ?? 0), name: payload.name || 'Položka', pictogram_thumb_path: payload.pictogram_thumb_path }} size="form" />
            )}
          </div>
          <div className="k-form-grid">
            <FormField id="inventory_name" label="Název">
              <input id="inventory_name" className="k-input" value={payload.name} onChange={(event) => setPayload((prev) => ({ ...prev, name: event.target.value }))} />
            </FormField>
            <FormField id="inventory_unit" label="Veličina v 1 ks">
              <select id="inventory_unit" className="k-select" value={payload.unit} onChange={(event) => setPayload((prev) => ({ ...prev, unit: event.target.value }))}>
                <option value="g">g</option>
                <option value="l">l</option>
                <option value="ks">ks</option>
              </select>
            </FormField>
            <FormField id="inventory_amount_per_piece_base" label="Hodnota veličiny v 1 ks">
              <input id="inventory_amount_per_piece_base" type="number" min={1} step={1} className="k-input" value={payload.amount_per_piece_base ?? 1} onChange={(event) => setPayload((prev) => ({ ...prev, amount_per_piece_base: Number(event.target.value) }))} />
            </FormField>
            <FormField id="inventory_min_stock" label="Minimální stav">
              <input id="inventory_min_stock" type="number" min={0} step={1} className="k-input" value={payload.min_stock} onChange={(event) => setPayload((prev) => ({ ...prev, min_stock: Number(event.target.value) }))} />
            </FormField>
            <FormField id="inventory_pictogram" label="Miniatura položky">
              <input id="inventory_pictogram" type="file" className="k-input" accept="image/*" onChange={(event) => setPictogramFile(event.target.files?.[0] ?? null)} />
            </FormField>
          </div>
        </div>
      )}
    </main>
  );
}

function InventoryDetail(): JSX.Element {
  const { id } = useParams();
  const [item, setItem] = React.useState<InventoryDetail | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  const loadDetail = React.useCallback(() => {
    if (!id) return;
    fetchJson<InventoryDetail>(`/api/v1/inventory/${id}`)
      .then((response) => {
        setItem(response);
        setError(null);
      })
      .catch((err) => {
        if (err instanceof HttpError) {
          if (err.status === 404) {
            setError('Skladová položka nebyla nalezena. Zkontrolujte seznam skladu nebo se vraťte zpět.');
          } else if (err.status === 403) {
            setError('Nemáte oprávnění zobrazit detail skladové položky.');
          } else if (err.status === 422) {
            setError('Neplatný identifikátor skladové položky.');
          } else {
            setError('Detail skladové položky se nepodařilo načíst. Technická chyba byla zalogována.');
          }
        } else {
          setError('Detail skladové položky se nepodařilo načíst. Technická chyba byla zalogována.');
        }
      });
  }, [id]);

  React.useEffect(() => {
    loadDetail();
  }, [loadDetail]);

  const deleteMovement = async (movementId: number): Promise<void> => {
    if (!id) return;
    const confirmed = window.confirm('Opravdu chcete smazat tento skladový pohyb? Množství položky se přepočítá opačným pohybem a operaci nelze vrátit bez nového zápisu.');
    if (!confirmed) return;
    const csrf = readCsrfToken();
    try {
      await fetchJson<void>(`/api/v1/inventory/${id}/movements/${movementId}`, {
        method: 'DELETE',
        headers: csrf ? { 'x-csrf-token': csrf } : undefined,
      });
      loadDetail();
    } catch {
      setError('Pohyb se nepodařilo smazat.');
    }
  };

  const normalizedError = error?.toLowerCase() ?? '';
  const isAccessDenied = normalizedError.includes('missing role') || normalizedError.includes('missing actor type') || normalizedError.includes('not authenticated');
  const isNotFound = normalizedError.includes('not found') || normalizedError.includes('nenalez');

  return (
    <main className="k-page" data-testid="inventory-detail-page">
      
      <h1>{item ? `Detail skladové položky: ${item.name}` : 'Detail skladové položky'}</h1>
      
      {error ? (
        <StateView
          title={isAccessDenied ? 'Přístup odepřen' : isNotFound ? '404' : 'Chyba'}
          description={error}
          stateKey={isNotFound ? '404' : 'error'}
          action={<Link className="k-button secondary" to="/sklad">Zpět na seznam</Link>}
        />
      ) : item ? (
        <>
          <div className="k-card">
            <div className="k-toolbar">
              <Link className="k-nav-link" to="/sklad">Zpět na seznam</Link>
              <Link className="k-button" to={`/sklad/${item.id}/edit`}>Upravit</Link>
            </div>
            <div className="k-inventory-detail-hero">
              <InventoryThumb item={item} size="detail" />
              <div>
                <h2>{item.name}</h2>
                <p className="k-subtle">Aktuální množství a historie pohybů zůstávají dostupné jen adminovi.</p>
              </div>
            </div>
            <DataTable
              headers={['Položka', 'Skladem', 'Minimum', 'Veličina v 1 ks', 'Hodnota veličiny v 1 ks']}
              rows={[[item.name, item.current_stock, item.min_stock, item.unit, item.amount_per_piece_base ?? 0]]}
            />
          </div>
          <div className="k-card">
            <h2>Pohyby</h2>
            <DataTable
              headers={['Interní číslo', 'Datum', 'Druh', 'Množství', 'Číslo dokladu', 'Poznámka', 'Akce']}
              rows={item.movements.map((movement) => [
                movement.document_number ?? '-',
                formatDateTime(movement.document_date ?? movement.created_at),
                inventoryMovementLabel(movement.movement_type),
                movement.quantity,
                movement.document_reference ?? '-',
                movement.note ?? '-',
                <button className="k-button secondary danger" type="button" key={`delete-movement-${movement.id}`} onClick={() => void deleteMovement(movement.id)}>Smazat</button>,
              ])}
            />
          </div>
        </>
      ) : (
        <SkeletonPage />
      )}
    </main>
  );
}

function InventoryWorkbench(): JSX.Element {
  const [items, setItems] = React.useState<InventoryItem[]>([]);
  const [cards, setCards] = React.useState<InventoryCardReadModel[]>([]);
  const [movements, setMovements] = React.useState<InventoryMovement[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const [cardInfo, setCardInfo] = React.useState<string | null>(null);
  const [cardPayload, setCardPayload] = React.useState<InventoryCardPayload>({
    card_type: 'in',
    card_date: new Date().toISOString().slice(0, 10),
    supplier: '',
    reference: '',
    note: '',
    items: [{ ingredient_id: 0, quantity_base: 0, quantity_pieces: 0, note: '' }],
  });

  const loadItems = React.useCallback(() => {
    fetchJson<InventoryItem[]>('/api/v1/inventory')
      .then((response) => {
        setItems(response);
        setError(null);
      })
      .catch(() => setError('Položky skladu se nepodařilo načíst.'));
  }, []);

  const loadCards = React.useCallback(() => {
    fetchJson<InventoryCardReadModel[]>('/api/v1/inventory/cards')
      .then((response) => setCards(response))
      .catch(() => setError('Skladové karty se nepodařilo načíst.'));
  }, []);

  const loadMovements = React.useCallback(() => {
    fetchJson<InventoryMovement[]>('/api/v1/inventory/movements')
      .then((response) => setMovements(response))
      .catch(() => setError('Pohyby skladu se nepodařilo načíst.'));
  }, []);

  React.useEffect(() => {
    loadItems();
    loadCards();
    loadMovements();
  }, [loadCards, loadItems, loadMovements]);

  React.useEffect(() => {
    if (items.length === 0) {
      return;
    }
    setCardPayload((prev) => ({
      ...prev,
      items: prev.items.map((item, index) => (
        item.ingredient_id > 0
          ? item
          : { ...item, ingredient_id: items[Math.min(index, items.length - 1)]?.id ?? items[0].id }
      )),
    }));
  }, [items]);

  const reloadAll = React.useCallback(() => {
    loadItems();
    loadCards();
    loadMovements();
  }, [loadCards, loadItems, loadMovements]);

  const saveCard = async (): Promise<void> => {
    setCardInfo(null);
    try {
      await fetchJson<InventoryCardDetail>('/api/v1/inventory/cards', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...cardPayload,
          supplier: cardPayload.supplier || null,
          reference: cardPayload.reference || null,
          note: cardPayload.note || null,
          items: cardPayload.items.map((item) => ({
            ingredient_id: item.ingredient_id,
            quantity_base: item.quantity_base,
            quantity_pieces: item.quantity_pieces,
            note: item.note || null,
          })),
        }),
      });
      setCardInfo('Skladová karta byla uložena.');
      setCardPayload({
        card_type: 'in',
        card_date: new Date().toISOString().slice(0, 10),
        supplier: '',
        reference: '',
        note: '',
        items: [{ ingredient_id: items[0]?.id ?? 0, quantity_base: 0, quantity_pieces: 0, note: '' }],
      });
      reloadAll();
    } catch {
      setCardInfo('Skladovou kartu se nepodařilo uložit.');
    }
  };

  const updateCardLine = (index: number, patch: Partial<InventoryCardLinePayload>): void => {
    setCardPayload((prev) => ({
      ...prev,
      items: prev.items.map((item, itemIndex) => (itemIndex === index ? { ...item, ...patch } : item)),
    }));
  };

  const addCardLine = (): void => {
    setCardPayload((prev) => ({
      ...prev,
      items: [
        ...prev.items,
        { ingredient_id: items[0]?.id ?? 0, quantity_base: 0, quantity_pieces: 0, note: '' },
      ],
    }));
  };

  const removeCardLine = (index: number): void => {
    setCardPayload((prev) => ({
      ...prev,
      items: prev.items.length === 1 ? prev.items : prev.items.filter((_, itemIndex) => itemIndex !== index),
    }));
  };

  const downloadStocktakePdf = (): void => {
    window.open('/api/v1/inventory/stocktake/pdf', '_blank', 'noopener');
  };

  return (
    <main className="k-page" data-testid="inventory-list-page">
      
      <h1>Skladové hospodářství</h1>
      
      {error ? (
        <StateView
          title="Chyba"
          description={error}
          stateKey="error"
          action={<button className="k-button" type="button" onClick={() => window.location.reload()}>Obnovit</button>}
        />
      ) : items.length === 0 ? (
        <>
          <div className="k-toolbar">
            <button className="k-button secondary" type="button" onClick={downloadStocktakePdf}>
              Inventurní protokol (PDF)
            </button>
            <Link className="k-button" to="/sklad/nova">Nová položka</Link>
          </div>
          <StateView
            title="Prázdný stav"
            description="Ve skladu zatím nejsou položky."
            stateKey="empty"
            action={<Link className="k-button" to="/sklad/nova">Nová položka</Link>}
          />
        </>
      ) : (
        <>
          <div className="k-toolbar">
            <button className="k-button secondary" type="button" onClick={downloadStocktakePdf}>
              Inventurní protokol (PDF)
            </button>
            <Link className="k-button" to="/sklad/nova">Nová položka</Link>
          </div>
          <div className="k-card">
            <h2>Ingredience</h2>
            <DataTable
              headers={['Ikona', 'Položka', 'Skladem', 'Minimum', 'Jednotka', 'Dodavatel', 'Status', 'Akce']}
              rows={items.map((item) => [
                item.pictogram_thumb_path ? (
                  <img
                    key={`pic-${item.id}`}
                    src={`/api/v1/inventory/${item.id}/pictogram/thumb`}
                    alt={`Piktogram ${item.name}`}
                    className="k-pictogram-thumb k-pictogram-thumb-small"
                  />
                ) : (
                  '-'
                ),
                item.name,
                item.current_stock,
                item.min_stock,
                item.unit,
                '-',
                item.current_stock <= item.min_stock
                  ? <Badge key={`low-${item.id}`} tone="danger">Pod minimem</Badge>
                  : <Badge key={`ok-${item.id}`} tone="success">OK</Badge>,
                <Link className="k-nav-link" key={item.id} to={`/sklad/${item.id}`}>Detail</Link>,
              ])}
            />
          </div>
          <div className="k-card">
            <div className="k-toolbar">
              <h2>Nová skladová karta</h2>
              <button className="k-button" type="button" onClick={() => void saveCard()}>
                Uložit kartu
              </button>
            </div>
            <div className="k-form-grid">
              <FormField id="inventory_card_type" label="Typ dokladu">
                <select
                  id="inventory_card_type"
                  className="k-select"
                  value={cardPayload.card_type}
                  onChange={(event) => setCardPayload((prev) => ({ ...prev, card_type: event.target.value as InventoryCardType }))}
                >
                  <option value="in">Příjemka</option>
                  <option value="out">Výdejka</option>
                  <option value="adjust">Odpis</option>
                </select>
              </FormField>
              <FormField id="inventory_card_date" label="Datum dokladu">
                <input
                  id="inventory_card_date"
                  type="date"
                  className="k-input"
                  value={cardPayload.card_date}
                  onChange={(event) => setCardPayload((prev) => ({ ...prev, card_date: event.target.value }))}
                />
              </FormField>
              <FormField id="inventory_card_supplier" label="Dodavatel">
                <input
                  id="inventory_card_supplier"
                  className="k-input"
                  value={cardPayload.supplier ?? ''}
                  onChange={(event) => setCardPayload((prev) => ({ ...prev, supplier: event.target.value }))}
                />
              </FormField>
              <FormField id="inventory_card_reference" label="Reference">
                <input
                  id="inventory_card_reference"
                  className="k-input"
                  value={cardPayload.reference ?? ''}
                  onChange={(event) => setCardPayload((prev) => ({ ...prev, reference: event.target.value }))}
                />
              </FormField>
              <FormField id="inventory_card_note" label="Poznámka">
                <input
                  id="inventory_card_note"
                  className="k-input"
                  value={cardPayload.note ?? ''}
                  onChange={(event) => setCardPayload((prev) => ({ ...prev, note: event.target.value }))}
                />
              </FormField>
            </div>
            {cardPayload.items.map((line, index) => (
              <div className="k-form-grid" key={`card-line-${index}`}>
                <FormField id={`inventory_card_ingredient_${index}`} label={`Ingredience ${index + 1}`}>
                  <select
                    id={`inventory_card_ingredient_${index}`}
                    className="k-select"
                    value={line.ingredient_id}
                    onChange={(event) => updateCardLine(index, { ingredient_id: Number(event.target.value) })}
                  >
                    {items.map((item) => (
                      <option key={item.id} value={item.id}>{item.name}</option>
                    ))}
                  </select>
                </FormField>
                <FormField id={`inventory_card_quantity_base_${index}`} label="Množství ve skladové jednotce">
                  <input
                    id={`inventory_card_quantity_base_${index}`}
                    type="number"
                    className="k-input"
                    value={line.quantity_base}
                    onChange={(event) => updateCardLine(index, { quantity_base: Number(event.target.value) })}
                  />
                </FormField>
                <FormField id={`inventory_card_quantity_pieces_${index}`} label="Počet kusů">
                  <input
                    id={`inventory_card_quantity_pieces_${index}`}
                    type="number"
                    className="k-input"
                    value={line.quantity_pieces}
                    onChange={(event) => updateCardLine(index, { quantity_pieces: Number(event.target.value) })}
                  />
                </FormField>
                <FormField id={`inventory_card_note_${index}`} label="Poznámka řádku">
                  <input
                    id={`inventory_card_note_${index}`}
                    className="k-input"
                    value={line.note ?? ''}
                    onChange={(event) => updateCardLine(index, { note: event.target.value })}
                  />
                </FormField>
                <div className="k-align-end">
                  <button className="k-button secondary" type="button" onClick={() => removeCardLine(index)}>
                    Odebrat řádek
                  </button>
                </div>
              </div>
            ))}
            <div className="k-toolbar">
              <button className="k-button secondary" type="button" onClick={addCardLine}>
                Přidat řádek
              </button>
            </div>
            {cardInfo ? <p>{cardInfo}</p> : null}
          </div>
          <div className="k-card">
            <h2>Skladové karty</h2>
            <DataTable
              headers={['Doklad', 'Datum', 'Typ', 'Dodavatel', 'Reference', 'Poznámka']}
              rows={cards.map((card) => [
                card.number,
                formatDateTime(card.card_date),
                inventoryCardTypeLabel(card.card_type),
                card.supplier ?? '-',
                card.reference ?? '-',
                card.note ?? '-',
              ])}
            />
          </div>
          <div className="k-card">
            <h2>Pohyby</h2>
            <DataTable
              headers={['Doklad', 'Datum', 'Typ', 'Položka', 'Množství', 'Ks', 'Poznámka']}
              rows={movements.map((movement) => [
                movement.card_number ?? movement.document_number ?? '-',
                formatDateTime(movement.document_date ?? movement.created_at),
                inventoryMovementLabel(movement.movement_type),
                movement.item_name ?? '-',
                `${movement.quantity} ${movement.unit ?? ''}`.trim(),
                movement.quantity_pieces ?? 0,
                movement.note ?? '-',
              ])}
            />
          </div>
        </>
      )}
    </main>
  );
}

function SettingsAdmin(): JSX.Element {
  const [fromEmail, setFromEmail] = React.useState('');
  const [host, setHost] = React.useState('');
  const [port, setPort] = React.useState(587);
  const [username, setUsername] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [useTls, setUseTls] = React.useState(true);
  const [useSsl, setUseSsl] = React.useState(false);
  const [testRecipient, setTestRecipient] = React.useState('');
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [message, setMessage] = React.useState<string | null>(null);
  const [loadedConfig, setLoadedConfig] = React.useState<SmtpSettingsSnapshot | null>(null);
  const [status, setStatus] = React.useState<SmtpOperationalStatusReadModel | null>(null);
  const [mailDialog, setMailDialog] = React.useState<MailActionDialogState | null>(null);
  const [breakfastSync, setBreakfastSync] = React.useState<BreakfastSyncSettingsReadModel | null>(null);
  const [mailboxLogs, setMailboxLogs] = React.useState<BreakfastImportLogEntryReadModel[]>([]);

  const load = React.useCallback((options?: { preserveMessage?: boolean }) => {
    setLoading(true);
    setError(null);
    if (!options?.preserveMessage) {
      setMessage(null);
    }
    void Promise.allSettled([
      fetchJson<SmtpSettingsReadModel>('/api/v1/admin/settings/smtp'),
      fetchJson<SmtpOperationalStatusReadModel>('/api/v1/admin/settings/smtp/status'),
      fetchJson<BreakfastSyncSettingsReadModel>('/api/v1/admin/settings/breakfast-sync'),
      fetchJson<BreakfastImportLogEntryReadModel[]>('/api/v1/admin/settings/breakfast-import-logs?limit=100'),
    ])
      .then(([settingsResult, statusResult, breakfastSyncResult, logsResult]) => {
        const smtpStatus = statusResult.status === 'fulfilled' ? statusResult.value : null;
        if (statusResult.status === 'fulfilled') {
          setStatus(statusResult.value);
        } else {
          setStatus(null);
        }
        setBreakfastSync(breakfastSyncResult.status === 'fulfilled' ? breakfastSyncResult.value : null);
        if (logsResult.status === 'fulfilled') {
          setMailboxLogs(logsResult.value);
        } else {
          setMailboxLogs([]);
        }
        if (settingsResult.status === 'fulfilled') {
          const data = settingsResult.value;
          setFromEmail(data.from_email);
          setHost(data.host);
          setPort(data.port);
          setUsername(data.username);
          setUseTls(data.use_tls);
          setUseSsl(data.use_ssl);
          setTestRecipient(data.username);
          setLoadedConfig({
            fromEmail: data.from_email,
            host: data.host,
            port: data.port,
            username: data.username,
            useTls: data.use_tls,
            useSsl: data.use_ssl,
          });
          return;
        }
        const settingsError = settingsResult.reason;
        const settingsHttpStatus = settingsError instanceof HttpError ? settingsError.status : null;
        const settingsMessage = settingsError instanceof Error ? settingsError.message : '';
        if (settingsMessage.includes('SMTP settings not configured') || (settingsHttpStatus === 404 && smtpStatus?.configured === false)) {
          setFromEmail('');
          setHost('');
          setPort(587);
          setUsername('');
          setPassword('');
          setUseTls(true);
          setUseSsl(false);
          setTestRecipient('');
          setLoadedConfig(null);
          return;
        }
        setError('Nepodařilo se načíst SMTP nastavení.');
      })
      .finally(() => setLoading(false));
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  const hasUnsavedSmtpChanges = React.useMemo(() => {
    if (password.trim()) {
      return true;
    }
    if (!loadedConfig) {
      return Boolean(fromEmail.trim() || host.trim() || username.trim() || port || useTls || useSsl);
    }
    return (
      fromEmail.trim().toLowerCase() !== loadedConfig.fromEmail
      || 
      host.trim() !== loadedConfig.host
      || Number(port) !== loadedConfig.port
      || username.trim() !== loadedConfig.username
      || useTls !== loadedConfig.useTls
      || useSsl !== loadedConfig.useSsl
    );
  }, [fromEmail, host, loadedConfig, password, port, useSsl, useTls, username]);

  async function save(): Promise<void> {
    if (useTls && useSsl) {
      setError('TLS i SSL nelze pouzit soucasne. Zvolte pouze jeden rezim.');
      return;
    }
    if (!fromEmail.trim() || !host.trim() || !username.trim() || (!password.trim() && !status?.configured)) {
      setError('Odesílatel, host, uživatel a heslo jsou povinné.');
      return;
    }
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      await fetchJson<SmtpSettingsReadModel>('/api/v1/admin/settings/smtp', {
        method: 'PUT',
        body: JSON.stringify({
          from_email: fromEmail.trim().toLowerCase(),
          host: host.trim(),
          port: Number(port),
          username: username.trim(),
          password,
          use_tls: useTls,
          use_ssl: useSsl,
        }),
      });
      setLoadedConfig({
        fromEmail: fromEmail.trim().toLowerCase(),
        host: host.trim(),
        port: Number(port),
        username: username.trim(),
        useTls,
        useSsl,
      });
      setMessage('SMTP nastavení bylo uloženo.');
      setPassword('');
      load({ preserveMessage: true });
    } catch (err) {
      const description = err instanceof Error && err.message.trim()
        ? err.message.trim()
        : 'SMTP nastaveni se nepodarilo ulozit.';
      setError(description);
    } finally {
      setSaving(false);
    }
  }

  async function sendTestEmail(): Promise<void> {
    const recipient = testRecipient.trim();
    if (useTls && useSsl) {
      setError('TLS i SSL nelze pouzit soucasne. Zvolte pouze jeden rezim.');
      return;
    }
    if (!recipient) {
      setError('Vyplňte příjemce testovacího e-mailu.');
      return;
    }
    if (hasUnsavedSmtpChanges && (!fromEmail.trim() || !host.trim() || !username.trim() || (!password.trim() && !status?.configured))) {
      setError('Před testem doplňte odesílatele, host, uživatele a heslo, aby bylo možné uložit aktuální SMTP konfiguraci.');
      return;
    }
    setSaving(true);
    setError(null);
    setMessage(null);
    setMailDialog({
      phase: hasUnsavedSmtpChanges ? 'saving' : 'sending',
      title: hasUnsavedSmtpChanges ? 'Ukládám SMTP konfiguraci' : 'Odesílám testovací e-mail',
      description: hasUnsavedSmtpChanges
        ? 'Nejdřív uložíme aktuálně zadané SMTP údaje, aby test běžel nad správnou konfigurací.'
        : `Probíhá odeslání testovací zprávy na ${recipient}.`,
      progressLabel: hasUnsavedSmtpChanges ? 'Ukládám konfiguraci…' : 'Čekám na potvrzení odeslání e-mailu…',
    });
    try {
      if (hasUnsavedSmtpChanges) {
        await fetchJson<SmtpSettingsReadModel>('/api/v1/admin/settings/smtp', {
          method: 'PUT',
          body: JSON.stringify({
            from_email: fromEmail.trim().toLowerCase(),
            host: host.trim(),
            port: Number(port),
            username: username.trim(),
            password,
            use_tls: useTls,
            use_ssl: useSsl,
          }),
        });
        setLoadedConfig({
          fromEmail: fromEmail.trim().toLowerCase(),
          host: host.trim(),
          port: Number(port),
          username: username.trim(),
          useTls,
          useSsl,
        });
        setPassword('');
      }
      setMailDialog({
        phase: 'sending',
        title: 'Odesílám testovací e-mail',
        description: `Probíhá odeslání testovací zprávy na ${recipient}.`,
        progressLabel: 'Čekám na potvrzení odeslání e-mailu…',
      });
      const response = await fetchJson<{ ok: boolean; connected: boolean; send_attempted: boolean }>('/api/v1/admin/settings/smtp/test-email', {
        method: 'POST',
        body: JSON.stringify({ recipient }),
      });
      if (!response.connected || !response.send_attempted) {
        throw new Error('SMTP test nespustil reálné připojení a reálný pokus o odeslání.');
      }
      load({ preserveMessage: true });
      setMessage('Testovací e-mail byl odeslán.');
      setMailDialog({
        phase: 'success',
        title: 'Test SMTP proběhl úspěšně',
        description: `Testovací e-mail byl odeslán na ${recipient}.`,
      });
    } catch (err) {
      const description = err instanceof Error && err.message.trim()
        ? err.message.trim()
        : 'Testovací e-mail se nepodařilo odeslat.';
      setError(description);
      setMailDialog({
        phase: 'error',
        title: 'Test SMTP selhal',
        description,
      });
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="k-page" data-testid="settings-admin-page">
      <h1>{'Nastaven\u00ed SMTP'}</h1>
      {error ? <StateView title="Chyba" description={error} stateKey="error" action={<button className="k-button secondary" type="button" onClick={() => load()}>Zkusit znovu</button>} /> : null}
      {message ? <StateView title="Info" description={message} stateKey="info" /> : null}
      {loading ? <SkeletonPage /> : (
        <>
        <Card title={'Provozn\u00ed stav'}>
          <DataTable
            headers={['Polo\u017eka', 'Stav']}
            rows={[
              ['Konfigurace ulo\u017eena', status?.configured ? 'Ano' : 'Ne'],
              ['ENV odes\u00edl\u00e1n\u00ed povoleno', status?.smtp_enabled ? 'Ano' : 'Ne'],
              ['Re\u017eim doru\u010den\u00ed', status?.delivery_mode === 'smtp' ? 'Re\u00e1ln\u00e9 SMTP' : status?.delivery_mode === 'disabled' ? 'SMTP nen\u00ed aktivn\u00ed' : 'Nenakonfigurov\u00e1no'],
              ['Re\u00e1ln\u00e9 odesl\u00e1n\u00ed mo\u017en\u00e9', status?.can_send_real_email ? 'Ano' : 'Ne'],
              ['Posledn\u00ed test', status?.last_tested_at ? formatDateTime(status.last_tested_at) : 'Je\u0161t\u011b neb\u011bhl'],
              ['Poslední připojení', status?.last_test_connected == null ? 'Bez záznamu' : status.last_test_connected ? 'Ano' : 'Ne'],
              ['Poslední pokus o odeslání', status?.last_test_send_attempted == null ? 'Bez záznamu' : status.last_test_send_attempted ? 'Ano' : 'Ne'],
              ['Posledn\u00ed p\u0159\u00edjemce', status?.last_test_recipient ?? '-'],
              ['Posledn\u00ed v\u00fdsledek', describeSmtpLastResult(status)],
              ['Posledn\u00ed chyba', status?.last_test_error ?? '-'],
            ]}
          />
        </Card>
        <Card title={'E-mailov\u00e1 konfigurace'}>
          <div className="k-form-grid">
            <FormField id="smtp_from_email" label="SMTP odesílatel">
              <input id="smtp_from_email" className="k-input" type="email" value={fromEmail} onChange={(e) => setFromEmail(e.target.value)} />
            </FormField>
            <FormField id="smtp_host" label="SMTP host">
              <input id="smtp_host" className="k-input" value={host} onChange={(e) => setHost(e.target.value)} />
            </FormField>
            <FormField id="smtp_port" label="SMTP port">
              <input id="smtp_port" className="k-input" type="number" value={port} onChange={(e) => setPort(Number(e.target.value) || 0)} />
            </FormField>
            <FormField id="smtp_username" label={'SMTP u\u017eivatel'}>
              <input id="smtp_username" className="k-input" value={username} onChange={(e) => setUsername(e.target.value)} />
            </FormField>
            <FormField id="smtp_password" label="SMTP heslo">
              <input id="smtp_password" className="k-input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </FormField>
            <label className="k-role-label">
              <input
                type="checkbox"
                checked={useTls}
                onChange={(e) => {
                  const checked = e.target.checked;
                  setUseTls(checked);
                  if (checked) setUseSsl(false);
                }}
              /> {'Pou\u017e\u00edt TLS'}
            </label>
            <label className="k-role-label">
              <input
                type="checkbox"
                checked={useSsl}
                onChange={(e) => {
                  const checked = e.target.checked;
                  setUseSsl(checked);
                  if (checked) setUseTls(false);
                }}
              /> {'Pou\u017e\u00edt SSL'}
            </label>
            <p className="k-muted" role="note">{smtpSecurityHint(port, useTls, useSsl)}</p>
            <FormField id="smtp_test_recipient" label={'Testovac\u00ed p\u0159\u00edjemce'}>
              <input id="smtp_test_recipient" className="k-input" type="email" value={testRecipient} onChange={(e) => setTestRecipient(e.target.value)} />
            </FormField>
            <div className="k-toolbar">
              <button className="k-button" type="button" onClick={() => void save()} disabled={saving}>{'Ulo\u017eit SMTP'}</button>
              <button className="k-button secondary" type="button" onClick={() => void sendTestEmail()} disabled={saving}>{'Odeslat testovac\u00ed e-mail'}</button>
            </div>
          </div>
        </Card>
        <Card title="Synchronizace snídaní z Better Hotel API">
          <DataTable
            headers={['Položka', 'Stav']}
            rows={[
              ['Zdroj', breakfastSync?.provider === 'better_hotel_api' ? 'Better Hotel API' : 'Neznámý'],
              ['API URL', breakfastSync?.connector_base_url ?? '-'],
              ['Scheduler aktivní', breakfastSync?.scheduler_enabled ? 'Ano' : 'Ne'],
              ['Access token', breakfastSync?.access_token_configured ? 'Nastaven' : 'Chybí'],
              ['Client token', breakfastSync?.client_token_configured ? 'Nastaven' : 'Chybí'],
              ['Rozsah dopředu', breakfastSync ? `${breakfastSync.breakfast_window_days_forward} dnů` : '-'],
              ['Kódy snídaně', breakfastSync?.breakfast_food_codes?.length ? breakfastSync.breakfast_food_codes.join(', ') : '-'],
              ['Interval scheduleru', breakfastSync ? `${breakfastSync.scheduler_interval_seconds} s` : '-'],
              ['Retry interval', breakfastSync ? `${breakfastSync.scheduler_retry_seconds} s` : '-'],
              ['Max. retry', breakfastSync ? String(breakfastSync.scheduler_max_retries) : '-'],
              ['Poslední běh', breakfastSync?.runtime_status?.generated_at ? formatDateTime(breakfastSync.runtime_status.generated_at) : 'Bez runtime artefaktu'],
              ['Poslední rozsah', breakfastSync?.runtime_status ? `${breakfastSync.runtime_status.range_start} až ${breakfastSync.runtime_status.range_end}` : '-'],
              ['Poslední výsledek', breakfastSync?.runtime_status ? (breakfastSync.runtime_status.ok ? 'OK' : 'Chyba') : 'Bez záznamu'],
              ['Poslední import', breakfastSync?.runtime_status ? `${breakfastSync.runtime_status.imported_rows} položek / ${breakfastSync.runtime_status.imported_days} dnů` : '-'],
              ['Poslední chyba', breakfastSync?.runtime_status?.error ?? '-'],
            ]}
          />
        </Card>
        <Card title="Forenzní log synchronizace snídaní">
          <DataTable
            headers={['Start', 'Konec', 'Stav', 'Spouštěč', 'Detaily']}
            rows={mailboxLogs.map((item) => ([
              formatDateTime(item.started_at),
              formatDateTime(item.finished_at),
              item.ok ? 'OK' : 'CHYBA',
              item.trigger,
              item.details_json,
            ]))}
          />
        </Card>
        </>
      )}
      <MailActionDialog dialog={mailDialog} onClose={() => setMailDialog(null)} idBase="smtp-mail-dialog" />
      {false ? (
        <div className="k-modal-backdrop" role="presentation">
          <div
            className="k-modal-card"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="smtp-test-dialog-title"
            aria-describedby="smtp-test-dialog-description"
          >
            <h2 id="smtp-test-dialog-title">{mailDialog?.title}</h2>
            <p id="smtp-test-dialog-description">{mailDialog?.description}</p>
            {mailDialog?.phase === 'saving' || mailDialog?.phase === 'sending' ? (
              <div className="k-modal-progress" aria-live="polite">
                <span className="k-modal-spinner" aria-hidden="true" />
                <span>Probíhá testování…</span>
              </div>
            ) : (
              <div className="k-toolbar">
                <button className="k-button" type="button" onClick={() => setMailDialog(null)}>{'Zav\u0159\u00edt'}</button>
              </div>
            )}
          </div>
        </div>
      ) : null}
    </main>
  );
}

function AuthSelfServiceProfilePage(): JSX.Element {
  const [profile, setProfile] = React.useState<AdminProfileReadModel | null>(null);
  const [displayName, setDisplayName] = React.useState('');
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [loggingOut, setLoggingOut] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [message, setMessage] = React.useState<string | null>(null);

  const load = React.useCallback(() => {
    setLoading(true);
    setError(null);
    setMessage(null);
    void fetchJson<AdminProfileReadModel>('/api/v1/admin/profile')
      .then((data) => {
        setProfile(data);
        setDisplayName(data.display_name);
      })
      .catch(() => setError('Profil administrátora se nepodařilo načíst.'))
      .finally(() => setLoading(false));
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  async function saveProfile(): Promise<void> {
    if (!displayName.trim()) {
      setError('Jméno profilu je povinné.');
      return;
    }
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await fetchJson<AdminProfileReadModel>('/api/v1/admin/profile', {
        method: 'PUT',
        body: JSON.stringify({ display_name: displayName.trim() }),
      });
      setProfile(updated);
      setMessage('Profil byl uložen.');
    } catch {
      setError('Profil se nepodařilo uložit.');
    } finally {
      setSaving(false);
    }
  }

  async function logout(): Promise<void> {
    setLoggingOut(true);
    setError(null);
    setMessage(null);
    try {
      await fetch('/api/auth/admin/logout', {
        method: 'POST',
        credentials: 'include',
        headers: {
          'X-CSRF-Token': readCsrfToken(),
        },
      });
      window.location.assign('/admin/login');
      return;
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Odhlášení se nepodařilo dokončit.');
    } finally {
      setLoggingOut(false);
    }
  }

  return (
    <main className="k-page" data-testid="admin-profile-page">
      <h1>Profil administrátora</h1>
      {error ? (
        <StateView
          title="Chyba"
          description={error}
          stateKey="error"
          action={<button className="k-button secondary" type="button" onClick={load}>Zkusit znovu</button>}
        />
      ) : null}
      {message ? <StateView title="Info" description={message} stateKey="info" /> : null}
      {loading || !profile ? (
        <SkeletonPage />
      ) : (
        <div className="k-grid cards-1">
          <Card title="Identita">
            <div className="k-form-grid">
              <FormField id="admin_profile_email" label="E-mail administrátora">
                <input id="admin_profile_email" className="k-input" value={profile.email} disabled />
              </FormField>
              <FormField id="admin_profile_display_name" label="Jméno profilu">
                <input
                  id="admin_profile_display_name"
                  className="k-input"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                />
              </FormField>
              <div className="k-toolbar">
                <button className="k-button" type="button" onClick={() => void saveProfile()} disabled={saving}>
                  Uložit profil
                </button>
                <button className="k-button secondary" type="button" onClick={() => void logout()} disabled={loggingOut}>
                  Odhlásit
                </button>
              </div>
            </div>
          </Card>
        </div>
      )}
    </main>
  );
}

type AccessDeniedProps = {
  moduleLabel: string;
  role: string;
  userId: string;
};

type AuthLoadState = { status: 'loading' } | ResolvedAuthState;

function AccessDeniedPage({ moduleLabel, role, userId }: AccessDeniedProps): JSX.Element {
  return (
    <main className="k-page" data-testid="access-denied-page">
      <StateView
        title="Přístup odepřen"
        description={`Role ${role} (uživatel ${userId}) nemá oprávnění pro modul ${moduleLabel}.`}
        stateKey="error"
        action={<Link className="k-button secondary" to="/">Zpět na přehled</Link>}
      />
    </main>
  );
}

function AuthStatusPage({
  description,
  loginPath,
  onRetry,
}: {
  description: string;
  loginPath: string;
  onRetry: () => void;
}): JSX.Element {
  return (
    <main className="k-page" data-testid="auth-status-page">
      <StateView
        title="Ověření přihlášení selhalo"
        description={description}
        stateKey="error"
        action={(
          <div className="k-toolbar">
            <button className="k-button" type="button" onClick={onRetry}>Zkusit znovu</button>
            <Link className="k-button secondary" to={loginPath}>Přejít na přihlášení</Link>
          </div>
        )}
      />
    </main>
  );
}

function AdminProfilePage(): JSX.Element {
  return <AuthSelfServiceProfilePage />;
}

type LoginErrorState = {
  title: string;
  description: string;
};

function AdminLoginPage({ authError = null }: { authError?: string | null }): JSX.Element {
  const bundle = React.useMemo(() => {
    const lang = typeof document !== 'undefined' ? document.documentElement.lang : undefined;
    return getAuthBundle('admin', lang);
  }, []);
  const { copy } = bundle;
  const [email, setEmail] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [loginError, setLoginError] = React.useState<LoginErrorState | null>(null);
  const [hintStatus, setHintStatus] = React.useState<string | null>(null);
  const [mailDialog, setMailDialog] = React.useState<MailActionDialogState | null>(null);

  async function submit(event: React.FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setLoginError(null);
    setHintStatus(null);
    const principal = email.trim();
    if (!principal || !password.trim()) {
      setLoginError({
        title: copy.loginErrorTitle ?? 'Přihlášení se nezdařilo',
        description: copy.credentialsRequired ?? 'Vyplňte email i heslo.',
      });
      return;
    }
    try {
      await fetchJson('/api/auth/admin/login', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ email: principal, password, web_activity_session: true }),
      });
      window.location.assign('/admin/');
    } catch (error) {
      if (error instanceof HttpError && error.status === 423) {
        setLoginError({
          title: copy.loginErrorTitle ?? 'Přihlášení se nezdařilo',
          description: copy.accountLockedError ?? 'Účet je dočasně uzamčen. Použijte odkaz pro odblokování účtu.',
        });
        return;
      }
      setLoginError({
        title: copy.loginErrorTitle ?? 'Přihlášení se nezdařilo',
        description: copy.loginErrorHelp ?? copy.loginError ?? 'Zkontrolujte email a heslo, případně použijte odblokování účtu.',
      });
    }
  }

  async function sendPasswordHint(): Promise<void> {
    setHintStatus(null);
    if (!email.trim()) {
      setMailDialog({
        phase: 'error',
        title: 'Chybí e-mail',
        description: 'Vyplňte admin e-mail, na který se má odeslat připomenutí.',
      });
      return;
    }
    setMailDialog({
      phase: 'sending',
      title: 'Odesílám připomenutí hesla',
      description: `Probíhá odeslání připomenutí na ${email.trim()}.`,
      progressLabel: 'Čekám na potvrzení odeslání e-mailu…',
    });
    try {
      const response = await fetchJson<{ ok: boolean; connected: boolean; send_attempted: boolean; message: string }>('/api/auth/admin/hint', {
        method: 'POST',
        body: JSON.stringify({ email }),
      });
      if (!response.connected || !response.send_attempted) {
        throw new Error(response.message || 'Připomenutí nebylo potvrzeně odesláno.');
      }
      const nextStatus = response.message || copy.hintInfo || 'Pokyn byl zpracován.';
      setHintStatus(nextStatus);
      setMailDialog({
        phase: 'success',
        title: 'Připomenutí bylo odesláno',
        description: nextStatus,
      });
    } catch (error) {
      const description = error instanceof Error && error.message.trim()
        ? error.message.trim()
        : 'Připomenutí hesla se nepodařilo odeslat.';
      setMailDialog({
        phase: 'error',
        title: 'Odeslání připomenutí selhalo',
        description,
      });
    }
  }

  return (
    <main className="k-page k-admin-login-page" data-testid="admin-login-page">
      <section className="k-admin-login-layout">
        <Card title="Přihlášení do administrace Kájovo Hotel">
          <img className="k-admin-login-logo" src={brandWordmark} alt="Kájovo Hotel" data-brand-element="true" />
          <form className="k-form-grid" onSubmit={(event) => void submit(event)}>
            <FormField id="admin_login_email" label="E-mail administrátora">
              <input id="admin_login_email" className="k-input" value={email} onChange={(event) => setEmail(event.target.value)} />
            </FormField>
            <FormField id="admin_login_password" label="Heslo administrátora">
              <input id="admin_login_password" className="k-input" type="password" value={password} onChange={(event) => setPassword(event.target.value)} />
            </FormField>
            {loginError ? (
              <section
                className="k-admin-login-feedback"
                role="alertdialog"
                aria-live="assertive"
                aria-labelledby="admin-login-error-title"
                aria-describedby="admin-login-error-description"
              >
                <h2 id="admin-login-error-title" className="k-admin-login-feedback-title">{loginError.title}</h2>
                <p id="admin-login-error-description" className="k-admin-login-feedback-description">{loginError.description}</p>
              </section>
            ) : null}
            {hintStatus ? <p className="k-admin-login-hint" role="status">{hintStatus}</p> : null}
            <div className="k-toolbar">
              <button className="k-button" type="submit">Přihlásit</button>
              <button
                className="k-button secondary"
                type="button"
                onClick={() => void sendPasswordHint()}
                disabled={!email.trim()}
              >
                Zapomenuté heslo
              </button>
            </div>
          </form>
          </Card>
          <Card title="Správa hotelu v jednom vstupu" icon="layout-dashboard" eyebrow="Dnešní provoz">
            <div className="k-grid">
              <div className="k-nav-link"><span>Uživatelé a role</span></div>
              <div className="k-nav-link"><span>Snídaně, závady a sklad</span></div>
              <div className="k-nav-link"><span>SMTP a systémové nastavení</span></div>
              <p className="k-subtle">Po přihlášení navážete na dashboard, operační moduly i správu přístupů bez přepínání mezi aplikacemi.</p>
            </div>
          </Card>
        </section>
      <MailActionDialog dialog={mailDialog} onClose={() => setMailDialog(null)} idBase="admin-hint-dialog" />
    </main>
  );
}

function AppRoutes(): JSX.Element {
  const location = useLocation();
  const [authState, setAuthState] = React.useState<AuthLoadState>(() => (
    hasAuthCookieHint() ? { status: 'loading' } : { status: 'unauthenticated' }
  ));
  const adminLocale = typeof document !== 'undefined' ? document.documentElement.lang : 'cs';
  const roleSwitcherLabels = React.useMemo(() => {
    const bundle = getAuthBundle('admin', adminLocale);
    const base = {} as Record<Role, string>;
    for (const role of ['admin', ...ADMIN_SWITCHABLE_ROLES] as Role[]) {
      base[role] = bundle.roleLabels[role] ?? role;
    }
    base.admin = bundle.roleLabels.admin ?? (adminLocale.startsWith('en') ? 'Administrator' : 'Administrátor');
    return base;
  }, [adminLocale]);

  const refreshAuth = React.useCallback(() => {
    void resolveAuthProfile().then(setAuthState);
  }, []);

  React.useEffect(() => {
    if (!hasAuthCookieHint()) {
      return;
    }
    refreshAuth();
  }, [refreshAuth]);

  const auth = authState.status === 'authenticated' ? authState.profile : null;

  React.useEffect(() => {
    if (authState.status !== 'authenticated') return;
    return attachWebActivity(() => window.location.assign('/admin/login'));
  }, [authState]);

  if (authState.status === 'loading') {
    return (
      <KajovoStartupSplash
        href="/admin/"
        eyebrow="Kájovo Hotel"
        title="Spouštím administraci"
        description="Ověřuji administrátorskou relaci, role view a připravuji jednotný vstup do celé webové aplikace."
      />
    );
  }

  if (location.pathname === '/login') {
    if (auth?.actorType === 'admin') {
      return <Navigate to="/" replace />;
    }
    return <AdminLoginPage authError={authState.status === 'error' ? authState.message : null} />;
  }

  if (authState.status === 'error') {
    return <AuthStatusPage description={authState.message} loginPath="/login" onRetry={refreshAuth} />;
  }

  if (!auth || auth.actorType !== 'admin') {
    return <Navigate to='/login' replace />;
  }

  const adminModules = auth.role === 'admin'
    ? [
      { key: 'users', label: 'Uživatelé', route: '/uzivatele', icon: 'users', active: true, section: 'records', permissions: ['read'] },
      { key: 'settings', label: 'Nastavení', route: '/nastaveni', icon: 'settings', active: true, section: 'records', permissions: ['read'] },
      { key: 'profile', label: 'Profil', route: '/profil', icon: 'users', active: true, section: 'records', permissions: [] },
    ]
    : [];
  const modules = [...ia.modules, ...adminModules];
  const effectiveRoleView = auth.activeRole ?? auth.role;
  const roleViewKeys: string[] = ROLE_MODULES[effectiveRoleView] ?? [];
  const moduleByKey = new Map(modules.map((module) => [module.key, module]));
  const roleScopedModules = roleViewKeys
    .map((key) => moduleByKey.get(key))
    .filter((module): module is typeof modules[number] => Boolean(module));
  const roleScopedPermissions = roleViewPermissionSet(effectiveRoleView, auth.permissions);
  const effectiveAuth: AuthProfile = {
    ...auth,
    activeRole: effectiveRoleView === 'admin' ? auth.activeRole : effectiveRoleView,
    permissions: mergeAdminViewPermissions(roleScopedPermissions, auth.permissions),
  };

  const isVisibleModule = (module: typeof modules[number]): boolean => {
    const required = Array.isArray(module.permissions) && module.permissions.length > 0 ? module.permissions : null;
    if (!required) {
      return true;
    }
    const permissionSource = ADMIN_PERSISTENT_MODULE_KEYS.has(module.key) ? auth.permissions : roleScopedPermissions;
    return required.every((permission) => permissionSource.has(`${module.key}:${permission}`));
  };

  const allowedRoleModules = roleScopedModules.filter(isVisibleModule);
  const persistentAdminModules = adminModules.filter((module) => {
    if (module.key === 'profile') {
      return true;
    }
    return isVisibleModule(module);
  });
  const auxiliaryModules = modules.filter((module) => {
    if (ADMIN_PERSISTENT_MODULE_KEYS.has(module.key)) {
      return false;
    }
    if (roleViewKeys.includes(module.key)) {
      return false;
    }
    const hasPermissions = Array.isArray(module.permissions) && module.permissions.length > 0;
    return !hasPermissions;
  });
  const adminNavModules = [...allowedRoleModules, ...persistentAdminModules, ...auxiliaryModules].map((module) => ({
    ...module,
    route: toAdminNavRoute(module.route),
  }));
  const adminHeaderModuleOrder = ['dashboard', 'housekeeping', 'breakfast', 'lost_found', 'issues', 'inventory', 'profile', 'users', 'settings', 'voice_core'];
  const adminShellModules = auth.role === 'admin'
    ? adminHeaderModuleOrder
      .map((key) => adminNavModules.find((module) => module.key === key))
      .filter((module): module is typeof adminNavModules[number] => Boolean(module))
    : adminNavModules;
  const shellNavigationRules = auth.role === 'admin'
    ? {
      ...ia.navigation.rules,
      grouping: false,
    }
    : ia.navigation.rules;
  const roleHomeRoute = effectiveRoleView === 'admin'
    ? '/'
    : toAdminNavRoute(allowedRoleModules[0]?.route ?? '/');
  const isAllowed = (moduleKey: string): boolean => {
    if (moduleKey === 'profile') {
      return true;
    }
    if (ADMIN_PERSISTENT_MODULE_KEYS.has(moduleKey)) {
      return canReadModule(auth.permissions, moduleKey);
    }
    return canReadModule(roleScopedPermissions, moduleKey);
  };
  const panelLayout = auth.role === 'admin' ? 'admin' : 'portal';
  const adminCurrentPath = toAdminNavRoute(location.pathname || '/');
  const roleViewLabel = roleSwitcherLabels[effectiveRoleView] ?? effectiveRoleView;
  const canManageBreakfast = effectiveRoleView === 'admin' || effectiveRoleView === 'recepce';
  const canManageInventory = effectiveRoleView === 'admin' || effectiveRoleView === 'sklad';
  return (
    <AuthContext.Provider value={effectiveAuth}>
      <AppShell
        modules={adminShellModules}
        navigationRules={shellNavigationRules}
        navigationSections={ia.navigation.sections}
        currentPath={adminCurrentPath}
        panelLayout={panelLayout}
      >
        <Routes>
        <Route path="/" element={effectiveRoleView !== 'admin' ? <Navigate to={roleHomeRoute} replace /> : isAllowed('dashboard') ? <DashboardLive /> : <AccessDeniedPage moduleLabel="P\u0159ehled" role={roleViewLabel} userId={auth.userId} />} />
<Route path="/pokojska" element={isAllowed('housekeeping') ? <HousekeepingAdmin /> : <AccessDeniedPage moduleLabel="Pokojsk\u00e1" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/snidane" element={isAllowed('breakfast') ? <BreakfastList /> : <AccessDeniedPage moduleLabel="S\u00eddan\u011b" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/snidane/nova" element={isAllowed('breakfast') && canManageBreakfast ? <BreakfastForm mode="create" /> : <AccessDeniedPage moduleLabel="S\u00eddan\u011b" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/snidane/:id" element={isAllowed('breakfast') && canManageBreakfast ? <BreakfastDetail /> : <AccessDeniedPage moduleLabel="S\u00eddan\u011b" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/snidane/:id/edit" element={isAllowed('breakfast') && canManageBreakfast ? <BreakfastForm mode="edit" /> : <AccessDeniedPage moduleLabel="S\u00eddan\u011b" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/ztraty-a-nalezy" element={isAllowed('lost_found') ? <LostFoundList /> : <AccessDeniedPage moduleLabel="Ztr\u00e1ty a n\u00e1lezy" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/ztraty-a-nalezy/novy" element={isAllowed('lost_found') ? <LostFoundForm mode="create" /> : <AccessDeniedPage moduleLabel="Ztr\u00e1ty a n\u00e1lezy" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/ztraty-a-nalezy/:id" element={isAllowed('lost_found') ? <LostFoundDetail /> : <AccessDeniedPage moduleLabel="Ztr\u00e1ty a n\u00e1lezy" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/ztraty-a-nalezy/:id/edit" element={isAllowed('lost_found') ? <LostFoundForm mode="edit" /> : <AccessDeniedPage moduleLabel="Ztr\u00e1ty a n\u00e1lezy" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/zavady" element={isAllowed('issues') ? <IssuesList /> : <AccessDeniedPage moduleLabel="Závady" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/zavady/nova" element={isAllowed('issues') ? <IssuesForm mode="create" /> : <AccessDeniedPage moduleLabel="Závady" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/zavady/:id" element={isAllowed('issues') ? <IssuesDetail /> : <AccessDeniedPage moduleLabel="Závady" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/zavady/:id/edit" element={isAllowed('issues') ? <IssuesForm mode="edit" /> : <AccessDeniedPage moduleLabel="Závady" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/sklad" element={isAllowed('inventory') ? <InventoryList /> : <AccessDeniedPage moduleLabel="Skladové hospodářství" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/sklad/nova" element={isAllowed('inventory') && canManageInventory ? <InventoryForm mode="create" /> : <AccessDeniedPage moduleLabel="Skladové hospodářství" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/sklad/:id" element={isAllowed('inventory') && canManageInventory ? <InventoryDetail /> : <AccessDeniedPage moduleLabel="Skladové hospodářství" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/sklad/:id/edit" element={isAllowed('inventory') && canManageInventory ? <InventoryForm mode="edit" /> : <AccessDeniedPage moduleLabel="Skladové hospodářství" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/uzivatele" element={isAllowed('users') ? <UsersAdmin /> : <AccessDeniedPage moduleLabel="Uživatelé" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/nastaveni" element={isAllowed('settings') ? <SettingsAdmin /> : <AccessDeniedPage moduleLabel="Nastavení" role={roleViewLabel} userId={auth.userId} />} />
        <Route path="/profil" element={<AdminProfilePage />} />
        <Route path="/login" element={<AdminLoginPage />} />
        <Route
          path="/intro"
          element={
            <React.Suspense fallback={<SkeletonPage />}><IntroRoute /></React.Suspense>
          }
        />
        <Route
          path="/offline"
          element={
            <React.Suspense fallback={<SkeletonPage />}><OfflineRoute /></React.Suspense>
          }
        />
        <Route
          path="/maintenance"
          element={
            <React.Suspense fallback={<SkeletonPage />}><MaintenanceRoute /></React.Suspense>
          }
        />
        <Route
          path="/404"
          element={
            <React.Suspense fallback={<SkeletonPage />}><NotFoundRoute /></React.Suspense>
          }
        />
        <Route path="/dalsi" element={<Navigate to="/" replace />} />
        <Route path="*" element={<Navigate to="/404" replace />} />
        </Routes>
      </AppShell>
    </AuthContext.Provider>
  );
}

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ClientErrorBoundary>
      <BrowserRouter basename="/admin">
        <AppRoutes />
      </BrowserRouter>
    </ClientErrorBoundary>
  </React.StrictMode>,
);
