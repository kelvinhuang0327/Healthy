import type { Person } from "../../lib/api";
import { codeLabel, scoreComponentText, scoreLimitations } from "../../lib/api-text.ts";
import { formatNumber } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import type { HomeData } from "./use-home-data";

const t = strings.score;

function inputNames(codes: string[]): string {
  return codes.map((code) => codeLabel(t.inputs, code)).join("、") || strings.common.none;
}

export function HealthScoreCard({ person, home }: { person: Person; home: HomeData }) {
  const { healthScore, refreshHealthScore } = home;
  return (
    <article className="card" data-testid="health-score-card">
      <div className="session">
        <div>
          <span className="pill">{t.pill}</span>
          <h2>{t.title(person.display_name)}</h2>
        </div>
        <button
          className="secondary"
          type="button"
          data-testid="health-score-refresh-button"
          onClick={() => void refreshHealthScore()}
        >
          {strings.common.refresh}
        </button>
      </div>
      {healthScore ? (
        <>
          <p className={`score score-${healthScore.status}`}>
            <strong data-testid="health-score-value">{healthScore.score ?? "—"}</strong>
            <span data-testid="health-score-status">
              {codeLabel(t.statuses, healthScore.status)}
            </span>
          </p>
          <p>{t.basis(formatNumber(healthScore.data_points), healthScore.rule_version)}</p>
          {healthScore.components.length ? (
            <ul className="score-components">
              {healthScore.components.map((component) => {
                const text = scoreComponentText(component, healthScore.rule_version);
                return (
                  <li key={component.kind}>
                    <span>
                      <strong>{text.label}</strong>
                      <br />
                      {text.rationale}
                    </span>
                    <span>{t.points(component.points)}</span>
                  </li>
                );
              })}
            </ul>
          ) : null}
          <div className="muted" data-testid="health-score-coverage">
            <strong>{t.coverage}</strong>
            <p>{t.evaluated(inputNames(healthScore.coverage.evaluated_inputs))}</p>
            <p>{t.missing(inputNames(healthScore.coverage.missing_inputs))}</p>
            <p>{t.unsupported(inputNames(healthScore.coverage.unsupported_sources))}</p>
          </div>
          <p className="muted">{scoreLimitations(healthScore)}</p>
          <p className="muted" data-testid="health-score-disclaimer">
            {t.disclaimer}
          </p>
        </>
      ) : (
        <p>{t.unavailable}</p>
      )}
    </article>
  );
}
