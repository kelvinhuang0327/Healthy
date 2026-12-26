"use client";

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
} from "react";
import type { HealthAnalyticsPoint } from "../../lib/api";

export type TrendChartSeries = { label: string; points: HealthAnalyticsPoint[] };

type Reading = {
  id: string;
  time: number;
  source: string;
  // One entry per series; null when this reading has no value for that series.
  values: (number | null)[];
};

const HEIGHT = 190;
const MARGIN = { top: 14, right: 14, bottom: 26, left: 56 };
const DEFAULT_WIDTH = 320;
const MAX_VISIBLE_DOTS = 120;
// Both pass 3:1 contrast on the card surface and stay apart under colour-vision
// deficiency; the second series is also drawn with square markers.
const SERIES_COLORS = ["#1b7f5e", "#c2571a"];

export function formatNumber(value: number): string {
  // Small daily changes and lab values keep three significant digits instead of
  // rounding to zero.
  return String(Number(Math.abs(value) < 1 ? value.toPrecision(3) : value.toFixed(3)));
}

function sourceLabel(point: HealthAnalyticsPoint): string {
  if (point.source_type === "report") {
    return `Report: ${point.source_name ?? "Unknown source"}`;
  }
  return point.source_type === "external_csv" ? "Imported CSV" : "Manual";
}

function buildReadings(series: TrendChartSeries[]): Reading[] {
  const readings = new Map<string, Reading>();
  series.forEach(({ points }, index) => {
    for (const point of points) {
      const reading = readings.get(point.source_id) ?? {
        id: point.source_id,
        time: new Date(point.observed_at).getTime(),
        source: sourceLabel(point),
        values: series.map(() => null),
      };
      reading.values[index] = point.value;
      readings.set(point.source_id, reading);
    }
  });
  return [...readings.values()].sort((left, right) => left.time - right.time);
}

function valueTicks(minimum: number, maximum: number): number[] {
  const padding = maximum === minimum ? Math.max(Math.abs(maximum) * 0.05, 1) : 0;
  const low = minimum - padding;
  const high = maximum + padding;
  const rawStep = (high - low) / 3;
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const step = ([1, 2, 5].find((factor) => factor * magnitude >= rawStep) ?? 10) * magnitude;
  const first = Math.floor(low / step);
  const last = Math.ceil(high / step);
  return Array.from({ length: last - first + 1 }, (_, index) =>
    Number(((first + index) * step).toPrecision(12)),
  );
}

function shortDate(time: number): string {
  return new Date(time).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export function TrendChart({
  title,
  unit,
  series,
}: {
  title: string;
  unit: string | null;
  series: TrendChartSeries[];
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(DEFAULT_WIDTH);
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const [tableOpen, setTableOpen] = useState(false);
  const readings = useMemo(() => buildReadings(series), [series]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) {
      return;
    }
    // Drawing at the real width keeps text and hit areas readable on a phone.
    const observer = new ResizeObserver(([entry]) => {
      setWidth(Math.max(Math.round(entry.contentRect.width), 200));
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, []);

  const scale = useMemo(() => {
    let minimum = Infinity;
    let maximum = -Infinity;
    for (const reading of readings) {
      for (const value of reading.values) {
        if (value !== null) {
          minimum = Math.min(minimum, value);
          maximum = Math.max(maximum, value);
        }
      }
    }
    const ticks = valueTicks(minimum, maximum);
    const low = ticks[0];
    const high = ticks[ticks.length - 1];
    const firstTime = readings[0].time;
    const timeSpan = readings[readings.length - 1].time - firstTime;
    const plotWidth = width - MARGIN.left - MARGIN.right;
    const plotHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
    return {
      ticks,
      x: (time: number) =>
        MARGIN.left + (timeSpan === 0 ? 0.5 : (time - firstTime) / timeSpan) * plotWidth,
      y: (value: number) => MARGIN.top + (1 - (value - low) / (high - low)) * plotHeight,
    };
  }, [readings, width]);

  const firstReading = readings[0];
  const lastReading = readings[readings.length - 1];
  const sameDate = shortDate(firstReading.time) === shortDate(lastReading.time);
  const suffix = unit === null ? "" : ` ${unit}`;

  function describeValues(reading: Reading): string {
    return reading.values
      .flatMap((value, index) =>
        value === null
          ? []
          : [`${series.length > 1 ? `${series[index].label} ` : ""}${formatNumber(value)}${suffix}`],
      )
      .join(", ");
  }

  function describe(reading: Reading): string {
    return `${new Date(reading.time).toLocaleString()}: ${describeValues(reading)}. Source: ${reading.source}`;
  }

  function selectNearest(event: MouseEvent<SVGSVGElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    const pointerX = ((event.clientX - bounds.left) / bounds.width) * width;
    const pointerY = ((event.clientY - bounds.top) / bounds.height) * HEIGHT;
    let nearest = 0;
    let nearestDistance = Infinity;
    readings.forEach((reading, index) => {
      for (const value of reading.values) {
        if (value !== null) {
          const distance = Math.hypot(
            scale.x(reading.time) - pointerX,
            scale.y(value) - pointerY,
          );
          if (distance < nearestDistance) {
            nearest = index;
            nearestDistance = distance;
          }
        }
      }
    });
    setSelectedIndex(nearest);
  }

  function moveSelection(event: KeyboardEvent<SVGSVGElement>) {
    const last = readings.length - 1;
    const current = selectedIndex ?? last;
    const next = {
      ArrowLeft: selectedIndex === null ? last : current - 1,
      ArrowDown: selectedIndex === null ? last : current - 1,
      ArrowRight: selectedIndex === null ? last : current + 1,
      ArrowUp: selectedIndex === null ? last : current + 1,
      Home: 0,
      End: last,
    }[event.key];
    if (next !== undefined) {
      event.preventDefault();
      setSelectedIndex(Math.min(Math.max(next, 0), last));
    }
  }

  const selected = selectedIndex === null ? null : readings[selectedIndex];

  return (
    <div className="trend-chart" ref={containerRef}>
      {series.length > 1 ? (
        <ul className="trend-legend">
          {series.map(({ label }, index) => (
            <li key={label}>
              <svg width="14" height="10" aria-hidden="true">
                <Marker index={index} x={7} y={5} />
              </svg>
              {label}
            </li>
          ))}
        </ul>
      ) : null}
      <svg
        className="trend-chart-plot"
        viewBox={`0 0 ${width} ${HEIGHT}`}
        height={HEIGHT}
        role="slider"
        tabIndex={0}
        aria-label={`${title} chart, ${readings.length} reading(s). Use the arrow keys to move between readings.`}
        aria-valuemin={1}
        aria-valuemax={readings.length}
        aria-valuenow={(selectedIndex ?? readings.length - 1) + 1}
        aria-valuetext={describe(selected ?? lastReading)}
        onClick={selectNearest}
        onPointerMove={(event) => {
          if (event.pointerType === "mouse") {
            selectNearest(event);
          }
        }}
        onKeyDown={moveSelection}
        data-testid="analytics-chart"
      >
        {scale.ticks.map((tick) => (
          <g key={tick}>
            <line
              className="trend-gridline"
              x1={MARGIN.left}
              x2={width - MARGIN.right}
              y1={scale.y(tick)}
              y2={scale.y(tick)}
            />
            <text x={MARGIN.left - 8} y={scale.y(tick) + 4} textAnchor="end">
              {tick.toLocaleString(undefined, { maximumFractionDigits: 6 })}
            </text>
          </g>
        ))}
        <text
          x={sameDate ? scale.x(firstReading.time) : MARGIN.left}
          y={HEIGHT - 6}
          textAnchor={sameDate && firstReading.time === lastReading.time ? "middle" : "start"}
        >
          {shortDate(firstReading.time)}
        </text>
        {sameDate ? null : (
          <text x={width - MARGIN.right} y={HEIGHT - 6} textAnchor="end">
            {shortDate(lastReading.time)}
          </text>
        )}
        {selected ? (
          <line
            className="trend-crosshair"
            x1={scale.x(selected.time)}
            x2={scale.x(selected.time)}
            y1={MARGIN.top}
            y2={HEIGHT - MARGIN.bottom}
          />
        ) : null}
        {series.map(({ label }, seriesIndex) => (
          <g key={label}>
            <polyline
              fill="none"
              stroke={SERIES_COLORS[seriesIndex]}
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
              points={readings
                .flatMap((reading) => {
                  const value = reading.values[seriesIndex];
                  return value === null ? [] : [`${scale.x(reading.time)},${scale.y(value)}`];
                })
                .join(" ")}
            />
            {readings.map((reading, index) => {
              const value = reading.values[seriesIndex];
              if (
                value === null ||
                (readings.length > MAX_VISIBLE_DOTS && index !== selectedIndex)
              ) {
                return null;
              }
              return (
                <Marker
                  key={reading.id}
                  index={seriesIndex}
                  x={scale.x(reading.time)}
                  y={scale.y(value)}
                  selected={index === selectedIndex}
                  testId="analytics-point"
                />
              );
            })}
          </g>
        ))}
      </svg>
      <p className="trend-readout" data-testid="analytics-readout">
        {selected ? (
          <>
            <strong>{describeValues(selected)}</strong>
            <span>{new Date(selected.time).toLocaleString()}</span>
            <span>Source: {selected.source}</span>
          </>
        ) : (
          <span>Select a point to see its date, value and source.</span>
        )}
      </p>
      <details onToggle={(event) => setTableOpen(event.currentTarget.open)}>
        <summary data-testid="analytics-table-toggle">Show readings as a table</summary>
        {tableOpen ? (
          <div className="trend-table">
            <table data-testid="analytics-table">
              <caption className="sr-only">{title} readings, newest first</caption>
              <thead>
                <tr>
                  <th scope="col">Date</th>
                  {series.map(({ label }) => (
                    <th scope="col" key={label}>
                      {label}
                    </th>
                  ))}
                  <th scope="col">Source</th>
                </tr>
              </thead>
              <tbody>
                {[...readings].reverse().map((reading) => (
                  <tr key={reading.id}>
                    <td>{new Date(reading.time).toLocaleString()}</td>
                    {reading.values.map((value, index) => (
                      <td key={series[index].label}>
                        {value === null ? "" : `${formatNumber(value)}${suffix}`}
                      </td>
                    ))}
                    <td>{reading.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </details>
    </div>
  );
}

function Marker({
  index,
  x,
  y,
  selected = false,
  testId,
}: {
  index: number;
  x: number;
  y: number;
  selected?: boolean;
  testId?: string;
}) {
  const radius = selected ? 6 : 4;
  const shared = {
    fill: SERIES_COLORS[index],
    className: "trend-marker",
    "data-testid": testId,
    "data-selected": selected || undefined,
  };
  return index === 0 ? (
    <circle cx={x} cy={y} r={radius} {...shared} />
  ) : (
    <rect x={x - radius} y={y - radius} width={radius * 2} height={radius * 2} {...shared} />
  );
}
