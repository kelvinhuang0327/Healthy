"use client";

import { type FormEvent, useState } from "react";
import {
  api,
  errorText,
  InputError,
  type HealthMetricInput,
  type SymptomLogInput,
} from "../../lib/api";
import { strings } from "../../lib/strings.ts";
import type { VoidableRecord } from "../voided-records";
import { sortMetrics, sortSymptoms } from "./helpers";
import type { HomeData } from "./use-home-data";

function numberFieldOrNull(form: FormData, name: string): number | null {
  const raw = form.get(name);
  if (raw === null || raw === "") {
    return null;
  }
  return Number(raw);
}

function healthMetricInputFromForm(form: FormData): HealthMetricInput {
  const recordedAtLocal = String(form.get("recorded_at") ?? "");
  const recordedAt = recordedAtLocal ? new Date(recordedAtLocal) : new Date();
  if (Number.isNaN(recordedAt.getTime())) {
    throw new InputError(strings.metrics.invalidTime);
  }
  const note = String(form.get("note") ?? "").trim();
  return {
    recorded_at: recordedAt.toISOString(),
    systolic_bp_mm_hg: numberFieldOrNull(form, "systolic_bp_mm_hg"),
    diastolic_bp_mm_hg: numberFieldOrNull(form, "diastolic_bp_mm_hg"),
    heart_rate_bpm: numberFieldOrNull(form, "heart_rate_bpm"),
    steps: numberFieldOrNull(form, "steps"),
    weight_kg: numberFieldOrNull(form, "weight_kg"),
    blood_glucose_mg_dl: numberFieldOrNull(form, "blood_glucose_mg_dl"),
    sleep_hours: numberFieldOrNull(form, "sleep_hours"),
    note: note || null,
  };
}

function symptomLogInputFromForm(form: FormData): SymptomLogInput {
  const occurredAtLocal = String(form.get("occurred_at") ?? "");
  const occurredAt = new Date(occurredAtLocal);
  if (Number.isNaN(occurredAt.getTime())) {
    throw new InputError(strings.symptoms.invalidTime);
  }
  const estimatedStartDate = String(form.get("estimated_start_date") ?? "").trim();
  const note = String(form.get("note") ?? "").trim();
  return {
    symptom: String(form.get("symptom") ?? "").trim(),
    occurred_at: occurredAt.toISOString(),
    severity: Number(form.get("severity")),
    duration_minutes: numberFieldOrNull(form, "duration_minutes"),
    estimated_start_date: estimatedStartDate || null,
    estimated_duration_days: numberFieldOrNull(form, "estimated_duration_days"),
    note: note || null,
  };
}

// Saving, editing, voiding and importing measurements and symptoms.
export function useRecordEntry(data: HomeData) {
  const {
    selectedPerson,
    selectedPersonIdRef,
    setPersons,
    setMetrics,
    setSymptomLogs,
    setVoidedRecords,
    setVoidNotice,
    setEditingMetricId,
    setEditingSymptomId,
    setCsvImportSummary,
    setError,
    refreshAssistantToday,
    refreshHealthScore,
    refreshRecordSummaries,
    refreshRiskSignals,
  } = data;
  const [heightSaving, setHeightSaving] = useState(false);
  const [metricSaving, setMetricSaving] = useState(false);
  const [symptomSaving, setSymptomSaving] = useState(false);
  const [csvImporting, setCsvImporting] = useState(false);
  const [voidSaving, setVoidSaving] = useState(false);

  async function saveHeight(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const form = new FormData(event.currentTarget);
    const rawHeight = String(form.get("height_cm") ?? "").trim();
    const heightCm = rawHeight ? Number(rawHeight) : null;
    if (
      heightCm !== null &&
      (!Number.isFinite(heightCm) || heightCm <= 0)
    ) {
      setError(strings.height.invalid);
      return;
    }
    setHeightSaving(true);
    try {
      const updated = await api.updatePersonHeight(personId, heightCm);
      setPersons((current) =>
        current.map((person) => (person.id === updated.id ? updated : person)),
      );
      await refreshRiskSignals();
    } catch (reason) {
      setError(errorText(reason, strings.height.failed));
    } finally {
      setHeightSaving(false);
    }
  }

  async function createHealthMetric(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || metricSaving) {
      return;
    }
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setMetricSaving(true);
    try {
      const created = await api.createHealthMetric(
        personId,
        healthMetricInputFromForm(form),
      );
      if (selectedPersonIdRef.current === personId) {
        setMetrics((current) =>
          sortMetrics([created, ...current.filter((row) => row.id !== created.id)]),
        );
        formElement.reset();
        await refreshRecordSummaries(personId);
      }
    } catch (reason) {
      setError(errorText(reason, strings.metrics.failed));
    } finally {
      setMetricSaving(false);
    }
  }

  async function updateHealthMetric(
    event: FormEvent<HTMLFormElement>,
    metricId: string,
  ) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || metricSaving) {
      return;
    }
    setMetricSaving(true);
    try {
      const updated = await api.updateHealthMetric(
        personId,
        metricId,
        healthMetricInputFromForm(new FormData(event.currentTarget)),
      );
      if (selectedPersonIdRef.current === personId) {
        setMetrics((current) =>
          sortMetrics([updated, ...current.filter((row) => row.id !== updated.id)]),
        );
        setEditingMetricId(null);
        await refreshRecordSummaries(personId);
      }
    } catch (reason) {
      setError(errorText(reason, strings.metrics.updateFailed));
    } finally {
      setMetricSaving(false);
    }
  }

  async function setRecordVoided(record: VoidableRecord, voided: boolean) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || voidSaving) {
      return;
    }
    setVoidSaving(true);
    try {
      const change = voided ? api.voidRecord : api.restoreRecord;
      await change(personId, record.collection, record.id);
      if (selectedPersonIdRef.current !== personId) {
        return;
      }
      setVoidNotice((current) =>
        voided ? record : current?.id === record.id ? null : current,
      );
      try {
        const [metricRows, symptomRows, voidedRows] = await Promise.all([
          api.healthMetrics(personId),
          api.symptomLogs(personId),
          api.voidedRecords(personId),
        ]);
        if (selectedPersonIdRef.current === personId) {
          setMetrics(metricRows);
          setSymptomLogs(symptomRows);
          setVoidedRecords(voidedRows);
        }
      } catch {
        setError(strings.voided.refreshFailed(voided));
      }
      await refreshRecordSummaries(personId);
    } catch (reason) {
      if (selectedPersonIdRef.current === personId) {
        setError(errorText(reason, strings.voided.failed(voided)));
      }
    } finally {
      setVoidSaving(false);
    }
  }

  async function importMetricCsv(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setCsvImportSummary(null);
    const personId = selectedPerson?.id;
    if (!personId || csvImporting) {
      return;
    }
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setCsvImporting(true);
    try {
      const file = form.get("csv_file") as File | null;
      const rawText = String(form.get("csv_text") ?? "").trim();
      let payload = "";
      if (file && file.size > 0) {
        payload = await file.text();
      } else if (rawText) {
        payload = rawText;
      } else {
        setError(strings.csv.contentRequired);
        return;
      }

      const summary = await api.importMetricCsv(personId, payload);
      if (selectedPersonIdRef.current === personId) {
        setCsvImportSummary(summary);
        formElement.reset();
        try {
          const rows = await api.healthMetrics(personId);
          if (selectedPersonIdRef.current === personId) {
            setMetrics(rows);
          }
        } catch {
          setError(strings.csv.refreshFailed);
        }
        await refreshRecordSummaries(personId);
      }
    } catch (reason) {
      setError(errorText(reason, strings.csv.failed));
    } finally {
      setCsvImporting(false);
    }
  }

  async function createSymptomLog(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || symptomSaving) {
      return;
    }
    const formElement = event.currentTarget;
    setSymptomSaving(true);
    try {
      const created = await api.createSymptomLog(
        personId,
        symptomLogInputFromForm(new FormData(formElement)),
      );
      if (selectedPersonIdRef.current === personId) {
        setSymptomLogs((current) =>
          sortSymptoms([created, ...current.filter((row) => row.id !== created.id)]),
        );
        formElement.reset();
        await Promise.all([
          refreshHealthScore(personId),
          refreshAssistantToday(personId),
        ]);
      }
    } catch (reason) {
      setError(errorText(reason, strings.symptoms.failed));
    } finally {
      setSymptomSaving(false);
    }
  }

  async function updateSymptomLog(
    event: FormEvent<HTMLFormElement>,
    symptomId: string,
  ) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId || symptomSaving) {
      return;
    }
    setSymptomSaving(true);
    try {
      const updated = await api.updateSymptomLog(
        personId,
        symptomId,
        symptomLogInputFromForm(new FormData(event.currentTarget)),
      );
      if (selectedPersonIdRef.current === personId) {
        setSymptomLogs((current) =>
          sortSymptoms([updated, ...current.filter((row) => row.id !== updated.id)]),
        );
        setEditingSymptomId(null);
        await Promise.all([
          refreshHealthScore(personId),
          refreshAssistantToday(personId),
        ]);
      }
    } catch (reason) {
      setError(errorText(reason, strings.symptoms.updateFailed));
    } finally {
      setSymptomSaving(false);
    }
  }

  return {
    heightSaving,
    metricSaving,
    symptomSaving,
    csvImporting,
    voidSaving,
    saveHeight,
    createHealthMetric,
    updateHealthMetric,
    setRecordVoided,
    importMetricCsv,
    createSymptomLog,
    updateSymptomLog,
  };
}

export type RecordEntry = ReturnType<typeof useRecordEntry>;
