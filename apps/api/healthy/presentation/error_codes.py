"""Stable codes for the fixed error messages the API returns.

The code travels in a response header, so the response body stays exactly as it was.
"""

from __future__ import annotations

ERROR_CODE_HEADER = "X-Healthy-Error-Code"

ERROR_CODES: dict[str, str] = {
    "Action not found": "action_not_found",
    "At least one observation is required before confirmation.": "intake_observation_required",
    "Another report from the same file is active. Void it first.": "intake_active_report_exists",
    "A newer report from the same file is active. Void it before restoring this one.": (
        "report_restore_conflict"
    ),
    "A report date is required before confirmation.": "intake_date_required",
    "A report source is required before confirmation.": "intake_source_required",
    "A report source must contain visible characters.": "intake_source_blank",
    "Authentication required": "authentication_required",
    "CSRF validation failed": "csrf_failed",
    "Choose the original file for this failed report.": "intake_original_file_required",
    "Cross-site command rejected": "cross_site_rejected",
    "Current password is incorrect or changed": "current_password_incorrect",
    "Email reminders are unavailable": "email_reminder_unavailable",
    "Email reminders require an open action": "email_reminder_requires_open_action",
    "Every observation must have a value.": "intake_value_required",
    "Health report data violated system integrity rules.": "report_integrity",
    "Invalid credentials": "invalid_credentials",
    "Invalid reminder request": "invalid_reminder",
    "Invalid request": "invalid_request",
    "Metric not found": "metric_not_found",
    "New password must differ from current password": "password_unchanged",
    "Only PDF, JPEG, and PNG report files are supported.": "upload_type_unsupported",
    "Only a re-review in progress can be abandoned.": "intake_not_re_review",
    "Only failed report intakes can be retried.": "intake_not_failed",
    "Only pending report intakes can be confirmed.": "intake_not_pending_confirm",
    "Only pending report intakes can be edited.": "intake_not_pending_edit",
    "Only voided reports can be reviewed again.": "intake_not_voided",
    "Origin rejected": "origin_rejected",
    "Outcome not found": "outcome_not_found",
    "Person not found": "person_not_found",
    "Recommendation is no longer current": "recommendation_not_current",
    "Record not found": "record_not_found",
    "Reminder not found": "reminder_not_found",
    "Reminder schedules require an open action": "reminder_requires_open_action",
    "Report intake not found": "intake_not_found",
    "Report not found": "report_not_found",
    "Snooze time must be in the future": "snooze_in_past",
    "Symptom record not found": "symptom_not_found",
    "The canonical report could not be confirmed.": "intake_confirm_failed",
    "The file content does not match its declared type.": "upload_type_mismatch",
    "The intake review data is invalid.": "intake_review_invalid",
    "The original file is not kept. Upload the same file to review it again.": (
        "intake_file_not_kept"
    ),
    "The report file is larger than the 10 MB limit.": "upload_too_large",
    "The report intake could not be stored.": "intake_store_failed",
    "The report intake could not be updated.": "intake_update_failed",
    "The report retry could not be stored.": "intake_retry_failed",
    "The reviewed observations failed report validation.": "intake_validation_failed",
    "The Apple Health XML declares entities or outside files.": "apple_health_xml_unsafe",
    "The Apple Health XML has an oversized element.": "apple_health_element_too_large",
    "The Apple Health XML is damaged or incomplete.": "apple_health_xml_damaged",
    "The Apple Health XML is nested too deeply.": "apple_health_xml_too_deep",
    "The Apple Health data is larger than the 2 GB limit.": "apple_health_data_too_large",
    "The Apple Health file holds more measurements than one import can add.": (
        "apple_health_too_many_rows"
    ),
    "The Apple Health file is larger than the 500 MB limit.": "apple_health_file_too_large",
    "The file does not contain an Apple Health export.": "apple_health_not_found",
    "The zip file contains an unsafe file path.": "apple_health_zip_path",
    "The zip file holds too many files.": "apple_health_zip_too_many_files",
    "The zip file is damaged or encrypted.": "apple_health_zip_damaged",
    "The zip file unpacks to far more data than an export does.": "apple_health_zip_bomb",
    "Unable to create account": "account_not_created",
}


def error_code_headers(detail: object) -> dict[str, str]:
    code = ERROR_CODES.get(detail) if isinstance(detail, str) else None
    return {} if code is None else {ERROR_CODE_HEADER: code}
