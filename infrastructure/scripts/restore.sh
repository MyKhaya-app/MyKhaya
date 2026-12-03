#!/bin/sh
# Restore a PostgreSQL backup made by backup.sh. See
# docs/operations/backup-and-restore.md — always restore into an isolated
# stack first and complete the documented restore test.
#
#   restore.sh /absolute/path/mykhaya-<stamp>.sql.gz.age   (encrypted, current)
#   restore.sh /absolute/path/mykhaya-<stamp>.sql.gz       (legacy plaintext)
#
# Encrypted backups need the offline age identity, supplied only for the
# duration of the restore:
#   MYKHAYA_BACKUP_AGE_IDENTITY=/path/to/offline/identity.txt
# The identity is read by `age -d` directly; it is never copied, logged or
# written next to the backups.
set -eu
. "$(dirname "$0")/backup-config-mode.sh"
test "$#" -eq 1 || { echo "Usage: restore.sh /absolute/path/backup.sql.gz[.age]" >&2; exit 2; }
source_file="$1"
case "$source_file" in /*) ;; *) echo "Use an absolute backup path" >&2; exit 2;; esac
test -f "$source_file" || { echo "Backup does not exist" >&2; exit 2; }

# Objects keep the ownership and grants recorded in the backup, so the migration
# role can manage the restored schema. That needs the roles init-db.sh creates
# in every MyKhaya database; check before anything is changed.
database_query() { stack_compose exec -T postgres psql --username postgres --dbname mykhaya -AtX -v ON_ERROR_STOP=1 -c "$1" </dev/null; }
[ "$(database_query "select count(*) from pg_roles where rolname in ('mykhaya_migrator', 'mykhaya_app')" | tr -d '\r')" = 2 ] ||
  { echo "The target database has no MyKhaya roles; initialise it with the stack's own PostgreSQL service first. Nothing was changed." >&2; exit 1; }

verify_restored_ownership() {
  wrong=$(database_query "select
      (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public' and c.relkind in ('r', 'p', 'S', 'v', 'm')
          and pg_get_userbyid(c.relowner) <> 'mykhaya_migrator'
          and not exists (select 1 from pg_depend d where d.objid = c.oid and d.deptype = 'e'))
      + (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public' and c.relkind in ('r', 'p') and c.relname <> 'alembic_version'
          and not has_table_privilege('mykhaya_app', c.oid, 'SELECT')
          and not exists (select 1 from pg_depend d where d.objid = c.oid and d.deptype = 'e'))" | tr -d '\r') || wrong=unknown
  [ "$wrong" = 0 ] || {
    echo "The data was restored, but ownership or grants are not as MyKhaya created them ($wrong objects)." >&2
    echo "Do not run migrations or the application on it (docs/operations/backup-and-restore.md)." >&2
    exit 1
  }
  echo "Restored; ownership and grants verified."
}

case "$source_file" in
  *.sql.gz.age)
    identity="${MYKHAYA_BACKUP_AGE_IDENTITY:-}"
    test -n "$identity" || {
      echo "Set MYKHAYA_BACKUP_AGE_IDENTITY to the offline age identity file." >&2; exit 2;
    }
    test -f "$identity" || { echo "The age identity file does not exist." >&2; exit 2; }
    command -v age >/dev/null 2>&1 || { echo "The age tool is not installed." >&2; exit 2; }
    # Authenticate and decompress fully before touching the database: age
    # verifies every chunk, and gzip -t verifies the stream end to end.
    age -d -i "$identity" "$source_file" | gzip -t ||
      { echo "Backup failed decryption or integrity verification." >&2; exit 1; }
    dump() { age -d -i "$identity" "$source_file" | gzip -dc; }
    ;;
  *.sql.gz)
    echo "WARNING: restoring a legacy UNENCRYPTED backup." >&2
    gzip -t "$source_file"
    dump() { gzip -dc "$source_file"; }
    ;;
  *)
    echo "Unrecognised backup file name; expected .sql.gz.age or .sql.gz" >&2
    exit 2
    ;;
esac

# pg_restore --clean can only replace the schema the backup itself contains.
# Over a populated database at a different migration revision it fails part-way
# (tables a newer migration added keep foreign keys to tables the backup must
# drop), leaving a mixture of old and new data. So the target must be empty (a
# fresh database) or already at the backup's own revision; anything else is
# refused before a single object changes. A matching revision is only a
# precondition, not proof that an in-place restore is safe: recovery from a
# failed deployment always restores into a fresh database.
backup_revision=$(dump | stack_compose exec -T postgres pg_restore --data-only \
  --table=alembic_version --file=- |
  awk '/^\\\.$/ { if (copying) exit } copying { print } /^COPY .*alembic_version/ { copying = 1 }' |
  tr -d '\r' | paste -sd, -) || backup_revision=
target_tables=$(database_query "select count(*) from pg_tables where schemaname = 'public'" | tr -d '\r')
target_revision=
if [ "$(database_query "select to_regclass('public.alembic_version') is not null" | tr -d '\r')" = t ]; then
  target_revision=$(database_query "select coalesce(string_agg(version_num, ','), '') from alembic_version" | tr -d '\r')
fi
if [ "$target_tables" != 0 ] && { [ -z "$backup_revision" ] || [ "$target_revision" != "$backup_revision" ]; }; then
  echo "Refusing to restore over a populated database at revision '${target_revision:-none}' from a backup at revision '${backup_revision:-unknown}'." >&2
  echo "An in-place restore over a different schema fails part-way and leaves a mixed database." >&2
  echo "Restore into a fresh database instead (docs/operations/backup-and-restore.md, Fresh-database recovery). Nothing was changed." >&2
  exit 1
fi
echo "Backup revision: ${backup_revision:-unknown}; target: $([ "$target_tables" = 0 ] && echo empty || echo "revision $target_revision")"

if ! dump | stack_compose exec -T postgres pg_restore --username postgres --dbname mykhaya \
  --clean --if-exists; then
  echo "The restore FAILED part-way. Do not run migrations or start the application on this database." >&2
  echo "Recover into a fresh database (docs/operations/backup-and-restore.md, Fresh-database recovery)." >&2
  exit 1
fi
verify_restored_ownership
