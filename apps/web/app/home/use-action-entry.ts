"use client";

import type { FormEvent } from "react";
import { api, type ActionRecommendation } from "../../lib/api";
import { acceptedActionIdentityKey, recommendationIdentityKey } from "./helpers";
import type { HomeData } from "./use-home-data";

// Creating, completing and reminding about actions.
export function useActionEntry(data: HomeData) {
  const {
    selectedPerson,
    healthActions,
    setHealthActions,
    setActionReminders,
    setAssistantToday,
    acceptingRecommendationKeys,
    setAcceptingRecommendationKeys,
    setError,
    loadActionReminders,
    refreshAssistantToday,
    refreshDueReminders,
  } = data;

  async function createHealthAction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const dueAtLocal = String(form.get("due_at") ?? "");
    const description = String(form.get("description") ?? "").trim();
    try {
      await api.createHealthAction(personId, {
        title: String(form.get("title") ?? "").trim(),
        description: description || null,
        due_at: dueAtLocal ? new Date(dueAtLocal).toISOString() : null,
      });
      formElement.reset();
      const actions = await api.healthActions(personId);
      setHealthActions(actions);
      setActionReminders(await loadActionReminders(personId, actions));
      await Promise.all([refreshAssistantToday(), refreshDueReminders()]);
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Action creation failed",
      );
    }
  }

  async function completeHealthAction(actionId: string) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    try {
      await api.completeHealthAction(personId, actionId);
      const actions = await api.healthActions(personId);
      setHealthActions(actions);
      setActionReminders(await loadActionReminders(personId, actions));
      await Promise.all([refreshAssistantToday(), refreshDueReminders()]);
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Action completion failed",
      );
    }
  }

  async function saveHealthActionReminder(
    event: FormEvent<HTMLFormElement>,
    actionId: string,
  ) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const form = new FormData(event.currentTarget);
    try {
      const reminder = await api.upsertHealthActionReminder(personId, actionId, {
        timezone_name: String(form.get("timezone_name") ?? "").trim(),
        local_time: String(form.get("local_time") ?? ""),
      });
      setActionReminders((current) => ({ ...current, [actionId]: reminder }));
      await refreshDueReminders();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Reminder schedule failed",
      );
    }
  }

  async function removeHealthActionReminder(actionId: string) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    try {
      await api.deleteHealthActionReminder(personId, actionId);
      setActionReminders((current) => ({ ...current, [actionId]: null }));
      await refreshDueReminders();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Reminder removal failed",
      );
    }
  }

  async function setEmailNotification(actionId: string, enabled: boolean) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    try {
      const reminder = await api.setHealthActionEmailNotification(
        personId,
        actionId,
        enabled,
      );
      setActionReminders((current) => ({ ...current, [actionId]: reminder }));
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Email reminder update failed",
      );
    }
  }

  async function acknowledgeReminder(actionId: string) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    try {
      const reminder = await api.acknowledgeHealthActionReminder(personId, actionId);
      setActionReminders((current) => ({ ...current, [actionId]: reminder }));
      await refreshDueReminders();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Reminder acknowledgement failed",
      );
    }
  }

  async function snoozeReminder(
    event: FormEvent<HTMLFormElement>,
    actionId: string,
  ) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const form = new FormData(event.currentTarget);
    const untilLocal = String(form.get("snooze_until") ?? "");
    if (!untilLocal) {
      setError("Choose a future time to snooze this reminder.");
      return;
    }
    try {
      const reminder = await api.snoozeHealthActionReminder(
        personId,
        actionId,
        new Date(untilLocal).toISOString(),
      );
      setActionReminders((current) => ({ ...current, [actionId]: reminder }));
      await refreshDueReminders();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Reminder snooze failed");
    }
  }

  async function acceptActionRecommendation(recommendation: ActionRecommendation) {
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const identityKey = recommendationIdentityKey(recommendation);
    const accepted = healthActions.some(
      (action) => acceptedActionIdentityKey(action) === identityKey,
    );
    if (accepted || acceptingRecommendationKeys.includes(identityKey)) {
      return;
    }
    setAcceptingRecommendationKeys((current) => [...current, identityKey]);
    try {
      await api.acceptActionRecommendation(personId, recommendation.recommendation_code, {
        rule_version: recommendation.rule_version,
        source_kind: recommendation.evidence.source_kind,
        source_id: recommendation.evidence.source_id,
        observation_id: recommendation.evidence.observation_id,
        report_id: recommendation.evidence.report_id,
        observed_at: recommendation.evidence.observed_at,
      });
      const [actions, today] = await Promise.all([
        api.healthActions(personId),
        api.assistantToday(personId),
      ]);
      setHealthActions(actions);
      setAssistantToday(today);
      setActionReminders(await loadActionReminders(personId, actions));
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Could not add recommendation to actions",
      );
    } finally {
      setAcceptingRecommendationKeys((current) =>
        current.filter((key) => key !== identityKey),
      );
    }
  }

  async function createHealthActionOutcome(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const personId = selectedPerson?.id;
    if (!personId) {
      return;
    }
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const actionId = String(form.get("action_id") ?? "");
    const observedAtLocal = String(form.get("observed_at") ?? "");
    if (!actionId) {
      return;
    }
    try {
      await api.createHealthActionOutcome(personId, actionId, {
        note: String(form.get("note") ?? "").trim(),
        observed_at: observedAtLocal
          ? new Date(observedAtLocal).toISOString()
          : new Date().toISOString(),
      });
      formElement.reset();
      await refreshAssistantToday();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Outcome entry failed",
      );
    }
  }

  return {
    createHealthAction,
    completeHealthAction,
    saveHealthActionReminder,
    removeHealthActionReminder,
    setEmailNotification,
    acknowledgeReminder,
    snoozeReminder,
    acceptActionRecommendation,
    createHealthActionOutcome,
  };
}

export type ActionEntry = ReturnType<typeof useActionEntry>;
