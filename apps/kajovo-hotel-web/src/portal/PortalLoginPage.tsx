import React from 'react';
import { Icon, KajovoFullLockup } from '@kajovo/ui';
import { getAuthBundle, setPortalLocale, t, type PortalLocale } from '@kajovo/shared';
import { LocaleSwitcher } from './LocaleSwitcher';

type PortalLoginPageProps = {
  initialError?: string | null;
};

async function readLoginError(response: Response, fallback: string): Promise<string> {
  await response.body?.cancel();
  if (response.status === 401) {
    return t('Neplatné uživatelské jméno nebo heslo.');
  }
  return fallback;
}

export function PortalLoginPage({ initialError = null }: PortalLoginPageProps = {}): JSX.Element {
  const [locale, setLocale] = React.useState<PortalLocale>(() => { setPortalLocale('cs'); return 'cs'; });
  const bundle = React.useMemo(() => getAuthBundle('portal', locale), [locale]);
  const { copy } = bundle;

  React.useEffect(() => {
    if (typeof document === 'undefined') {
      return;
    }
    document.documentElement.lang = bundle.locale;
    document.title = bundle.copy.eyebrow;
  }, [bundle.copy.eyebrow, bundle.locale]);

  const [email, setEmail] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [error, setError] = React.useState<string | null>(initialError);
  const [resetOpen, setResetOpen] = React.useState(false);
  const [resetBusy, setResetBusy] = React.useState(false);
  const [resetMessage, setResetMessage] = React.useState<string | null>(null);

  React.useEffect(() => {
    setError(initialError);
  }, [initialError]);

  async function login(event: React.FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setError(null);
    const principal = email.trim();
    if (!principal || !password) {
      setError(copy.credentialsRequired ?? copy.loginError ?? t('Vyplňte uživatelské jméno i heslo.'));
      return;
    }
    const response = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ email: principal, password, web_activity_session: true }),
    });
    if (!response.ok) {
      setError(await readLoginError(response, copy.loginError ?? t('Přihlášení se nepodařilo.')));
      return;
    }
    const next = new URLSearchParams(window.location.search).get('next');
    window.location.assign(next?.startsWith('/') && !next.startsWith('//') && !next.startsWith('/\\') ? next : '/');
  }

  async function requestPasswordReset(event: React.FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setResetBusy(true);
    setResetMessage(null);
    try {
      const response = await fetch('/api/auth/request-password-reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ email: email.trim() }),
      });
      if (!response.ok) throw new Error('request_failed');
      setResetMessage(copy.forgotInfo);
    } catch {
      setResetMessage(t('Žádost se nepodařilo odeslat. Zkontrolujte připojení a zkuste to znovu.'));
    } finally {
      setResetBusy(false);
    }
  }

  return (
    <main className="k-login-page" data-testid="portal-login-page">
      <section className="k-login-card" aria-labelledby="portal-login-title">
        <LocaleSwitcher locale={locale} onSelect={(value) => { setPortalLocale(value); setLocale(value); }} />
        <KajovoFullLockup href="/" title={t("Kájovo Hotel")} subtitle={t("Provozní portál")} />
        <p className="k-login-eyebrow">{copy.eyebrow}</p>
        <h1 id="portal-login-title">{t("Vítejte v Kájovo Hotel")}</h1>
        <p className="k-login-copy">{t("Přihlaste se do provozního portálu. Po ověření účtu navážete přesně tam, kde začíná dnešní směna.")}{' '}</p>
        <form className="k-login-form" onSubmit={(event) => void login(event)}>
          <label className="k-login-label" htmlFor="portal-email">{t("Uživatelské jméno")}{' '}</label>
          <input
            id="portal-email"
            className="k-input"
            type="email"
            value={email}
            autoComplete="username"
            autoCapitalize="none"
            autoCorrect="off"
            inputMode="email"
            spellCheck={false}
            onChange={(event) => setEmail(event.target.value)}
          />
          <label className="k-login-label" htmlFor="portal-password">
            {copy.passwordLabel}
          </label>
          <input
            id="portal-password"
            className="k-input"
            type="password"
            value={password}
            autoComplete="current-password"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            onChange={(event) => setPassword(event.target.value)}
          />
          <button className="k-button" type="submit">{t("Přihlásit")}{' '}</button>
          {error ? (
            <p className="k-login-copy" role="alert">
              {error}
            </p>
          ) : null}
        </form>
        <button className="k-button secondary" type="button" onClick={() => { setResetOpen((open) => !open); setResetMessage(null); }}>
          {resetOpen ? t('Zavřít obnovu hesla') : copy.forgotAction}
        </button>
        {resetOpen ? <form className="k-login-form" onSubmit={(event) => void requestPasswordReset(event)}>
          <label className="k-login-label" htmlFor="portal-reset-request-email">{t('E-mail pro obnovení přístupu')}</label>
          <input id="portal-reset-request-email" className="k-input" type="email" value={email} autoComplete="username" required onChange={(event) => setEmail(event.target.value)} />
          <button className="k-button" type="submit" disabled={resetBusy || !email.trim()}>
            {resetBusy ? t('Odesílám žádost…') : t('Poslat odkaz pro změnu hesla')}
          </button>
          {resetMessage ? <p className="k-login-copy" role="status">{resetMessage}</p> : null}
        </form> : null}
      </section>
      <aside className="k-login-preview" aria-label={t("Přehled provozního portálu")}>
        <div className="k-card">
          <div className="k-card__header">
            <div className="k-card__title-wrap">
              <p className="k-card__eyebrow">{t("Dnešní provoz")}</p>
              <h3>{t("Jedno rozhraní pro celou směnu")}</h3>
            </div>
            <Icon name="layout-dashboard" className="k-card__icon" title={t("Přehled")} />
          </div>
          <div className="k-card__body k-grid">
            <div className="k-nav-link"><Icon name="utensils" className="k-nav-link__icon" /><span>{t("Snídaně")}</span></div>
            <div className="k-nav-link"><Icon name="tool" className="k-nav-link__icon" /><span>{t("Závady a pokojská")}</span></div>
            <div className="k-nav-link"><Icon name="search" className="k-nav-link__icon" /><span>{t("Ztráty a nálezy")}</span></div>
            <div className="k-nav-link"><Icon name="file-text" className="k-nav-link__icon" /><span>{t("Hlášení, profil a směnové úkoly")}</span></div>
          </div>
        </div>
      </aside>
    </main>
  );
}
