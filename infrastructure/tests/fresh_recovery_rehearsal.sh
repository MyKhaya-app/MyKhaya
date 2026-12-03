#!/bin/bash
# check evaluates its conditions, so variables look unused.
# shellcheck disable=SC2034,SC2016
# Fresh-database recovery rehearsal, sourced by dev_secrets_rehearsal.sh (which
# provides check, must, says, deploy, cid, py, ready, $WORK and $REPO). It runs
# the manual procedure in docs/operations/backup-and-restore.md ("Fresh-database
# recovery") step by step against the real DEV stack in its disposable nested
# Docker daemon, once per configuration mode. Synthetic data only.
#
#   fresh_recovery <label> [VAR=value ...]   (the VAR words select the DEV mode)

RECOVERY_BACKUPS=/srv/recovery-backups

fresh_recovery() {
  local label=$1; shift
  local mode=("$@") pg ret head dup
  pg=$(cid postgres)
  sqlp() { docker exec -i "$pg" psql -v ON_ERROR_STOP=1 -U postgres -AtX "$@"; }
  counts() { # every public table and its row count (no row content)
    sqlp -d mykhaya -c "select table_name || '=' || (xpath('/row/c/text()', query_to_xml(format(
      'select count(*) as c from public.%I', table_name), false, true, '')))[1]::text
      from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by 1"
  }
  writes() { # cumulative insert/update/delete counters per table
    sleep 12 # backends flush pending statistics within 10 s of going idle
    sqlp -d mykhaya -c "select relname || '=' || (n_tup_ins + n_tup_upd + n_tup_del) from pg_stat_user_tables order by 1"
  }
  install -d -o deploy -g deploy -m 0700 "$RECOVERY_BACKUPS"

  echo "-- [$label] synthetic Home, legal evidence and a pending outbox event"
  py api >"$WORK/out" 2>&1 <<'PY'
import asyncio
from datetime import date
from sqlalchemy import select
from mykhaya.db import SessionFactory
from mykhaya.managed_demo_homes import ManagedDemoService
from mykhaya.models import ManagedDemoType
async def main():
    async with SessionFactory() as db:
        if await ManagedDemoService.get(db, "recovery-rehearsal") is None:
            await ManagedDemoService.create(db, fixture_key="recovery-rehearsal", display_name="Rehearsal Family",
                fixture_type=ManagedDemoType.ultimate_demo, email="recovery.rehearsal@example.invalid",
                password="synthetic-recovery-password-0001", created_by=None, reference_date=date(2026, 12, 1))
            await db.commit()
    print("HOME_OK")
asyncio.run(main())
PY
  must "[$label] synthetic Home provisioned" 'says HOME_OK'
  docker exec "$(cid api)" sh -c 'mkdir -p /data/legal-evidence/vehicle-reports &&
    head -c 4096 /dev/urandom >/data/legal-evidence/recovery-evidence.pdf &&
    head -c 2048 /dev/urandom >/data/legal-evidence/vehicle-reports/vehicle-report-recovery.pdf'
  local evidence_sum
  evidence_sum=$(docker exec "$(cid api)" sh -c 'cd /data/legal-evidence && sha256sum recovery-evidence.pdf vehicle-reports/vehicle-report-recovery.pdf')
  # Due tomorrow, so the running worker cannot process it before quiescence.
  sqlp -d mykhaya -c "delete from outbox_events where topic = 'rehearsal.synthetic';
    insert into outbox_events (id, created_at, topic, payload, available_at, attempts)
    values (gen_random_uuid(), now(), 'rehearsal.synthetic', '{}', now() + interval '1 day', 0)" >/dev/null

  echo "-- [$label] 1. maintenance, writer quiescence and the recovery boundary"
  sqlp -d mykhaya -c "insert into platform_settings (id, key, value, created_at, updated_at)
    values (gen_random_uuid(), 'maintenance_mode', '{\"value\": true}', now(), now())
    on conflict (key) do update set value = excluded.value" >/dev/null
  docker stop -t 60 "$(cid worker)" "$(cid scheduler)" >/dev/null
  check "[$label] worker and scheduler stopped, PostgreSQL still running" \
    '[ -z "$(cid worker)" ] && [ -z "$(cid scheduler)" ] && [ -n "$(cid postgres)" ]'
  check "[$label] the API answers health checks during maintenance" 'ready'
  counts >"$WORK/counts-boundary"
  writes >"$WORK/writes-before"
  head=$(sqlp -d mykhaya -c "select version_num from alembic_version")
  deploy env MYKHAYA_BACKUP_DIR=$RECOVERY_BACKUPS sh infrastructure/scripts/backup.sh
  must "[$label] boundary backup written" 'says ".sql.gz.age"'
  local manifest db files
  manifest=$(find "$RECOVERY_BACKUPS" -maxdepth 1 -name 'mykhaya-*.manifest' | sort | tail -n 1)
  db="$RECOVERY_BACKUPS/$(sed -n 's/^database=//p' "$manifest")"
  files="$RECOVERY_BACKUPS/$(sed -n 's/^files=//p' "$manifest")"
  check "[$label] manifest: both checksums match and legal-evidence is covered" \
    '[ "$(sha256sum "$db" | cut -d" " -f1)" = "$(sed -n "s/^database_sha256=//p" "$manifest")" ] &&
     [ "$(sha256sum "$files" | cut -d" " -f1)" = "$(sed -n "s/^files_sha256=//p" "$manifest")" ] &&
     grep -qx "file_stores=avatars support-attachments vehicle-photos meal-images legal-evidence" "$manifest" &&
     [ "$(head -c 21 "$db")" = age-encryption.org/v1 ] && [ "$(head -c 21 "$files")" = age-encryption.org/v1 ]'
  writes >"$WORK/writes-after"
  diff "$WORK/writes-before" "$WORK/writes-after" | grep '^>' | cut -d= -f1 | sed 's/^> //' >"$WORK/written"
  check "[$label] recovery boundary: nothing but backup_runs was written while the backup ran" \
    '[ "$(cat "$WORK/written")" = backup_runs ]'

  echo "-- [$label] 2. a failed deployment leaves a newer, populated schema"
  local pending
  pending=$(sqlp -d mykhaya -c "select id from outbox_events where topic = 'rehearsal.synthetic'")
  sqlp -d mykhaya -c "create table rehearsal_newer (id uuid primary key, user_id uuid references users (id));
    update alembic_version set version_num = '9999_rehearsal_newer';
    update outbox_events set processed_at = now() where id = '$pending';
    insert into outbox_events (id, created_at, topic, payload, available_at, processed_at, attempts)
    values (gen_random_uuid(), now(), 'rehearsal.after-boundary', '{}', now(), now(), 1)" >/dev/null
  docker exec "$(cid api)" sh -c 'head -c 512 /dev/urandom >/data/legal-evidence/after-boundary.pdf'
  cp "$WORK/identity.txt" /home/deploy/identity.txt && chown deploy /home/deploy/identity.txt
  deploy env MYKHAYA_BACKUP_AGE_IDENTITY=/home/deploy/identity.txt sh infrastructure/scripts/restore.sh "$db"
  check "[$label] an in-place restore over the newer schema is refused, nothing changed" \
    'says "Refusing to restore over a populated database at revision '\''9999_rehearsal_newer'\''" && says "Nothing was changed" &&
     [ "$(sqlp -d mykhaya -c "select version_num from alembic_version")" = 9999_rehearsal_newer ]'

  echo "-- [$label] 3. stop the application tier, keep PostgreSQL"
  local s
  for s in caddy web api; do [ -z "$(cid $s)" ] || docker stop -t 60 "$(cid $s)" >/dev/null; done
  check "[$label] caddy, web, api, worker and scheduler stopped" \
    '[ -z "$(cid caddy)$(cid web)$(cid api)$(cid worker)$(cid scheduler)" ] && [ -n "$(cid postgres)" ]'
  check "[$label] no client is connected to the database" \
    '[ "$(sqlp -d postgres -c "select count(*) from pg_stat_activity where datname = '\''mykhaya'\''")" = 0 ]'
  check "[$label] free space exceeds the database size" \
    '[ "$(docker exec "$pg" df -Pk /var/lib/postgresql/data | awk "NR == 2 { print \$4 }")" -gt \
       "$(sqlp -d postgres -c "select pg_database_size('\''mykhaya'\'') / 1024")" ]'

  echo "-- [$label] 4. keep the failed database, create a fresh one"
  ret="mykhaya_failed_$(date -u +%Y%m%dT%H%M%SZ | tr '[:upper:]' '[:lower:]')"
  local original
  original=$(sqlp -d postgres -c "select pg_get_userbyid(datdba) || ' ' || pg_encoding_to_char(encoding) || ' ' ||
    datcollate || ' ' || datctype || ' ' || datacl::text from pg_database where datname = 'mykhaya'")
  dup=mykhaya_failed_rehearsal_existing
  sqlp -d postgres -c "create database $dup" >/dev/null
  sqlp -d postgres -c "alter database mykhaya rename to $dup" >"$WORK/out" 2>&1
  check "[$label] an existing retained name is never overwritten" \
    'says "already exists" && [ "$(sqlp -d postgres -c "select count(*) from pg_database where datname = '\''mykhaya'\''")" = 1 ]'
  sqlp -d postgres -c "drop database $dup" >/dev/null
  check "[$label] the retained name is unused" \
    '[ "$(sqlp -d postgres -c "select count(*) from pg_database where datname = '\''$ret'\''")" = 0 ]'
  sqlp -d postgres >"$WORK/out" 2>&1 <<SQL
ALTER DATABASE mykhaya RENAME TO $ret;
ALTER DATABASE $ret WITH ALLOW_CONNECTIONS false;
REVOKE ALL ON DATABASE $ret FROM PUBLIC, mykhaya_app, mykhaya_migrator;
CREATE DATABASE mykhaya OWNER mykhaya_migrator;
GRANT CONNECT ON DATABASE mykhaya TO mykhaya_app;
SQL
  must "[$label] failed database retained and a fresh one created" '! says ERROR'
  sqlp -d mykhaya >"$WORK/out" 2>&1 <<'SQL'
GRANT USAGE ON SCHEMA public TO mykhaya_app;
ALTER DEFAULT PRIVILEGES FOR ROLE mykhaya_migrator IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO mykhaya_app;
ALTER DEFAULT PRIVILEGES FOR ROLE mykhaya_migrator IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO mykhaya_app;
SQL
  check "[$label] the fresh database has the original owner, encoding, locale and grants" \
    '! says ERROR && [ "$(sqlp -d postgres -c "select pg_get_userbyid(datdba) || '\'' '\'' || pg_encoding_to_char(encoding) || '\'' '\'' ||
      datcollate || '\'' '\'' || datctype || '\'' '\'' || datacl::text from pg_database where datname = '\''mykhaya'\''")" = "$original" ]'
  docker exec "$pg" psql -U mykhaya_app -d "$ret" -c "select 1" >"$WORK/out" 2>&1
  check "[$label] the application role cannot connect to the retained database" '! says "(1 row)"'

  echo "-- [$label] 5. restore database and files"
  deploy env MYKHAYA_BACKUP_AGE_IDENTITY=/home/deploy/identity.txt sh infrastructure/scripts/restore.sh "$db"
  must "[$label] restore into the fresh database verifies ownership and grants" \
    'says "target: empty" && says "Restored; ownership and grants verified."'
  check "[$label] restored revision is the boundary revision" \
    '[ "$(sqlp -d mykhaya -c "select version_num from alembic_version")" = "$head" ]'
  deploy env MYKHAYA_BACKUP_AGE_IDENTITY=/home/deploy/identity.txt sh infrastructure/scripts/restore-files.sh "$files"
  must "[$label] file stores restored, legal-evidence included" 'says "File stores restored:" && says legal-evidence'
  counts >"$WORK/counts-restored"
  check "[$label] every table holds exactly its boundary row count" 'diff -q "$WORK/counts-boundary" "$WORK/counts-restored" >/dev/null'

  echo "-- [$label] 6. notification reconciliation before any worker starts"
  sqlp -d postgres -c "alter database $ret with allow_connections true" >/dev/null
  sqlp -d mykhaya -c "select 'outbox ' || id from outbox_events where processed_at is null
    union all select 'delivery ' || id from notification_deliveries where status = 'queued'" | sort >"$WORK/pending"
  sqlp -d "$ret" -c "select 'outbox ' || id from outbox_events where processed_at is not null
    union all select 'delivery ' || id from notification_deliveries where status <> 'queued'" | sort >"$WORK/handled"
  sqlp -d "$ret" -c "select 'outbox ' || id from outbox_events where processed_at is not null
    union all select 'delivery ' || id from notification_deliveries where status <> 'queued'" | sort >"$WORK/handled-all"
  sqlp -d mykhaya -c "select 'outbox ' || id from outbox_events union all select 'delivery ' || id from notification_deliveries" | sort >"$WORK/restored-all"
  comm -12 "$WORK/pending" "$WORK/handled" >"$WORK/ambiguous"
  comm -23 "$WORK/handled-all" "$WORK/restored-all" >"$WORK/after-boundary"
  check "[$label] the event handled after the boundary is reported as ambiguous" '[ "$(cat "$WORK/ambiguous")" = "outbox $pending" ]'
  check "[$label] work created and handled after the boundary is reported" '[ "$(wc -l <"$WORK/after-boundary")" = 1 ]'
  # Reviewed resolution: carry the retained processed_at over for exactly the
  # reviewed outbox ids; nothing is replayed or marked in bulk.
  sed -n 's/^outbox //p' "$WORK/ambiguous" >"$WORK/reviewed"
  sqlp -d "$ret" -c "select id || ',' || processed_at from outbox_events where id in ($(sed "s/.*/'&'/" "$WORK/reviewed" | paste -sd,))" >"$WORK/resolution.csv"
  sqlp -d mykhaya -c "create temp table reviewed (id uuid, processed_at timestamptz);
    copy reviewed from stdin with (format csv);
    update outbox_events o set processed_at = r.processed_at from reviewed r where o.id = r.id and o.processed_at is null" \
    <"$WORK/resolution.csv" >"$WORK/out" 2>&1
  check "[$label] only the reviewed event is marked processed" 'says "UPDATE 1"'
  sqlp -d postgres -c "alter database $ret with allow_connections false" >/dev/null
  check "[$label] the retained database keeps the failed state and refuses connections again" \
    '[ "$(sqlp -d postgres -c "select datallowconn from pg_database where datname = '\''$ret'\''")" = f ]'

  echo "-- [$label] 7. start the recovery revision (maintenance still on), verify, open"
  deploy env "${mode[@]}" sh infrastructure/scripts/dev-deploy.sh up
  must "[$label] the application starts on the restored database" 'says "Development deployment succeeded" && ready'
  check "[$label] maintenance mode came back with the restored database" \
    '[ "$(sqlp -d mykhaya -c "select value::text from platform_settings where key = '\''maintenance_mode'\''")" = "{\"value\": true}" ]'
  check "[$label] legal-evidence files and vehicle-report PDFs match their pre-failure checksums" \
    '[ "$(docker exec "$(cid api)" sh -c "cd /data/legal-evidence && sha256sum recovery-evidence.pdf vehicle-reports/vehicle-report-recovery.pdf")" = "$evidence_sum" ]'
  check "[$label] a file written after the boundary is left in place, never deleted" \
    'docker exec "$(cid api)" test -f /data/legal-evidence/after-boundary.pdf'
  py api >"$WORK/out" 2>&1 <<'PY'
import asyncio, os
from sqlalchemy import text
from mykhaya.db import SessionFactory
async def main():
    async with SessionFactory() as db:
        rows = (await db.execute(text(
            "select 'avatars', avatar_key from users where avatar_key is not null "
            "union all select 'meal-images', image_key from meals where image_key is not null "
            "union all select 'vehicle-photos', photo_key from vehicles where photo_key is not null"))).all()
    missing = [k for store, k in rows if not os.path.exists(f"/data/{store}/{k}")]
    print(f"REFS total={len(rows)} missing={len(missing)}")
asyncio.run(main())
PY
  check "[$label] every stored-file reference resolves" 'says "missing=0" && ! says "total=0 "'
  sqlp -d mykhaya -c "update platform_settings set value = '{\"value\": false}' where key = 'maintenance_mode'" >/dev/null
  check "[$label] the retained database is still present for salvage" \
    '[ "$(sqlp -d postgres -c "select count(*) from pg_database where datname = '\''$ret'\''")" = 1 ]'
  rm -f /home/deploy/identity.txt
}
