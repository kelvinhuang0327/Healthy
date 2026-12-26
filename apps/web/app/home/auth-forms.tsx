import { strings } from "../../lib/strings.ts";
import type { HomeData } from "./use-home-data";

const t = strings.auth;

export function AuthForms({ home }: { home: HomeData }) {
  const { login, register } = home;
  return (
    <section className="grid" aria-label={t.label}>
      <article className="card">
        <h2>{t.registerTitle}</h2>
        <form onSubmit={register} data-testid="register-form">
          <label>
            {t.email}
            <input name="email" type="email" autoComplete="email" required />
          </label>
          <label>
            {t.password}
            <input
              name="password"
              type="password"
              minLength={12}
              autoComplete="new-password"
              required
            />
          </label>
          <label>
            {t.displayName}
            <input name="display_name" maxLength={120} required />
          </label>
          <button type="submit">{t.register}</button>
        </form>
      </article>

      <article className="card">
        <h2>{t.loginTitle}</h2>
        <form onSubmit={login} data-testid="login-form">
          <label>
            {t.email}
            <input name="email" type="email" autoComplete="email" required />
          </label>
          <label>
            {t.password}
            <input name="password" type="password" autoComplete="current-password" required />
          </label>
          <button type="submit">{t.login}</button>
        </form>
      </article>
    </section>
  );
}
