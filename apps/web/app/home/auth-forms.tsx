import type { HomeData } from "./use-home-data";

export function AuthForms({ home }: {
  home: HomeData;
}) {
  const { login, register } = home;
  return (
    <section className="grid" aria-label="Authentication">
      <article className="card">
        <h2>Create account</h2>
        <form onSubmit={register} data-testid="register-form">
          <label>
            Email
            <input name="email" type="email" autoComplete="email" required />
          </label>
          <label>
            Password
            <input
              name="password"
              type="password"
              minLength={12}
              autoComplete="new-password"
              required
            />
          </label>
          <label>
            Your display name
            <input name="display_name" maxLength={120} required />
          </label>
          <button type="submit">Register securely</button>
        </form>
      </article>

      <article className="card">
        <h2>Sign in</h2>
        <form onSubmit={login} data-testid="login-form">
          <label>
            Email
            <input name="email" type="email" autoComplete="email" required />
          </label>
          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
            />
          </label>
          <button type="submit">Sign in</button>
        </form>
      </article>
    </section>
  );
}
