import type { Person } from "../../lib/api";
import { formatNumber } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";
import type { RecordEntry } from "./use-record-entry";

const t = strings.height;

export function HeightCard({ person, records }: { person: Person; records: RecordEntry }) {
  const { heightSaving, saveHeight } = records;
  return (
    <article className="card" data-testid="height-profile">
      <h2>{t.title(person.display_name)}</h2>
      {person.height_cm == null ? (
        <p data-testid="height-empty">{t.empty}</p>
      ) : (
        <p data-testid="height-value">{t.current(formatNumber(person.height_cm))}</p>
      )}
      <form key={`${person.id}-${person.height_cm ?? "empty"}`} onSubmit={saveHeight}>
        <label>
          {t.field}
          <input
            name="height_cm"
            type="number"
            step="0.01"
            defaultValue={person.height_cm == null ? "" : String(person.height_cm)}
            aria-describedby="height-help"
          />
        </label>
        <p id="height-help">{t.help}</p>
        <button type="submit" disabled={heightSaving}>
          {heightSaving ? t.saving : t.save}
        </button>
      </form>
    </article>
  );
}
