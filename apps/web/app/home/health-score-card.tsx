import type { Person } from "../../lib/api";
import type { HomeData } from "./use-home-data";

export function HealthScoreCard({ person, home }: {
  person: Person;
  home: HomeData;
}) {
  const { healthScore, refreshHealthScore } = home;
  return (
    <article className="card" data-testid="health-score-card">
      <div className="session">
        <div>
          <span className="pill">Deterministic V1</span>
          <h2>Health signal for {person.display_name}</h2>
        </div>
        <button
          className="secondary"
          type="button"
          data-testid="health-score-refresh-button"
          onClick={() => void refreshHealthScore()}
        >
          Refresh
        </button>
      </div>
      {healthScore ? (
        <>
          <p className={`score score-${healthScore.status}`}>
            <strong data-testid="health-score-value">
              {healthScore.score ?? "—"}
            </strong>
            <span data-testid="health-score-status">
              {healthScore.status.replace("_", " ")}
            </span>
          </p>
          <p>
            Based on {healthScore.data_points} data point
            {healthScore.data_points === 1 ? "" : "s"} · rule{" "}
            {healthScore.rule_version}
          </p>
          {healthScore.components.length ? (
            <ul className="score-components">
              {healthScore.components.map((component) => (
                <li key={component.kind}>
                  <span>
                    <strong>{component.label}</strong>
                    <br />
                    {component.rationale}
                  </span>
                  <span>{component.points}/100</span>
                </li>
              ))}
            </ul>
          ) : null}
          <div className="muted" data-testid="health-score-coverage">
            <strong>Coverage</strong>
            <p>
              Evaluated: {healthScore.coverage.evaluated_inputs.join(", ") || "none"}
            </p>
            <p>
              Missing ordinary data: {healthScore.coverage.missing_inputs.join(", ") || "none"}
            </p>
            <p>
              Unavailable / not evaluated: {healthScore.coverage.unsupported_sources.join(", ")}
            </p>
          </div>
          <p className="muted">{healthScore.limitations}</p>
          <p className="muted" data-testid="health-score-disclaimer">
            This score is a limited rules-based summary, not a medical diagnosis or a
            substitute for advice from a qualified clinician.
          </p>
        </>
      ) : (
        <p>Health signal unavailable.</p>
      )}
    </article>
  );
}
