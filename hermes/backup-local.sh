#!/usr/bin/env bash
# =====================================================================
# Encrypted backup of the bot's memory, made on the machine the bot runs on.
# For a bot at home (WSL), which backup-memory.yml can't reach from GitHub.
#
#   bash ~/chat/hermes/backup-local.sh <folder>             one backup now
#   bash ~/chat/hermes/backup-local.sh <folder> --install   now, and every night
#
# <folder>: best one that syncs to a cloud (OneDrive, Google Drive), e.g.
#   /mnt/c/Users/<name>/OneDrive/aharon-backup
# A backup on the same disk only does not survive the disk.
#
# Same encryption as backup-memory.yml, so restore-backup.sh reads both: AES-256
# with ~/.hermes.key. Content: state.db, memories/, the WhatsApp link, which
# session, helper and model each chat uses, Torani's studies, and config.yaml.
# API keys (.env) are left out: after a disaster, issue new ones.
# KEEP A COPY OF ~/.hermes.key OUTSIDE THIS COMPUTER: without it no backup opens.
#
# Every backup is opened again and checked before it counts. The newest 14 stay.
# =====================================================================
set -euo pipefail
umask 077
DEST="${1:-}"; [ -n "$DEST" ] || { sed -n '2,20p' "$0"; exit 1; }
KEY="$HOME/.hermes.key"; HH="${HERMES_HOME:-$HOME/.hermes}"
[ -f "$KEY" ] || { echo "no $KEY" >&2; exit 1; }
[ -f "$HH/state.db" ] || { echo "no $HH/state.db: is the encrypted store mounted? (sudo systemctl start hermes-crypt)" >&2; exit 1; }
PY="$HOME/hermes-env/bin/python"; [ -x "$PY" ] || PY=python3
mkdir -p "$DEST"; DEST="$(cd "$DEST" && pwd)"

# Stage inside the encrypted store, so no conversation touches the disk in clear.
T="$HH/.backup-stage"; rm -rf "$T"; mkdir -p "$T/in" "$T/check"
OUT="$DEST/hermes-$(date -u +%Y%m%d-%H%M).tar.enc"
trap 'rm -rf "$T"; rm -f "$OUT.part"' EXIT
"$PY" - "$HH/state.db" "$T/in/state.db" <<'PYS'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2]); src.backup(dst); dst.close(); src.close()
PYS
[ -d "$HH/memories" ] && cp -r "$HH/memories" "$T/in/"
WA=()
for S in "$HH/whatsapp/session" "$HH/platforms/whatsapp/session"; do
  # Tens of thousands of small files: archived in place, not copied first.
  if [ -d "$S" ]; then WA=(-C "$(dirname "$(dirname "$S")")" whatsapp/session); break; fi
done
mkdir -p "$T/in/settings/souls" "$T/in/settings/sessions"
cp "$HH/config.yaml" "$T/in/settings/" 2>/dev/null || true
cp "$HH"/souls/*.json "$T/in/settings/souls/" 2>/dev/null || true
cp "$HH/sessions/sessions.json" "$T/in/settings/sessions/" 2>/dev/null || true
[ -d "$HH/torani-study" ] && cp -r "$HH/torani-study" "$T/in/settings/"
date -u +%FT%TZ > "$T/in/BACKUP_TIME"
# tar exits 1 when the running bot changed a file meanwhile; only 2 is an error.
{ tar --warning=no-file-changed -C "$T/in" -czf - . "${WA[@]}" || [ $? -eq 1 ]; } | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass "file:$KEY" > "$OUT.part"

# Open it again: a backup nobody opened is not a backup.
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass "file:$KEY" -in "$OUT.part" > "$T/check/all.tar.gz"
tar -tzf "$T/check/all.tar.gz" > "$T/check/list"          # reads the whole archive
[ ${#WA[@]} -eq 0 ] || grep -q '^whatsapp/session/creds.json$' "$T/check/list"
tar -C "$T/check" -xzf "$T/check/all.tar.gz" ./state.db
"$PY" - "$T/check/state.db" <<'PYS'
import sqlite3, sys
ok = sqlite3.connect(sys.argv[1]).execute("PRAGMA quick_check").fetchone()[0]
sys.exit(None if ok == "ok" else f"the backup's state.db is damaged: {ok}")
PYS
mv "$OUT.part" "$OUT"
ls -1 "$DEST"/hermes-*.tar.enc | sort | head -n -14 | while IFS= read -r old; do rm -f "$old"; done
echo "backed up and checked: $OUT ($(stat -c%s "$OUT") bytes, $(ls -1 "$DEST"/hermes-*.tar.enc | wc -l) kept)"

if [ "${2:-}" = "--install" ]; then
  U="$HOME/.config/systemd/user"; mkdir -p "$U"
  SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
  printf '[Unit]\nDescription=Encrypted backup of the bot memory\n[Service]\nType=oneshot\nExecStart=/usr/bin/env bash "%s" "%s"\n' "$SELF" "$DEST" > "$U/aharon-backup.service"
  # Persistent: a night the computer was off is made up when it starts.
  printf '[Unit]\nDescription=Nightly backup of the bot memory\n[Timer]\nOnCalendar=*-*-* 03:30\nPersistent=true\n[Install]\nWantedBy=timers.target\n' > "$U/aharon-backup.timer"
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
  systemctl --user daemon-reload
  systemctl --user enable --now aharon-backup.timer
  echo "every night at 03:30. Last run: systemctl --user status aharon-backup.service"
fi
echo "keep a copy of ~/.hermes.key outside this computer: without it the backups can't be opened."
