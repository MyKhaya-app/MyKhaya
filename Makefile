.PHONY: init up down logs build backend-rebuild migrate test test-clean lint typecheck format seed reset prod backup restore generate-client version-check compose-check caddy-check web-check release-check security-check dev-preflight dev-up dev-down dev-logs dev-health dev-update prod-install prod-update prod-health prod-logs prod-config prod-backup prod-restore prod-restore-files restore-files
# Local developer workstation only (see docs/operations/local-development.md — the
# separate persistent dev-server workflow below never touches compose.override.yml).
# Ensures a fresh clone gets both files `docker compose`/`make up` need without any
# manual copy step beyond what's already documented.
init:
	@sh infrastructure/scripts/dev-host-guard.sh $@
	@test -f .env || cp .env.example .env
	@test -f compose.override.yml || cp compose.override.yml.example compose.override.yml
	docker compose build
up:
	@sh infrastructure/scripts/dev-host-guard.sh $@
	@test -f .env || cp .env.example .env
	@test -f compose.override.yml || cp compose.override.yml.example compose.override.yml
	docker compose up --build -d
down:
	@sh infrastructure/scripts/dev-host-guard.sh $@
	docker compose down
logs:
	docker compose logs -f --tail=200
build:
	docker compose build
backend-rebuild:
	@sh infrastructure/scripts/dev-host-guard.sh $@
	docker compose build api worker scheduler migrate
	docker compose up -d --no-deps api worker scheduler
migrate:
	@sh infrastructure/scripts/dev-host-guard.sh $@
	docker compose run --rm migrate
test:
	pnpm test
	sh infrastructure/scripts/run-tests.sh
# Tears down the disposable test stack only (compose.test.yml's own Compose
# project, "mykhaya-test") — never the persistent dev stack. Safe to run any
# time, e.g. if a previous `make test`/`make lint` was interrupted and left
# postgres-test/redis-test containers behind. Structurally cannot touch the
# "mykhaya" project's postgres_data/redis_data/caddy_data/avatar_data volumes,
# since they live in a different Compose project entirely.
test-clean:
	docker compose -f compose.yml -f compose.test.yml --profile tools down -v --remove-orphans
lint:
	pnpm lint
	sh infrastructure/scripts/run-tests.sh ruff check mykhaya tests
	sh infrastructure/scripts/run-tests.sh ruff format --check mykhaya tests
typecheck:
	pnpm typecheck
	sh infrastructure/scripts/run-tests.sh mypy mykhaya
format:
	pnpm format
	sh infrastructure/scripts/run-tests.sh ruff format mykhaya tests
seed:
	docker compose exec api python -m mykhaya.seed
reset:
	@sh infrastructure/scripts/dev-host-guard.sh $@
	@test -f .env || cp .env.example .env
	@test -f compose.override.yml || cp compose.override.yml.example compose.override.yml
	docker compose down -v
	docker compose up --build -d
prod:
	MYKHAYA_PRODUCTION=1 sh infrastructure/scripts/prod-install.sh
prod-install:
	MYKHAYA_PRODUCTION=1 sh infrastructure/scripts/prod-install.sh
prod-update:
	@test -n "$(RELEASE)" || (echo "Use make prod-update RELEASE=vX.Y.Z" && exit 1)
	MYKHAYA_PRODUCTION=1 MYKHAYA_RELEASE_TAG="$(RELEASE)" sh infrastructure/scripts/prod-deploy.sh update
prod-health:
	MYKHAYA_PRODUCTION=1 sh infrastructure/scripts/prod-health.sh
prod-logs:
	MYKHAYA_PRODUCTION=1 sh infrastructure/scripts/prod-logs.sh
prod-config:
	MYKHAYA_PRODUCTION=1 sh infrastructure/scripts/prod-deploy.sh validate
prod-backup:
	MYKHAYA_PRODUCTION=1 sh infrastructure/scripts/backup.sh
prod-restore:
	@test -n "$(FILE)" || (echo "Use make prod-restore FILE=/absolute/path/backup.sql.gz.age (MYKHAYA_BACKUP_AGE_IDENTITY=offline identity)" && exit 1)
	MYKHAYA_PRODUCTION=1 sh infrastructure/scripts/restore.sh "$(FILE)"
prod-restore-files:
	@test -n "$(FILE)" || (echo "Use make prod-restore-files FILE=/absolute/path/backup-files.tar.gz.age (MYKHAYA_BACKUP_AGE_IDENTITY=offline identity)" && exit 1)
	MYKHAYA_PRODUCTION=1 sh infrastructure/scripts/restore-files.sh "$(FILE)"
backup:
	sh infrastructure/scripts/backup.sh
restore:
	@test -n "$(FILE)" || (echo "Use make restore FILE=/absolute/path/backup.sql.gz.age (MYKHAYA_BACKUP_AGE_IDENTITY=offline identity)" && exit 1)
	sh infrastructure/scripts/restore.sh "$(FILE)"
restore-files:
	@test -n "$(FILE)" || (echo "Use make restore-files FILE=/absolute/path/backup-files.tar.gz.age (MYKHAYA_BACKUP_AGE_IDENTITY=offline identity)" && exit 1)
	sh infrastructure/scripts/restore-files.sh "$(FILE)"
generate-client:
	docker compose exec api python -c "import json; from mykhaya.main import app; print(json.dumps(app.openapi()))" > apps/api/openapi.json
version-check:
	python infrastructure/scripts/validate_version.py
	python -m unittest discover -s infrastructure/tests -v
compose-check:
	docker compose config --quiet
	docker compose -f compose.yml -f compose.dev.yml config --quiet
	docker compose -f compose.yml -f compose.production.yml config --quiet
	docker compose config --format json | python3 infrastructure/scripts/check_caddy_port_published.py "local dev"
	docker compose -f compose.yml -f compose.dev.yml config --format json | python3 infrastructure/scripts/check_caddy_port_published.py "persistent dev server"
	docker compose -f compose.yml -f compose.production.yml config --format json | python3 infrastructure/scripts/check_caddy_port_published.py "production"
	docker compose config --format json | python3 infrastructure/scripts/check_trusted_proxy_cidrs_narrow.py "local dev"
	docker compose -f compose.yml -f compose.dev.yml config --format json | python3 infrastructure/scripts/check_trusted_proxy_cidrs_narrow.py "persistent dev server"
caddy-check:
	docker run --rm \
		-e MYKHAYA_DEV_PROXY_TRUSTED_CIDRS=100.64.0.0/10 \
		-v "$(CURDIR)/infrastructure/caddy/Caddyfile.dev:/etc/caddy/Caddyfile:ro" \
		caddy:2.10.0-alpine caddy validate --config /etc/caddy/Caddyfile
	docker run --rm \
		-e MYKHAYA_CADDY_TRUSTED_PROXY_CIDRS=100.64.0.0/10 \
		-v "$(CURDIR)/infrastructure/caddy/Caddyfile.production:/etc/caddy/Caddyfile:ro" \
		caddy:2.10.0-alpine caddy validate --config /etc/caddy/Caddyfile
web-check:
	docker build --target check -f apps/web/Dockerfile .
# The single canonical pre-release command: everything the `quality` GitHub
# Actions workflow checks that can meaningfully run outside CI's own runner
# (image builds/pushes and Gitleaks are the two things this deliberately
# doesn't reproduce — run those exactly as CI does separately; see
# docs/operations/release-process.md). Added after a release candidate was
# reported green without ever running `validate_version.py`, which then
# failed immediately in CI.
release-check: version-check compose-check caddy-check
	docker compose run --rm migrate alembic heads
	$(MAKE) lint
	$(MAKE) typecheck
	$(MAKE) test
	$(MAKE) web-check

# Docker/network-heavy scanners, deliberately kept out of release-check so
# every-commit local runs stay fast — but promoting dev to main requires both
# `make release-check` and `make security-check` to have passed; see
# docs/operations/release-process.md. Mirrors the parallel jobs in
# .github/workflows/security.yml one-for-one, same images/flags/versions.
security-check:
	docker run --rm -v "$(CURDIR):/repo" zricethezav/gitleaks:v8.28.0 detect --source=/repo --no-banner
	docker run --rm -v "$(CURDIR)/apps/api:/src" -w /src python:3.13.18-slim-bookworm sh -c "python -m pip install --upgrade pip && pip install . pip-audit && pip-audit"
	docker run --rm -v "$(CURDIR):/src" aquasec/trivy:0.64.1 fs --exit-code 1 --severity HIGH,CRITICAL --scanners vuln,misconfig /src
	docker run --rm -v "$(CURDIR):/src" semgrep/semgrep:1.172.0 semgrep scan --config p/owasp-top-ten --timeout 20 --error /src/apps
	docker run --rm -v "$(CURDIR):/src" bridgecrew/checkov:3.2.451 -d /src --framework dockerfile github_actions --quiet
	docker run --rm -v "$(CURDIR):/src" anchore/syft:v1.30.0 dir:/src -o cyclonedx-json=/src/mykhaya-sbom.cdx.json
	docker build -f apps/api/Dockerfile --target runtime -t mykhaya-api:scan .
	docker build -f apps/web/Dockerfile -t mykhaya-web:scan .
	for image in mykhaya-api:scan mykhaya-web:scan; do \
		docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:0.64.1 image --scanners vuln --severity HIGH,CRITICAL --format table "$$image" && \
		docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:0.64.1 image --scanners vuln --exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed "$$image" || exit 1; \
	done

dev-preflight:
	sh infrastructure/scripts/dev-deploy.sh preflight

dev-up:
	sh infrastructure/scripts/dev-deploy.sh up

dev-down:
	sh infrastructure/scripts/dev-deploy.sh down

dev-logs:
	sh infrastructure/scripts/dev-deploy.sh logs

dev-health:
	sh infrastructure/scripts/dev-deploy.sh health

dev-update:
	sh infrastructure/scripts/update-dev.sh
