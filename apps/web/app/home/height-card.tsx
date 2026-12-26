import type { Person } from "../../lib/api";
import type { RecordEntry } from "./use-record-entry";

export function HeightCard({ person, records }: {
  person: Person;
  records: RecordEntry;
}) {
  const { heightSaving, saveHeight } = records;
  return (
    <article className="card" data-testid="height-profile">
      <h2>Height for {person.display_name}</h2>
      {person.height_cm == null ? (
        <p data-testid="height-empty">No height recorded yet.</p>
      ) : (
        <p data-testid="height-value">
          Current height: {person.height_cm} cm
        </p>
      )}
      <form
        key={`${person.id}-${person.height_cm ?? "empty"}`}
        onSubmit={saveHeight}
      >
        <label>
          Height (cm)
          <input
            name="height_cm"
            type="number"
            step="0.01"
            defaultValue={
              person.height_cm == null
                ? ""
                : String(person.height_cm)
            }
            aria-describedby="height-help"
          />
        </label>
        <p id="height-help">Use centimeters. Leave blank to clear.</p>
        <button type="submit" disabled={heightSaving}>
          {heightSaving ? "Saving height…" : "Save height"}
        </button>
      </form>
    </article>
  );
}
