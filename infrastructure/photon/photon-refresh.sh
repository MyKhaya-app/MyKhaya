#!/usr/bin/env bash
# Weekly Photon dataset refresh for MyKhaya's self-hosted Photon server
# (docs/operations/photon-dataset-refresh.md; Location Services §21.11).
#
# Owner-installed and Owner-run on the Photon host only. MyKhaya has no SSH,
# filesystem or remote-execution access to this host, and this script gives it
# none. It never logs customer search queries (it only sends fixed public
# test searches to the local Photon after a switch).
#
# What it does, in order:
#   1. Takes an exclusive lock (no overlapping runs).
#   2. Checks whether the upstream dump is newer than the one applied last.
#   3. Checks the dump is for the installed Photon major version.
#   4. Checks free disk space for the download and the extracted copy.
#   5. Downloads over HTTPS into a staging directory and checks its MD5
#      (an integrity check against corruption, NOT proof of authenticity:
#      authenticity rests on HTTPS to the configured upstream host).
#   6. Checks the archive lists only photon_data/ entries, no absolute or ".."
#      paths, then extracts it into a new release directory.
#   7. Switches the "current" symlink atomically and restarts Photon. The
#      previous release is never overwritten.
#   8. Validates /status and fixed public searches; on failure switches back,
#      restarts and revalidates.
#   9. Keeps the previous release for rollback, prunes older ones, and appends
#      one line to the refresh history.
#
# Exit codes: 0 success or already up to date; 1 refresh failed (rolled back
# or nothing changed); 2 configuration or precondition error; 75 another run
# holds the lock.

set -Eeuo pipefail
umask 027

CONFIG_FILE="${PHOTON_REFRESH_CONFIG:-/etc/photon-refresh.conf}"
if [[ ! -r "$CONFIG_FILE" ]]; then
  echo "photon-refresh: configuration $CONFIG_FILE is missing or unreadable" >&2
  exit 2
fi
# shellcheck source=/dev/null
source "$CONFIG_FILE"

: "${PHOTON_BASE_DIR:?PHOTON_BASE_DIR must be set}"
: "${PHOTON_VERSION:?PHOTON_VERSION must be set (for example 1.3.0)}"
DUMP_URL="${DUMP_URL:-https://download1.graphhopper.com/public/photon-db-planet-1.0-latest.tar.bz2}"
DUMP_MAJOR="${DUMP_MAJOR:-1}"
PHOTON_SERVICE="${PHOTON_SERVICE:-photon}"
PHOTON_URL="${PHOTON_URL:-http://127.0.0.1:2322}"
KEEP_RELEASES="${KEEP_RELEASES:-1}"
MARGIN_GB="${MARGIN_GB:-20}"
EXTRACT_FACTOR="${EXTRACT_FACTOR:-2}"
START_TIMEOUT="${START_TIMEOUT:-1200}"
CURL="${CURL:-curl}"
SYSTEMCTL="${SYSTEMCTL:-systemctl}"
TAR="${TAR:-tar}"
DF="${DF:-df}"
PYTHON="${PYTHON:-python3}"

RELEASES="$PHOTON_BASE_DIR/releases"
STAGING="$PHOTON_BASE_DIR/staging"
STATE="$PHOTON_BASE_DIR/state"
CURRENT="$PHOTON_BASE_DIR/current"
HISTORY="$STATE/history.jsonl"
APPLIED="$STATE/applied"
STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
STEP="start"

log() { printf '%s photon-refresh: %s\n' "$(date -u +%H:%M:%S)" "$*"; }

record() {
  # One JSON line per run. Never contains search queries or customer data.
  local outcome="$1" detail="${2:-}"
  printf '{"started_at":"%s","finished_at":"%s","outcome":"%s","step":"%s","release":"%s","dump_last_modified":"%s","dump_md5":"%s","detail":"%s"}\n' \
    "$STARTED_AT" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$outcome" "$STEP" "${NEW_RELEASE:-}" \
    "${REMOTE_MODIFIED:-}" "${REMOTE_MD5:-}" "${detail//\"/\'}" >>"$HISTORY"
}

fail() {
  log "FAILED at $STEP: $*"
  record "failed" "$*"
  exit "${2:-1}"
}

for directory in "$RELEASES" "$STAGING" "$STATE"; do
  mkdir -p "$directory"
done
# Any unexpected command failure is still recorded, with the step it hit.
trap 'record "failed" "unexpected error"; exit 1' ERR

# 1. Lock -------------------------------------------------------------------
exec 9>"$STATE/refresh.lock"
if ! flock -n 9; then
  log "another refresh is running; nothing to do"
  exit 75
fi

# 2. Newer dataset? ----------------------------------------------------------
STEP="check-upstream"
case "$DUMP_URL" in
  https://*) ;;
  *) fail "DUMP_URL must use https" 2 ;;
esac
headers="$("$CURL" --fail --silent --show-error --head --proto '=https' --max-time 60 "$DUMP_URL")" \
  || fail "could not read the upstream dump headers"
REMOTE_MODIFIED="$(printf '%s\n' "$headers" | tr -d '\r' | awk -F': ' 'tolower($1)=="last-modified"{print $2}' | tail -n1)"
REMOTE_LENGTH="$(printf '%s\n' "$headers" | tr -d '\r' | awk -F': ' 'tolower($1)=="content-length"{print $2}' | tail -n1)"
REMOTE_MD5="$("$CURL" --fail --silent --show-error --proto '=https' --max-time 60 "$DUMP_URL.md5" | awk '{print $1}' | head -n1)" \
  || fail "could not read the published MD5"
[[ "$REMOTE_MD5" =~ ^[0-9a-fA-F]{32}$ ]] || fail "the published MD5 is not a 32-character hex value"
[[ "$REMOTE_LENGTH" =~ ^[0-9]+$ ]] || fail "the upstream size is unknown"
if [[ -f "$APPLIED" ]] && [[ "$(cat "$APPLIED")" == "$REMOTE_MD5" ]] && [[ -e "$CURRENT" ]]; then
  log "already on the newest dataset (md5 $REMOTE_MD5); nothing to do"
  STEP="up-to-date"
  record "up_to_date"
  exit 0
fi

# 3. Compatibility -----------------------------------------------------------
STEP="compatibility"
installed_major="${PHOTON_VERSION%%.*}"
[[ "$installed_major" == "$DUMP_MAJOR" ]] \
  || fail "dump major $DUMP_MAJOR does not match installed Photon $PHOTON_VERSION" 2
case "$(basename "$DUMP_URL")" in
  *"-$DUMP_MAJOR."*) ;;
  *) fail "dump file name does not name Photon major $DUMP_MAJOR" 2 ;;
esac

# 4. Disk space --------------------------------------------------------------
STEP="disk-space"
need_bytes=$(( REMOTE_LENGTH + REMOTE_LENGTH * EXTRACT_FACTOR + MARGIN_GB * 1024 * 1024 * 1024 ))
free_kb="$("$DF" -Pk "$PHOTON_BASE_DIR" | awk 'NR==2{print $4}')"
[[ "$free_kb" =~ ^[0-9]+$ ]] || fail "could not read free disk space" 2
if (( free_kb * 1024 < need_bytes )); then
  fail "not enough free space: need about $(( need_bytes / 1073741824 )) GB, have $(( free_kb / 1048576 )) GB" 2
fi

# 5. Download and integrity --------------------------------------------------
STEP="download"
# Named by the published MD5, so an interrupted download of the same dump
# resumes on the next run; anything else left in staging (an older dump's
# partial download or archive) is removed first so it cannot fill the disk.
archive="$STAGING/dump-${REMOTE_MD5,,}.tar.bz2"
find "$STAGING" -mindepth 1 -maxdepth 1 ! -name "$(basename "$archive").partial" -exec rm -rf -- {} +
"$CURL" --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
  --retry 3 --retry-delay 30 --continue-at - --output "$archive.partial" "$DUMP_URL" \
  || fail "download failed"
mv "$archive.partial" "$archive"
STEP="integrity"
actual_md5="$(md5sum "$archive" | awk '{print $1}')"
if [[ "${actual_md5,,}" != "${REMOTE_MD5,,}" ]]; then
  rm -f "$archive"
  fail "MD5 mismatch (corrupt or changed download); nothing switched"
fi

# 6. Contents and extraction --------------------------------------------------
STEP="contents"
decompress=(-j)
if command -v lbzip2 >/dev/null 2>&1; then decompress=(--use-compress-program=lbzip2); fi
listing="$("$TAR" "${decompress[@]}" -tf "$archive")" || { rm -f "$archive"; fail "the archive cannot be listed"; }
if printf '%s\n' "$listing" | grep -Eq '(^/|(^|/)\.\.(/|$))'; then
  rm -f "$archive"
  fail "the archive contains absolute or parent-directory paths"
fi
if printf '%s\n' "$listing" | grep -Evq '^(\./)?photon_data(/|$)'; then
  rm -f "$archive"
  fail "the archive contains entries outside photon_data/"
fi
STEP="extract"
NEW_RELEASE="$RELEASES/$STAMP"
mkdir "$NEW_RELEASE"
if ! "$TAR" "${decompress[@]}" -xf "$archive" -C "$NEW_RELEASE" --no-same-owner; then
  rm -rf "$NEW_RELEASE"
  fail "extraction failed; nothing switched"
fi
[[ -d "$NEW_RELEASE/photon_data" ]] || { rm -rf "$NEW_RELEASE"; fail "no photon_data directory after extraction"; }
rm -f "$archive"

# 7. Switch ------------------------------------------------------------------
STEP="switch"
previous_release=""
[[ -L "$CURRENT" ]] && previous_release="$(readlink -f "$CURRENT")"
previous_date="$("$CURL" --silent --max-time 10 "$PHOTON_URL/status" 2>/dev/null || true)"

point_current_at() {
  ln -sfn "$1" "$CURRENT.next"
  mv -Tf "$CURRENT.next" "$CURRENT"
}

wait_until_healthy() {
  local deadline=$(( $(date +%s) + START_TIMEOUT ))
  while (( $(date +%s) < deadline )); do
    if "$CURL" --fail --silent --max-time 10 "$PHOTON_URL/status" >/dev/null 2>&1; then
      return 0
    fi
    sleep 10
  done
  return 1
}

validate() {
  # Fixed public places only. Each must appear among the first 5 results
  # within its tolerance. Uses Python 3 (present on Ubuntu) to read JSON.
  wait_until_healthy || return 1
  "$PYTHON" - "$PHOTON_URL" "$previous_date" <<'PY' || return 1
import json, math, sys, urllib.parse, urllib.request
base, previous = sys.argv[1], sys.argv[2]
FIXTURES = [
    ("London", 51.507, -0.128, 30),
    ("Eiffel Tower", 48.858, 2.294, 2),
    ("Sydney Opera House", -33.857, 151.215, 2),
    ("Edinburgh Castle", 55.949, -3.200, 2),
]
def km(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 12742 * math.asin(math.sqrt(x))
def get(path):
    with urllib.request.urlopen(base + path, timeout=20) as response:
        return json.loads(response.read(512 * 1024))
status = get("/status")
for field in ("import_date", "data_date", "date"):
    new, old = status.get(field), None
    try:
        old = json.loads(previous).get(field) if previous else None
    except ValueError:
        old = None
    if new and old and str(new) < str(old):
        sys.exit(f"dataset date went backwards ({old} -> {new})")
for query, lat, lon, tolerance in FIXTURES:
    data = get("/api?" + urllib.parse.urlencode({"q": query, "limit": 5}))
    points = [f["geometry"]["coordinates"] for f in data.get("features", []) if f.get("geometry")]
    if not any(km(lat, lon, p[1], p[0]) <= tolerance for p in points):
        sys.exit(f"fixture not found: {query}")
print("validation passed")
PY
}

log "switching to $NEW_RELEASE (previous: ${previous_release:-none})"
"$SYSTEMCTL" stop "$PHOTON_SERVICE" || fail "could not stop $PHOTON_SERVICE"
point_current_at "$NEW_RELEASE"
"$SYSTEMCTL" start "$PHOTON_SERVICE" || true

# 8. Validate, or roll back ----------------------------------------------------
STEP="validate"
if ! validate; then
  log "validation failed; rolling back"
  STEP="rollback"
  if [[ -n "$previous_release" ]]; then
    "$SYSTEMCTL" stop "$PHOTON_SERVICE" || true
    point_current_at "$previous_release"
    "$SYSTEMCTL" start "$PHOTON_SERVICE" || true
    if validate; then
      record "rolled_back" "new dataset failed validation; previous dataset restored and healthy"
    else
      record "rolled_back_unhealthy" "previous dataset restored but validation still fails; investigate"
    fi
  else
    record "failed" "new dataset failed validation and there is no previous release to restore"
  fi
  log "new release kept for inspection at $NEW_RELEASE"
  exit 1
fi

# 9. Retain and record ---------------------------------------------------------
STEP="retain"
printf '%s\n' "$REMOTE_MD5" >"$APPLIED"
keep=("$NEW_RELEASE")
[[ -n "$previous_release" ]] && keep+=("$previous_release")
mapfile -t candidates < <(find "$RELEASES" -mindepth 1 -maxdepth 1 -type d | sort)
old=()
for release in "${candidates[@]}"; do
  skip=0
  # Same directory (by device and inode), however its path is spelled.
  for kept in "${keep[@]}"; do [[ "$release" -ef "$kept" ]] && skip=1; done
  (( skip )) || old+=("$release")
done
remove_count=$(( ${#old[@]} - (KEEP_RELEASES - 1 > 0 ? KEEP_RELEASES - 1 : 0) ))
for (( i = 0; i < remove_count; i++ )); do
  log "removing old release ${old[$i]}"
  rm -rf -- "${old[$i]}"
done
STEP="done"
record "switched" "validation passed"
log "refresh complete: $NEW_RELEASE"
