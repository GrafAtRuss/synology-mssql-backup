#!/bin/sh
DIR=/var/packages/MSSQLBackup/target/bin
LOG=/var/packages/MSSQLBackup/var/backup.log
ARCH=$(uname -m)
case "$ARCH" in
  x86_64) BIN=sqlcmd-linux-amd64 ;;
  aarch64|arm64) BIN=sqlcmd-linux-arm64 ;;
  *)
    echo "Архитектура $ARCH не поддерживается" | tee -a "$LOG"
    exit 1
    ;;
esac
if [ ! -x "$DIR/$BIN" ]; then
  chmod 755 "$DIR/$BIN" 2>/dev/null || true
fi
if [ ! -f "$DIR/$BIN" ]; then
  echo "sqlcmd не найден в пакете: $DIR/$BIN" | tee -a "$LOG"
  exit 1
fi
export HOME=/var/packages/MSSQLBackup/var
export USERPROFILE="$HOME"
mkdir -p "$HOME"
ln -sfn "$BIN" "$DIR/sqlcmd"
"$DIR/$BIN" --version >>"$LOG" 2>&1 || true
echo "$(date) подключение к Microsoft SQL Server готово ($ARCH)" >> "$LOG"
echo "Подключение к Microsoft SQL Server готово"
exit 0
