"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  api,
  errorText,
  InputError,
  type HealthReportDetail,
  type Person,
  type ReportIntake,
  type ReportIntakeDetail,
  type ReportIntakeObservationEdit,
  type SessionSummary,
} from "../../lib/api";
import { codeLabel, intakeError, personOption, provenanceText } from "../../lib/api-text.ts";
import { formatDate, formatNumber } from "../../lib/format.ts";
import { strings } from "../../lib/strings.ts";

const t = strings.reports;

type ReviewObservation = {
  id?: string;
  code: string;
  display_name: string;
  value_numeric: string;
  value_text: string;
  unit: string;
  reference_range: string;
  observed_at: string;
  parser_provenance: string;
  parser_confidence: number | null;
};

type SelectionContext = {
  personId: string | null;
  intakeId: string | null;
  version: number;
};

function dateInputValue(value: string | null): string {
  return value ? value.slice(0, 10) : "";
}

function observationForReview(
  observation: ReportIntakeDetail["observations"][number],
): ReviewObservation {
  return {
    id: observation.id,
    code: observation.code,
    display_name: observation.display_name,
    value_numeric:
      observation.value_numeric === null
        ? ""
        : String(observation.value_numeric),
    value_text: observation.value_text ?? "",
    unit: observation.unit ?? "",
    reference_range: observation.reference_range ?? "",
    observed_at: dateInputValue(observation.observed_at),
    parser_provenance: observation.parser_provenance,
    parser_confidence: observation.parser_confidence,
  };
}

function emptyObservation(): ReviewObservation {
  return {
    code: "NEW_OBSERVATION",
    display_name: t.newObservation,
    value_numeric: "",
    value_text: "",
    unit: "",
    reference_range: "",
    observed_at: "",
    parser_provenance: "human_added",
    parser_confidence: null,
  };
}

function repeatedMeasurementNotices(observations: ReviewObservation[]): string[] {
  const groups = new Map<string, ReviewObservation[]>();
  for (const observation of observations) {
    const code = observation.code.trim().toUpperCase();
    if (code) groups.set(code, [...(groups.get(code) ?? []), observation]);
  }
  return [...groups.entries()].filter(([, rows]) => rows.length > 1).map(([code, rows]) => {
    const signatures = new Set(rows.map((row) => JSON.stringify([
      row.value_numeric.trim() ? Number(row.value_numeric) : null,
      row.value_text.trim(), row.unit.trim(), row.observed_at, row.reference_range.trim(),
    ])));
    return signatures.size > 1
      ? t.repeatedDiffer(code)
      : t.repeatedSame(code, rows.length);
  });
}

function toApiObservation(
  observation: ReviewObservation,
): ReportIntakeObservationEdit {
  const numericText = observation.value_numeric.trim();
  const numericValue = numericText ? Number(numericText) : null;
  if (numericText && !Number.isFinite(numericValue)) {
    throw new InputError(t.numberRequired(observation.display_name));
  }
  return {
    ...(observation.id ? { id: observation.id } : {}),
    code: observation.code,
    display_name: observation.display_name,
    value_numeric: numericValue,
    value_text: observation.value_text.trim() || null,
    unit: observation.unit.trim() || null,
    reference_range: observation.reference_range.trim() || null,
    observed_at: observation.observed_at
      ? `${observation.observed_at}T00:00:00Z`
      : null,
  };
}

function intakeStatusLabel(intake: ReportIntake): string {
  return intake.report_voided_at ? t.statuses.voided : codeLabel(t.statuses, intake.status);
}

function extractionMethodLabel(method: ReportIntake["extraction_method"]): string {
  return codeLabel(t.methods, method);
}

// Puts a review first in the list, and links it from the voided review it came from.
function withReview(intakes: ReportIntake[], detail: ReportIntake): ReportIntake[] {
  return [
    detail,
    ...intakes
      .filter((intake) => intake.id !== detail.id)
      .map((intake) =>
        intake.id === detail.previous_intake_id
          ? { ...intake, next_intake_id: detail.id }
          : intake,
      ),
  ];
}

// The report date has no time, so it is shown as written instead of shifted to the
// browser's timezone.
function reportDate(value: string): string {
  return formatDate(`${value.slice(0, 10)}T00:00:00`);
}

export default function ReportsPage() {
  const [session, setSession] = useState<SessionSummary | null>(null);
  const [persons, setPersons] = useState<Person[]>([]);
  const [selectedPersonId, setSelectedPersonId] = useState<string | null>(null);
  const [intakes, setIntakes] = useState<ReportIntake[]>([]);
  const [selectedIntakeId, setSelectedIntakeId] = useState<string | null>(null);
  const [selectedIntake, setSelectedIntake] =
    useState<ReportIntakeDetail | null>(null);
  const [confirmedReport, setConfirmedReport] =
    useState<HealthReportDetail | null>(null);
  const [loadedIntakePersonId, setLoadedIntakePersonId] = useState<
    string | null
  >(null);
  const [loadedDetailId, setLoadedDetailId] = useState<string | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [sourceName, setSourceName] = useState("");
  const [reportedAt, setReportedAt] = useState("");
  const [observations, setObservations] = useState<ReviewObservation[]>([]);
  const repeatedNotices = useMemo(() => repeatedMeasurementNotices(observations), [observations]);
  const [authLoading, setAuthLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [voidSaving, setVoidSaving] = useState(false);
  const [reReviewSaving, setReReviewSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  // The voided report someone chose to review again on another page.
  const requestedReportIdRef = useRef<string | null>(null);
  const selectionContextRef = useRef<SelectionContext>({
    personId: null,
    intakeId: null,
    version: 0,
  });

  function setSelectionContext(
    personId: string | null,
    intakeId: string | null,
  ) {
    selectionContextRef.current = {
      personId,
      intakeId,
      version: selectionContextRef.current.version + 1,
    };
  }

  function isCurrentSelection(context: SelectionContext): boolean {
    const current = selectionContextRef.current;
    return (
      current.personId === context.personId &&
      current.intakeId === context.intakeId &&
      current.version === context.version
    );
  }

  function clearReviewState() {
    setSelectedIntake(null);
    setConfirmedReport(null);
    setLoadedDetailId(null);
    setSourceName("");
    setReportedAt("");
    setObservations([]);
    setDirty(false);
  }

  function showReviewDetail(detail: ReportIntakeDetail) {
    setSelectedIntake(detail);
    setConfirmedReport(null);
    setSourceName(detail.source_name);
    setReportedAt(dateInputValue(detail.reported_at));
    setObservations(detail.observations.map(observationForReview));
    setDirty(false);
    setLoadedDetailId(detail.id);
  }

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.session(), api.persons()])
      .then(([current, rows]) => {
        if (cancelled) {
          return;
        }
        const query = new URLSearchParams(window.location.search);
        const requestedPersonId = query.get("person_id");
        requestedReportIdRef.current = query.get("report_id");
        const person =
          rows.find((candidate) => candidate.id === requestedPersonId) ??
          rows.find((candidate) => candidate.is_default) ??
          rows[0] ??
          null;
        setSelectionContext(person?.id ?? null, null);
        setSession(current);
        setPersons(rows);
        setSelectedPersonId(person?.id ?? null);
      })
      .catch(() => {
        if (!cancelled) {
          setSession(null);
          setPersons([]);
          setSelectionContext(null, null);
          setSelectedPersonId(null);
          setError(t.signIn);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setAuthLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!selectedPersonId) {
      return;
    }
    const requestPersonId = selectedPersonId;
    let cancelled = false;
    api
      .reportIntakes(requestPersonId)
      .then((rows) => {
        if (
          cancelled ||
          selectionContextRef.current.personId !== requestPersonId
        ) {
          return;
        }
        setIntakes(rows);
        const currentIntakeId = selectionContextRef.current.intakeId;
        const requestedReportId = requestedReportIdRef.current;
        requestedReportIdRef.current = null;
        const requestedIntake = requestedReportId
          ? rows.find((intake) => intake.report_id === requestedReportId)
          : undefined;
        if (requestedReportId && !requestedIntake) {
          setMessage(t.reReview.noUpload);
        }
        const nextIntakeId = rows.some(
          (intake) => intake.id === currentIntakeId,
        )
          ? currentIntakeId
          : (requestedIntake?.id ?? rows[0]?.id ?? null);
        if (nextIntakeId !== currentIntakeId) {
          setSelectionContext(requestPersonId, nextIntakeId);
          setSelectedIntakeId(nextIntakeId);
          clearReviewState();
          setUploading(false);
          setSaving(false);
          setConfirming(false);
        } else {
          setSelectedIntakeId(nextIntakeId);
        }
        setLoadedIntakePersonId(requestPersonId);
      })
      .catch((reason) => {
        if (
          !cancelled &&
          selectionContextRef.current.personId === requestPersonId
        ) {
          setError(errorText(reason, t.loadFailed));
          setIntakes([]);
          setSelectionContext(requestPersonId, null);
          setSelectedIntakeId(null);
          clearReviewState();
          setUploading(false);
          setSaving(false);
          setConfirming(false);
          setLoadedIntakePersonId(requestPersonId);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPersonId]);

  useEffect(() => {
    if (!selectedPersonId || !selectedIntakeId) {
      return;
    }
    const requestPersonId = selectedPersonId;
    const requestIntakeId = selectedIntakeId;
    const requestContext = { ...selectionContextRef.current };
    if (
      requestContext.personId !== requestPersonId ||
      requestContext.intakeId !== requestIntakeId
    ) {
      return;
    }
    let cancelled = false;
    api
      .reportIntake(requestPersonId, requestIntakeId)
      .then((detail) => {
        if (cancelled || !isCurrentSelection(requestContext)) {
          return;
        }
        showReviewDetail(detail);
        if (detail.status === "confirmed" && detail.report_id && !detail.report_voided_at) {
          api
            .healthReport(requestPersonId, detail.report_id)
            .then((report) => {
              if (!cancelled && isCurrentSelection(requestContext)) {
                setConfirmedReport(report);
              }
            })
            .catch(() => {
              if (!cancelled && isCurrentSelection(requestContext)) {
                setConfirmedReport(null);
              }
            });
        }
      })
      .catch((reason) => {
        if (!cancelled && isCurrentSelection(requestContext)) {
          setError(errorText(reason, t.reviewLoadFailed));
          setSelectedIntake(null);
          setLoadedDetailId(requestIntakeId);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selectedIntakeId, selectedPersonId]);

  const selectedPerson = useMemo(
    () => persons.find((person) => person.id === selectedPersonId) ?? null,
    [persons, selectedPersonId],
  );

  function selectIntake(intakeId: string | null) {
    if (
      selectionContextRef.current.personId === selectedPersonId &&
      selectionContextRef.current.intakeId === intakeId
    ) {
      setSelectedIntakeId(intakeId);
      return;
    }
    setSelectionContext(selectedPersonId, intakeId);
    setSelectedIntakeId(intakeId);
    clearReviewState();
    setUploading(false);
    setSaving(false);
    setConfirming(false);
    setError("");
    setMessage("");
  }

  function selectPerson(personId: string) {
    setSelectionContext(personId, null);
    setSelectedPersonId(personId);
    setIntakes([]);
    setSelectedIntakeId(null);
    clearReviewState();
    setLoadedIntakePersonId(null);
    setSelectedFile(null);
    setUploading(false);
    setSaving(false);
    setConfirming(false);
    setError("");
    setMessage("");
  }

  const intakesLoading = Boolean(
    selectedPersonId && loadedIntakePersonId !== selectedPersonId,
  );
  const detailLoading = Boolean(
    selectedIntakeId && loadedDetailId !== selectedIntakeId,
  );

  function updateObservation(
    index: number,
    field: keyof ReviewObservation,
    value: string,
  ) {
    setObservations((current) =>
      current.map((observation, candidateIndex) =>
        candidateIndex === index
          ? { ...observation, [field]: value }
          : observation,
      ),
    );
    setDirty(true);
  }

  async function uploadReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await extractReport();
  }

  async function extractReport(retryIntakeId?: string) {
    if (uploading) return;
    const requestPersonId = selectedPersonId;
    const requestFile = selectedFile;
    const requestContext = { ...selectionContextRef.current };
    if (
      !requestPersonId ||
      !requestFile ||
      requestContext.personId !== requestPersonId
    ) {
      setError(t.fileRequired);
      return;
    }
    if (retryIntakeId && (
      requestContext.intakeId !== retryIntakeId || selectedIntake?.status !== "failed"
    )) return;
    setUploading(true);
    setError("");
    setMessage("");
    try {
      const detail = retryIntakeId
        ? await api.retryReportIntake(requestPersonId, retryIntakeId, requestFile)
        : await api.createReportIntake(requestPersonId, requestFile);
      if (!isCurrentSelection(requestContext)) {
        return;
      }
      setUploading(false);
      setSelectedFile(null);
      const fileInput = document.getElementById(
        "report-file",
      ) as HTMLInputElement | null;
      if (fileInput) {
        fileInput.value = "";
      }
      setMessage(
        detail.status === "pending_review"
          ? detail.previous_intake_id
            ? reReviewMessage(detail, t.reReview.uploaded)
            : t.extracted
          : detail.status === "confirmed"
            ? t.alreadyConfirmed
            : intakeError(detail),
      );
      // Retry and duplicate uploads preserve the ID, so the selection effect
      // will not run again. Hydrate from the server response immediately.
      openReview(requestPersonId, detail);
      if (detail.status === "confirmed" && detail.report_id && !detail.report_voided_at) {
        const loadedContext = { ...selectionContextRef.current };
        try {
          const report = await api.healthReport(requestPersonId, detail.report_id);
          if (isCurrentSelection(loadedContext)) setConfirmedReport(report);
        } catch {
          if (isCurrentSelection(loadedContext)) {
            setError(t.confirmedLoadFailed);
          }
        }
      }
    } catch (reason) {
      if (isCurrentSelection(requestContext)) {
        setError(errorText(reason, t.uploadFailed));
      }
    } finally {
      if (isCurrentSelection(requestContext)) {
        setUploading(false);
      }
    }
  }

  function openReview(personId: string, detail: ReportIntakeDetail) {
    setIntakes((current) => withReview(current, detail));
    setSelectionContext(personId, detail.id);
    setSelectedIntakeId(detail.id);
    showReviewDetail(detail);
  }

  function reReviewMessage(detail: ReportIntakeDetail, started: string): string {
    if (intakes.some((intake) => intake.id === detail.id)) {
      return t.reReview.alreadyOpen;
    }
    return detail.error_message
      ? t.reReview.unreadable(intakeError(detail))
      : started;
  }

  async function changeReReview(change: "start" | "abandon") {
    const requestPersonId = selectedPersonId;
    const requestIntakeId = selectedIntake?.id;
    const requestContext = { ...selectionContextRef.current };
    if (
      reReviewSaving ||
      !requestPersonId ||
      !requestIntakeId ||
      requestContext.personId !== requestPersonId ||
      requestContext.intakeId !== requestIntakeId
    ) {
      return;
    }
    setReReviewSaving(true);
    setError("");
    setMessage("");
    try {
      const send =
        change === "start" ? api.reviewReportAgain : api.abandonReportReReview;
      const detail = await send(requestPersonId, requestIntakeId);
      if (selectionContextRef.current.personId !== requestPersonId) {
        return;
      }
      if (change === "abandon") {
        setIntakes((current) =>
          current
            .filter((intake) => intake.id !== requestIntakeId)
            .map((intake) => (intake.id === detail.id ? detail : intake)),
        );
      }
      if (!isCurrentSelection(requestContext)) {
        return;
      }
      if (change === "start") {
        setMessage(reReviewMessage(detail, t.reReview.started));
        openReview(requestPersonId, detail);
      } else {
        setMessage(t.reReview.abandoned);
        setSelectionContext(requestPersonId, detail.id);
        setSelectedIntakeId(detail.id);
        showReviewDetail(detail);
      }
    } catch (reason) {
      if (isCurrentSelection(requestContext)) {
        setError(
          errorText(
            reason,
            change === "start" ? t.reReview.startFailed : t.reReview.abandonFailed,
          ),
        );
      }
    } finally {
      setReReviewSaving(false);
    }
  }

  async function saveReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (
      !selectedPersonId ||
      !selectedIntake ||
      selectionContextRef.current.personId !== selectedPersonId ||
      selectionContextRef.current.intakeId !== selectedIntake.id ||
      selectedIntake.status !== "pending_review"
    ) {
      return;
    }
    if (!sourceName.trim()) {
      setError(t.sourceRequired);
      return;
    }
    if (!reportedAt) {
      setError(t.dateRequired);
      return;
    }
    const requestPersonId = selectedPersonId;
    const requestIntakeId = selectedIntake.id;
    const requestContext = { ...selectionContextRef.current };
    try {
      const candidateEdits = observations.map(toApiObservation);
      setSaving(true);
      setError("");
      const detail = await api.updateReportIntake(
        requestPersonId,
        requestIntakeId,
        {
          source_name: sourceName.trim(),
          reported_at: `${reportedAt}T00:00:00Z`,
          observations: candidateEdits,
        },
      );
      if (!isCurrentSelection(requestContext)) {
        return;
      }
      setSelectedIntake(detail);
      setIntakes((current) =>
        current.map((intake) => (intake.id === detail.id ? detail : intake)),
      );
      setMessage(t.saved);
      setDirty(false);
    } catch (reason) {
      if (isCurrentSelection(requestContext)) {
        setError(errorText(reason, t.saveFailed));
      }
    } finally {
      if (isCurrentSelection(requestContext)) {
        setSaving(false);
      }
    }
  }

  async function confirmReview() {
    if (
      !selectedPersonId ||
      !selectedIntake ||
      selectionContextRef.current.personId !== selectedPersonId ||
      selectionContextRef.current.intakeId !== selectedIntake.id ||
      dirty ||
      selectedIntake.status !== "pending_review"
    ) {
      return;
    }
    const requestPersonId = selectedPersonId;
    const requestIntakeId = selectedIntake.id;
    const requestContext = { ...selectionContextRef.current };
    setConfirming(true);
    setError("");
    try {
      const detail = await api.confirmReportIntake(
        requestPersonId,
        requestIntakeId,
      );
      if (!isCurrentSelection(requestContext)) {
        return;
      }
      setSelectedIntake(detail);
      setIntakes((current) =>
        current.map((intake) => (intake.id === detail.id ? detail : intake)),
      );
      setMessage(
        detail.report_voided_at
          ? t.skippedMatching
          : t.confirmed,
      );
      if (detail.report_id && !detail.report_voided_at) {
        try {
          const report = await api.healthReport(requestPersonId, detail.report_id);
          if (isCurrentSelection(requestContext)) {
            setConfirmedReport(report);
          }
        } catch {
          if (isCurrentSelection(requestContext)) {
            setError(t.confirmedDetailFailed);
          }
        }
      }
    } catch (reason) {
      if (isCurrentSelection(requestContext)) {
        setError(errorText(reason, t.confirmFailed));
      }
    } finally {
      if (isCurrentSelection(requestContext)) {
        setConfirming(false);
      }
    }
  }

  async function setReportVoided(voided: boolean) {
    const requestPersonId = selectedPersonId;
    const reportId = selectedIntake?.report_id;
    const requestIntakeId = selectedIntake?.id;
    const requestContext = { ...selectionContextRef.current };
    if (
      voidSaving ||
      !requestPersonId ||
      !requestIntakeId ||
      !reportId ||
      requestContext.personId !== requestPersonId ||
      requestContext.intakeId !== requestIntakeId
    ) {
      return;
    }
    setVoidSaving(true);
    setError("");
    setMessage("");
    try {
      const change = voided ? api.voidRecord : api.restoreRecord;
      const state = await change(requestPersonId, "reports", reportId);
      if (selectionContextRef.current.personId === requestPersonId) {
        // Two files with the same results share one report, so update both.
        setIntakes((current) =>
          current.map((intake) =>
            intake.report_id === reportId
              ? { ...intake, report_voided_at: state.voided_at }
              : intake,
          ),
        );
      }
      if (!isCurrentSelection(requestContext)) {
        return;
      }
      setSelectedIntake((current) =>
        current ? { ...current, report_voided_at: state.voided_at } : current,
      );
      setMessage(
        voided
          ? t.voidedMessage
          : t.restoredMessage,
      );
      if (!voided && !confirmedReport) {
        const report = await api.healthReport(requestPersonId, reportId);
        if (isCurrentSelection(requestContext)) {
          setConfirmedReport(report);
        }
      }
    } catch (reason) {
      if (isCurrentSelection(requestContext)) {
        setError(errorText(reason, t.voidFailed(voided)));
      }
    } finally {
      setVoidSaving(false);
    }
  }

  // Opens the review before or after this one when the same file was reviewed again.
  function renderReviewLinks(intake: ReportIntake) {
    const { previous_intake_id: previous, next_intake_id: next } = intake;
    return previous || next ? (
      <div className="report-review-actions">
        {previous ? (
          <button
            className="secondary"
            type="button"
            onClick={() => selectIntake(previous)}
            data-testid="previous-review-button"
          >
            {t.reReview.previous}
          </button>
        ) : null}
        {next ? (
          <button
            className="secondary"
            type="button"
            onClick={() => selectIntake(next)}
            data-testid="next-review-button"
          >
            {t.reReview.next}
          </button>
        ) : null}
      </div>
    ) : null;
  }

  function renderStartReReview(intake: ReportIntake) {
    if (!intake.report_voided_at || intake.next_intake_id) {
      return null;
    }
    const otherActive = intakes.some(
      (other) =>
        other.file_sha256 === intake.file_sha256 &&
        other.status === "confirmed" &&
        !other.report_voided_at,
    );
    return otherActive ? (
      <p className="muted" data-testid="re-review-unavailable">
        {t.reReview.otherActive}
      </p>
    ) : (
      <>
        <p className="muted">{t.reReview.startHelp}</p>
        <div className="report-review-actions">
          <button
            type="button"
            disabled={reReviewSaving}
            onClick={() => void changeReReview("start")}
            data-testid="start-re-review-button"
          >
            {reReviewSaving ? t.reReview.starting : t.reReview.start}
          </button>
        </div>
      </>
    );
  }

  function renderIntakeCard(intake: ReportIntake) {
    return (
      <li
        className={`report-intake-card report-intake-${
          intake.report_voided_at ? "voided" : intake.status
        }`}
        key={intake.id}
        data-testid="report-intake-card"
        data-intake-id={intake.id}
        data-intake-status={intake.status}
      >
        <button
          className="report-intake-select"
          type="button"
          onClick={() => selectIntake(intake.id)}
          aria-pressed={selectedIntakeId === intake.id}
        >
          <span>
            <strong>{intake.source_name}</strong>
            <small>{intake.source_filename}</small>
          </span>
          <span className="pill">{intakeStatusLabel(intake)}</span>
        </button>
        <p>
          {extractionMethodLabel(intake.extraction_method)}
          {intake.reported_at
            ? ` · ${reportDate(intake.reported_at)}`
            : ` · ${t.dateNeeded}`}
        </p>
        {intake.status === "failed" && intake.error_message ? (
          <p className="error" data-testid="report-intake-failure">
            {intakeError(intake)}
          </p>
        ) : null}
        {intake.status === "confirmed" && intake.report_id ? (
          <p className="confirmed-report-reference">
            {t.reportId} <code>{intake.report_id}</code>
          </p>
        ) : null}
      </li>
    );
  }

  return (
    <main>
      <header>
        <Link className="back-link" href="/">
          {strings.app.backToToday}
        </Link>
        <h1>{t.title}</h1>
        <p className="lede">
          {t.lede}
        </p>
      </header>

      {error ? (
        <p className="error" role="alert" data-testid="report-intake-error">
          {error}
        </p>
      ) : null}
      {message ? (
        <p
          className="import-summary"
          role="status"
          data-testid="report-intake-message"
        >
          {message}
        </p>
      ) : null}

      {authLoading ? (
        <p data-testid="report-intake-loading">{t.loading}</p>
      ) : session && selectedPerson ? (
        <section className="reports-page" data-testid="reports-page">
          <div className="reports-toolbar">
            <label>
              {strings.common.person}
              <select
                value={selectedPerson.id}
                onChange={(event) => selectPerson(event.target.value)}
                data-testid="reports-person-select"
              >
                {persons.map((person) => (
                  <option key={person.id} value={person.id}>
                    {personOption(person)}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <article className="card report-upload-card">
            <h2>{t.uploadTitle}</h2>
            <p className="muted">{t.uploadHelp}</p>
            <form
              onSubmit={uploadReport}
              data-testid="report-intake-upload-form"
            >
              <label htmlFor="report-file">{t.file}</label>
              <input
                id="report-file"
                type="file"
                accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
                onChange={(event) =>
                  setSelectedFile(event.target.files?.[0] ?? null)
                }
                data-testid="report-file-input"
              />
              <button
                type="submit"
                disabled={uploading || !selectedFile}
                data-testid="report-upload-button"
              >
                {uploading ? t.uploading : t.upload}
              </button>
            </form>
            {selectedIntake?.status === "failed" ? (
              <div data-testid="report-retry-section">
                <p>{t.retryHelp(selectedIntake.source_filename)}</p>
                <button
                  type="button"
                  disabled={uploading || !selectedFile}
                  onClick={() => void extractReport(selectedIntake.id)}
                  data-testid="report-retry-button"
                >
                  {uploading ? t.retrying : t.retry}
                </button>
              </div>
            ) : null}
          </article>

          <section className="card" data-testid="report-intake-list-section">
            <div className="report-section-heading">
              <div>
                <span className="pill">{t.listPill}</span>
                <h2>{t.listTitle(selectedPerson.display_name)}</h2>
              </div>
              {intakesLoading ? <span className="muted">{strings.common.loading}</span> : null}
            </div>
            {intakes.length === 0 && !intakesLoading ? (
              <p className="history-empty" data-testid="report-intake-empty">
                {t.empty}
              </p>
            ) : (
              <ul className="report-intake-list">
                {intakes.map(renderIntakeCard)}
              </ul>
            )}
          </section>

          {detailLoading ? (
            <p data-testid="report-review-loading">{t.reviewLoading}</p>
          ) : null}
          {selectedIntake && selectedIntake.status === "pending_review" ? (
            <section
              className="card report-review-card"
              data-testid="report-review-section"
            >
              <div className="report-section-heading">
                <div>
                  <span className="pill">{t.reviewPill}</span>
                  <h2>{t.reviewTitle}</h2>
                </div>
                <span className="muted">
                  {extractionMethodLabel(selectedIntake.extraction_method)}
                </span>
              </div>
              <p className="review-warning" data-testid="report-review-warning">
                {t.reviewWarning}
              </p>
              {selectedIntake.previous_intake_id ? (
                <div data-testid="re-review-note">
                  <p>{t.reReview.note}</p>
                  {selectedIntake.error_message ? (
                    <p className="review-warning" data-testid="re-review-unreadable">
                      {t.reReview.unreadable(intakeError(selectedIntake))}
                    </p>
                  ) : null}
                  {renderReviewLinks(selectedIntake)}
                </div>
              ) : null}
              {repeatedNotices.length > 0 ? (
                <ul className="review-warning" data-testid="report-repeat-warning">
                  {repeatedNotices.map((notice) => <li key={notice}>{notice}</li>)}
                </ul>
              ) : null}
              <form onSubmit={saveReview} data-testid="report-review-form">
                <div className="report-review-meta">
                  <label>
                    {t.sourceName}
                    <input
                      value={sourceName}
                      onChange={(event) => {
                        setSourceName(event.target.value);
                        setDirty(true);
                      }}
                      data-testid="report-source-name"
                    />
                  </label>
                  <label>
                    {t.reportDate}
                    <input
                      type="date"
                      value={reportedAt}
                      onChange={(event) => {
                        setReportedAt(event.target.value);
                        setDirty(true);
                      }}
                      data-testid="report-reported-at"
                    />
                  </label>
                </div>
                <div className="report-table-wrap">
                  <table
                    className="report-observations"
                    data-testid="report-candidate-table"
                  >
                    <thead>
                      <tr>
                        <th>{t.columns.name}</th>
                        <th>{t.columns.numeric}</th>
                        <th>{t.columns.text}</th>
                        <th>{t.columns.unit}</th>
                        <th>{t.columns.reference}</th>
                        <th>{t.columns.date}</th>
                        <th>{t.columns.provenance}</th>
                        <th aria-label={t.columns.actions} />
                      </tr>
                    </thead>
                    <tbody>
                      {observations.map((observation, index) => (
                        <tr
                          key={observation.id ?? `new-${index}`}
                          data-testid="report-candidate-row"
                          data-observation-id={observation.id ?? "new"}
                        >
                          <td>
                            <label>
                              <span className="sr-only">{t.codeField}</span>
                              <input
                                value={observation.code}
                                onChange={(event) =>
                                  updateObservation(
                                    index,
                                    "code",
                                    event.target.value,
                                  )
                                }
                                data-testid="report-candidate-code"
                              />
                            </label>
                            <label>
                              <span className="sr-only">{t.nameField}</span>
                              <input
                                value={observation.display_name}
                                onChange={(event) =>
                                  updateObservation(
                                    index,
                                    "display_name",
                                    event.target.value,
                                  )
                                }
                                data-testid="report-candidate-name"
                              />
                            </label>
                          </td>
                          <td>
                            <input
                              type="number"
                              step="any"
                              value={observation.value_numeric}
                              onChange={(event) =>
                                updateObservation(
                                  index,
                                  "value_numeric",
                                  event.target.value,
                                )
                              }
                              data-testid="report-candidate-value"
                            />
                          </td>
                          <td>
                            <input
                              value={observation.value_text}
                              onChange={(event) =>
                                updateObservation(
                                  index,
                                  "value_text",
                                  event.target.value,
                                )
                              }
                              data-testid="report-candidate-text"
                            />
                          </td>
                          <td>
                            <input
                              value={observation.unit}
                              onChange={(event) =>
                                updateObservation(
                                  index,
                                  "unit",
                                  event.target.value,
                                )
                              }
                              data-testid="report-candidate-unit"
                            />
                          </td>
                          <td>
                            <input
                              value={observation.reference_range}
                              onChange={(event) =>
                                updateObservation(
                                  index,
                                  "reference_range",
                                  event.target.value,
                                )
                              }
                              data-testid="report-candidate-reference"
                            />
                          </td>
                          <td>
                            <input
                              type="date"
                              value={observation.observed_at}
                              onChange={(event) =>
                                updateObservation(
                                  index,
                                  "observed_at",
                                  event.target.value,
                                )
                              }
                              data-testid="report-candidate-date"
                            />
                          </td>
                          <td className="report-provenance">
                            <span>{provenanceText(observation.parser_provenance)}</span>
                            {observation.parser_confidence === null ? (
                              <small>{t.noConfidence}</small>
                            ) : (
                              <small>
                                {t.confidence((observation.parser_confidence * 100).toFixed(1))}
                              </small>
                            )}
                          </td>
                          <td>
                            <button
                              className="secondary"
                              type="button"
                              onClick={() => {
                                setObservations((current) =>
                                  current.filter(
                                    (_, candidateIndex) =>
                                      candidateIndex !== index,
                                  ),
                                );
                                setDirty(true);
                              }}
                              data-testid="report-candidate-delete"
                            >
                              {t.remove}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="report-review-actions">
                  <button
                    className="secondary"
                    type="button"
                    onClick={() => {
                      setObservations((current) => [
                        ...current,
                        emptyObservation(),
                      ]);
                      setDirty(true);
                    }}
                    data-testid="report-candidate-add"
                  >
                    {t.add}
                  </button>
                  <button
                    type="submit"
                    disabled={saving}
                    data-testid="report-review-save"
                  >
                    {saving ? t.saving : t.save}
                  </button>
                  <button
                    type="button"
                    disabled={confirming || dirty || reReviewSaving}
                    onClick={() => void confirmReview()}
                    data-testid="report-review-confirm"
                  >
                    {confirming ? t.confirming : t.confirm}
                  </button>
                </div>
                {dirty ? (
                  <p className="muted" data-testid="report-review-unsaved">
                    {t.unsaved}
                  </p>
                ) : null}
              </form>
              {selectedIntake.previous_intake_id ? (
                <>
                  <p className="muted">{t.reReview.abandonHelp}</p>
                  <div className="report-review-actions">
                    <button
                      className="secondary"
                      type="button"
                      disabled={reReviewSaving || saving || confirming}
                      onClick={() => void changeReReview("abandon")}
                      data-testid="abandon-re-review-button"
                    >
                      {reReviewSaving ? t.reReview.abandoning : t.reReview.abandon}
                    </button>
                  </div>
                </>
              ) : null}
            </section>
          ) : null}

          {selectedIntake && selectedIntake.status === "confirmed" ? (
            <section
              className="card confirmed-report-card"
              data-testid="confirmed-health-report"
            >
              <span className="pill">
                {selectedIntake.report_voided_at ? t.statuses.voided : t.confirmedPill}
              </span>
              <h2>
                {selectedIntake.report_voided_at ? t.voidedTitle : t.confirmedTitle}
              </h2>
              <p>
                {t.created}
                <code>{selectedIntake.report_id}</code>
                <br />
                {t.schema}
                <code>healthy.health-report.v1</code>
              </p>
              <p>{strings.common.source(selectedIntake.source_name)}</p>
              {confirmedReport || selectedIntake.report_voided_at ? (
                <ul className="confirmed-observations">
                  {(confirmedReport ?? selectedIntake).observations.map((observation) => (
                    <li key={observation.id}>
                      <strong>{observation.display_name}</strong>：
                      {observation.value_numeric === null
                        ? observation.value_text
                        : formatNumber(observation.value_numeric)}
                      {observation.unit ? ` ${observation.unit}` : ""}
                      {observation.reference_range
                        ? ` · ${t.reference(observation.reference_range)}`
                        : ""}
                    </li>
                  ))}
                </ul>
              ) : null}
              {selectedIntake.report_voided_at ? null : (
                <Link
                  className="history-link"
                  href={`/history?person_id=${encodeURIComponent(selectedPerson.id)}`}
                  data-testid="confirmed-report-history-link"
                >
                  {t.openHistory}
                </Link>
              )}
              {renderReviewLinks(selectedIntake)}
              {renderStartReReview(selectedIntake)}
              <div className="report-review-actions">
                <button
                  className="secondary"
                  type="button"
                  disabled={voidSaving}
                  onClick={() => void setReportVoided(!selectedIntake.report_voided_at)}
                  data-testid={
                    selectedIntake.report_voided_at
                      ? "restore-report-button"
                      : "void-report-button"
                  }
                >
                  {selectedIntake.report_voided_at ? t.restore : t.void}
                </button>
              </div>
            </section>
          ) : null}
        </section>
      ) : !error ? (
        <p data-testid="report-intake-no-person">{t.noPerson}</p>
      ) : null}
    </main>
  );
}
