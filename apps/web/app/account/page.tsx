"use client";

import Link from "next/link";
import { type FormEvent, useEffect, useState } from "react";
import { api, ApiError, errorText, type SessionSummary } from "../../lib/api";
import { strings } from "../../lib/strings.ts";

const t = strings.account;

export default function AccountPage() {
  const [session, setSession] = useState<SessionSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [changed, setChanged] = useState(false);
  useEffect(() => {
    let cancelled = false;
    api.session().then((current) => {
      if (!cancelled) setSession(current);
    }).catch((reason) => {
      if (!cancelled && !(reason instanceof ApiError && reason.status === 401)) {
        setError(t.loadFailed);
      }
    }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const next = String(data.get("new_password"));
    if (next !== String(data.get("confirmation"))) {
      setError(t.mismatch);
      return;
    }
    setSaving(true);
    setError("");
    try {
      await api.changePassword({ current_password: String(data.get("current_password")), new_password: next });
      form.reset();
      setSession(null);
      setChanged(true);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        form.reset();
        setSession(null);
        setError(t.expired);
      } else {
        setError(errorText(reason, t.changeFailed));
      }
    } finally { setSaving(false); }
  }

  return <main>
    <header><Link href="/" className="back-link">{strings.app.backToToday}</Link><h1>{t.settings}</h1></header>
    {error ? <p className="error" role="alert" data-testid="password-error">{error}</p> : null}
    {loading ? <p>{t.checking}</p> : session ?
      <section className="card">
        <h2>{t.passwordTitle}</h2>
        <p>{t.passwordHelp}</p>
        <form onSubmit={changePassword} data-testid="password-change-form">
          <label>{t.currentPassword}<input type="password" name="current_password" autoComplete="current-password" required maxLength={1024} /></label>
          <label>{t.newPassword}<input type="password" name="new_password" autoComplete="new-password" required minLength={12} maxLength={128} /></label>
          <label>{t.confirmPassword}<input type="password" name="confirmation" autoComplete="new-password" required minLength={12} maxLength={128} /></label>
          <button type="submit" disabled={saving}>{saving ? t.changing : t.change}</button>
        </form>
      </section> : <section className="card">
        {changed ? <p role="status" data-testid="password-changed">{t.changed}</p> : <p>{t.signInFirst}</p>}
        <Link href="/" data-testid="password-sign-in">{strings.auth.login}</Link>
      </section>}
  </main>;
}
