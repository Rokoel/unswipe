#!/bin/sh
set -eu
umask 077
if [ -z "${BACKUP_PASSPHRASE:-}" ]; then
  echo 'Backups disabled: configure BACKUP_PASSPHRASE'
  exit 0
fi
export PGPASSWORD="$DB_PASSWORD"
while true; do
  stamp=$(date -u +%Y-%m-%d)
  out="/backups/unswipe-$stamp.dump.enc"
  if [ ! -s "$out" ]; then
    tmp=$(mktemp /backups/.dump.XXXXXX)
    # Stream directly into encryption and propagate pg_dump failures through a FIFO.
    fifo=$(mktemp -u /tmp/unswipe-dump.XXXXXX)
    mkfifo "$fifo"
    pg_dump -h db -U unswipe -d unswipe -Fc > "$fifo" &
    pid=$!
    if openssl enc -aes-256-cbc -salt -pbkdf2 -iter 200000 -pass env:BACKUP_PASSPHRASE -in "$fifo" -out "$tmp" && wait "$pid"; then
      mv "$tmp" "$out"
      echo "Backup completed: $stamp"
    else
      kill "$pid" 2>/dev/null || true
      rm -f "$tmp"
      echo 'Backup failed' >&2
    fi
    rm -f "$fifo"
  fi
  sleep 3600
done
