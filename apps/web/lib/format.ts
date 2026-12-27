import { locale, strings } from "./strings.ts";

const dateTime = new Intl.DateTimeFormat(locale, {
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const date = new Intl.DateTimeFormat(locale, {
  year: "numeric",
  month: "numeric",
  day: "numeric",
});

function format(formatter: Intl.DateTimeFormat, value: string | number): string {
  const time = new Date(value);
  return Number.isNaN(time.getTime()) ? String(value) : formatter.format(time);
}

export function formatDateTime(value: string | number): string {
  return format(dateTime, value);
}

export function formatDate(value: string | number): string {
  return format(date, value);
}

export function formatNumber(value: number): string {
  return value.toLocaleString(locale, { maximumFractionDigits: 20 });
}

export function unitLabel(unit: string): string {
  const units: Record<string, string> = strings.units;
  return Object.hasOwn(units, unit) ? units[unit] : unit;
}

export function withUnit(value: number, unit: keyof typeof strings.units): string {
  return `${formatNumber(value)} ${strings.units[unit]}`;
}

export type MetricReadings = {
  systolic_bp_mm_hg: number | null;
  diastolic_bp_mm_hg: number | null;
  heart_rate_bpm: number | null;
  steps: number | null;
  weight_kg: number | null;
  blood_glucose_mg_dl: number | null;
  sleep_hours: number | null;
};

const singleReadings = [
  ["heart_rate_bpm", "bpm"],
  ["steps", "steps"],
  ["weight_kg", "kg"],
  ["blood_glucose_mg_dl", "mg/dL"],
  ["sleep_hours", "hours"],
] as const;

// Each recorded value of one measurement with its unit, in the order they are shown.
export function metricReadings(
  metric: MetricReadings,
): { name: keyof typeof strings.metrics.names; value: string }[] {
  const { systolic_bp_mm_hg: systolic, diastolic_bp_mm_hg: diastolic } = metric;
  const pressure =
    systolic !== null && diastolic !== null
      ? [
          {
            name: "blood_pressure" as const,
            value: `${formatNumber(systolic)}/${withUnit(diastolic, "mmHg")}`,
          },
        ]
      : [
          ...(systolic !== null
            ? [{ name: "systolic_bp_mm_hg" as const, value: withUnit(systolic, "mmHg") }]
            : []),
          ...(diastolic !== null
            ? [{ name: "diastolic_bp_mm_hg" as const, value: withUnit(diastolic, "mmHg") }]
            : []),
        ];
  return [
    ...pressure,
    ...singleReadings.flatMap(([name, unit]) => {
      const value = metric[name];
      return value === null ? [] : [{ name, value: withUnit(value, unit) }];
    }),
  ];
}

// Rows from the iPhone share the source type of a CSV; their note says where they are from.
export function metricSource(metric: { source_type: string; note: string | null }): string {
  if (metric.source_type !== "external_csv") {
    return strings.metrics.manual;
  }
  return metric.note?.startsWith(`${strings.appleHealth.source}：`)
    ? strings.appleHealth.source
    : strings.metrics.importedCsv;
}

export function localDateTimeInputValue(value: string): string {
  const time = new Date(value);
  if (Number.isNaN(time.getTime())) {
    return "";
  }
  time.setMinutes(time.getMinutes() - time.getTimezoneOffset());
  return time.toISOString().slice(0, 16);
}
