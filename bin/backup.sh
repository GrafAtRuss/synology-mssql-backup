#!/bin/sh
PY=$(cat /var/packages/MSSQLBackup/var/python.path 2>/dev/null)
if [ -z "$PY" ] || [ ! -x "$PY" ]; then
  PY=/usr/bin/python3
fi
export HOME=/var/packages/MSSQLBackup/var
export USERPROFILE="$HOME"
exec "$PY" /var/packages/MSSQLBackup/target/bin/backup.py "$@"
