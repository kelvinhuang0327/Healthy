SHELL := /bin/bash

SQLITE_DATABASE_PATH ?= $(CURDIR)/.healthy-test.db
DATABASE_URL ?= sqlite+pysqlite:///$(SQLITE_DATABASE_PATH)
TEST_ENV := TZ=UTC HEALTHY_ENV=test HEALTHY_DATABASE_URL=$(DATABASE_URL) HEALTHY_COOKIE_SECURE=false HEALTHY_ALLOWED_ORIGINS=http://127.0.0.1:3000
SQLITE_TEST_DATABASE_URL := sqlite+pysqlite:///$(SQLITE_DATABASE_PATH)
LEGACY_POSTGRES_TEST_ENV := TZ=UTC HEALTHY_ENV=test HEALTHY_DATABASE_URL=$(SQLITE_TEST_DATABASE_URL) HEALTHY_COOKIE_SECURE=false HEALTHY_ALLOWED_ORIGINS=http://127.0.0.1:3000
NPM_ENV := npm_config_cache=$(CURDIR)/.npm-cache
NODE_VERSION := 24.18.0
HEALTHY_PLAYWRIGHT_BROWSERS_PATH ?= .playwright
LOCAL_DATA_DIR ?= $(HOME)/.healthy
LOCAL_DATABASE_PATH ?= $(LOCAL_DATA_DIR)/healthy.db
LOCAL_DATABASE_URL ?= sqlite+pysqlite:///$(LOCAL_DATABASE_PATH)
LOCAL_ENV := HEALTHY_ENV=development HEALTHY_DATABASE_URL=$(LOCAL_DATABASE_URL) HEALTHY_COOKIE_SECURE=false HEALTHY_ALLOWED_ORIGINS=http://127.0.0.1:3000
LOCAL_BACKUP_DIR ?= $(LOCAL_DATA_DIR)/backups

.PHONY: help node-check install local local-db-up backup inspect-backup restore retire-plaintext-backups rewrap-backup db-up db-down db-reset migrate migration-cycle openapi-check api-test api-format api-lint api-typecheck web-typecheck web-lint web-build browser-test legacy-postgres-test focused test

help:
	@printf '%s\n' 'make install                       Install Python, Node, and Playwright dependencies.' 'make local                         Start Healthy on this machine only.' 'make backup                        Save a dual-wrapped encrypted backup (stop Healthy first).' 'make inspect-backup BACKUP=/path/file  Read-only check of backup encryption/permissions.' 'make restore BACKUP=/path/file    Validate and confirm a local restore (stop Healthy first).' 'make test                          Run the full verification suite (migration, lint, typecheck, API, OpenAPI, web, browser).' 'make focused                       Run API tests, OpenAPI check, web typecheck, and browser tests.' 'See README.md for data locations, backup/restore details, and known limitations.'

node-check:
	@node -e 'if (process.versions.node !== "$(NODE_VERSION)") { console.error("Expected Node $(NODE_VERSION), received " + process.versions.node); process.exit(1) }'

install: node-check
	uv sync --all-groups --frozen
	$(NPM_ENV) npm ci
	PLAYWRIGHT_BROWSERS_PATH=.playwright npx playwright install chromium

local: node-check local-db-up
	$(LOCAL_ENV) HEALTHY_API_ORIGIN=http://127.0.0.1:8000 uv run python scripts/run_local.py

local-db-up:
	$(LOCAL_ENV) uv run --directory apps/api python -m healthy.local_data prepare --directory "$(LOCAL_DATA_DIR)"
	$(LOCAL_ENV) uv run python -m alembic -c migrations/alembic.ini upgrade head

backup:
	$(LOCAL_ENV) HEALTHY_BACKUP_DIR="$(LOCAL_BACKUP_DIR)" uv run --directory apps/api python -m healthy.local_data backup

inspect-backup:
	@test -n "$(BACKUP)" || { echo 'Set BACKUP=/path/to/healthy-backup.sqlite3.enc'; exit 2; }
	uv run --directory apps/api python -m healthy.local_data inspect-backup --file "$(BACKUP)"

restore:
	@test -n "$(BACKUP)" || { echo 'Set BACKUP=/path/to/healthy-backup.sqlite3.enc'; exit 2; }
	$(LOCAL_ENV) HEALTHY_BACKUP_DIR="$(LOCAL_BACKUP_DIR)" uv run --directory apps/api python -m healthy.local_data restore --file "$(BACKUP)"

retire-plaintext-backups:
	$(LOCAL_ENV) HEALTHY_BACKUP_DIR="$(LOCAL_BACKUP_DIR)" uv run --directory apps/api python -m healthy.local_data retire-plaintext-backups

rewrap-backup:
	@test -n "$(BACKUP)" || { echo 'Set BACKUP=/path/to/healthy-backup.sqlite3.enc'; exit 2; }
	uv run --directory apps/api python -m healthy.local_data rewrap-backup --file "$(BACKUP)"

db-up:
	$(MAKE) migrate

db-down:
	$(MAKE) db-reset

db-reset:
	rm -f -- "$(SQLITE_DATABASE_PATH)" "$(SQLITE_DATABASE_PATH)-shm" "$(SQLITE_DATABASE_PATH)-wal"

migrate:
	$(TEST_ENV) uv run alembic -c migrations/alembic.ini upgrade head

migration-cycle: db-reset
	$(TEST_ENV) uv run alembic -c migrations/alembic.ini upgrade head
	$(TEST_ENV) uv run alembic -c migrations/alembic.ini downgrade base
	$(TEST_ENV) uv run alembic -c migrations/alembic.ini upgrade head
	$(TEST_ENV) uv run alembic -c migrations/alembic.ini upgrade head

openapi-check:
	$(TEST_ENV) uv run python scripts/check_openapi.py

api-test:
	$(TEST_ENV) uv run --extra report-ocr --extra legacy-postgres pytest tests/api

api-format:
	uv run ruff format apps/api tests/api scripts migrations
	uv run ruff check --fix apps/api tests/api scripts migrations

api-lint:
	uv run ruff format --check apps/api tests/api scripts migrations
	uv run ruff check apps/api tests/api scripts migrations

api-typecheck:
	uv run mypy apps/api

web-typecheck:
	$(NPM_ENV) npm run web:typecheck

web-lint:
	$(NPM_ENV) npm run web:lint

web-build:
	$(NPM_ENV) npm run web:build

browser-test: db-reset migrate web-build
	@test -n "$(HEALTHY_TEST_FIXTURE_DIR)" || { echo "Set HEALTHY_TEST_FIXTURE_DIR to a disposable scratch directory"; exit 2; }
	@test -n "$(HEALTHY_TEST_RETRY_MODEL_SOURCE)" || { echo "Set HEALTHY_TEST_RETRY_MODEL_SOURCE to the installed OCR tessdata directory"; exit 2; }
	uv run --extra report-ocr --extra legacy-postgres python -B scripts/generate_ci_test_pdfs.py --output-dir "$(HEALTHY_TEST_FIXTURE_DIR)" --tessdata-source "$(HEALTHY_TEST_RETRY_MODEL_SOURCE)"
	$(TEST_ENV) $(NPM_ENV) PLAYWRIGHT_BROWSERS_PATH="$(HEALTHY_PLAYWRIGHT_BROWSERS_PATH)" HEALTHY_PLAYWRIGHT_OUTPUT_DIR="$(HEALTHY_TEST_FIXTURE_DIR)/playwright-normal" HEALTHY_REQUIRE_CI_OCR_FIXTURES=true HEALTHY_OCR_TESSDATA_DIR="$(HEALTHY_TEST_RETRY_MODEL_SOURCE)" HEALTHY_TEST_SUPPLEMENT_PDF_PATH="$(HEALTHY_TEST_FIXTURE_DIR)/cross-page-supplement.pdf" HEALTHY_TEST_SCANNED_PDF_PATH="$(HEALTHY_TEST_FIXTURE_DIR)/scanned.pdf" HEALTHY_TEST_MIXED_PDF_PATH="$(HEALTHY_TEST_FIXTURE_DIR)/mixed.pdf" HEALTHY_TEST_FALLBACK_PDF_PATH="$(HEALTHY_TEST_FIXTURE_DIR)/fallback.pdf" npm run test:browser -- --grep-invert "retry UI restores the failed ID|after real service restart"
	$(TEST_ENV) $(NPM_ENV) PLAYWRIGHT_BROWSERS_PATH="$(HEALTHY_PLAYWRIGHT_BROWSERS_PATH)" HEALTHY_PLAYWRIGHT_OUTPUT_DIR="$(HEALTHY_TEST_FIXTURE_DIR)/playwright-retry" HEALTHY_REQUIRE_CI_OCR_FIXTURES=true HEALTHY_OCR_TESSDATA_DIR="$(HEALTHY_TEST_FIXTURE_DIR)/retry-tessdata" HEALTHY_TEST_SCANNED_PDF_PATH="$(HEALTHY_TEST_FIXTURE_DIR)/scanned.pdf" HEALTHY_TEST_WRONG_RETRY_PDF_PATH="$(HEALTHY_TEST_FIXTURE_DIR)/wrong-retry.pdf" HEALTHY_TEST_RETRY_MODEL_SOURCE="$(HEALTHY_TEST_RETRY_MODEL_SOURCE)" HEALTHY_TEST_RETRY_STATE_PATH="$(HEALTHY_TEST_FIXTURE_DIR)/retry-handoff.json" npm run test:browser -- tests/browser/report_intake_retry.spec.ts --grep "retry UI restores the failed ID"
	@test -s "$(HEALTHY_TEST_FIXTURE_DIR)/retry-handoff.json" || { echo "Retry browser test did not create its synthetic handoff"; exit 1; }
	$(TEST_ENV) $(NPM_ENV) PLAYWRIGHT_BROWSERS_PATH="$(HEALTHY_PLAYWRIGHT_BROWSERS_PATH)" HEALTHY_PLAYWRIGHT_OUTPUT_DIR="$(HEALTHY_TEST_FIXTURE_DIR)/playwright-restart" HEALTHY_REQUIRE_CI_OCR_FIXTURES=true HEALTHY_OCR_TESSDATA_DIR="$(HEALTHY_TEST_FIXTURE_DIR)/retry-tessdata" HEALTHY_TEST_RETRY_STATE_PATH="$(HEALTHY_TEST_FIXTURE_DIR)/retry-handoff.json" npm run test:browser -- tests/browser/report_intake_retry.spec.ts --grep "after real service restart"

legacy-postgres-test:
	@test -n "$(LEGACY_POSTGRES_DATABASE_URL)" || { echo "Set LEGACY_POSTGRES_DATABASE_URL to a synthetic postgresql+psycopg URL"; exit 2; }
	$(LEGACY_POSTGRES_TEST_ENV) HEALTHY_RUN_LEGACY_POSTGRES_TESTS=true HEALTHY_LEGACY_POSTGRES_DATABASE_URL="$(LEGACY_POSTGRES_DATABASE_URL)" uv run --extra legacy-postgres pytest -m legacy_postgres tests/api/test_legacy_metric_export.py tests/api/test_legacy_metric_bridge_rehearsal.py tests/api/test_legacy_metric_migration.py

focused: api-test openapi-check web-typecheck browser-test

test: node-check migration-cycle api-lint api-typecheck api-test openapi-check web-typecheck web-lint web-build browser-test
