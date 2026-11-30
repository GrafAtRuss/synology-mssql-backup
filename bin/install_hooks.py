#!/usr/bin/env python3
"""Регистрирует WebAPI пакета и справку DSM. Прокси nginx ставит сам DSM из conf/resource."""
import os
import shutil
import subprocess

TARGET = "/var/packages/MSSQLBackup/target"
LOG = "/var/packages/MSSQLBackup/var/nginx.log"


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(msg.rstrip() + "\n")
    except OSError:
        pass


def run(cmd):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    except Exception as exc:
        log("cmd %s: %s" % (cmd[0], exc))
        return None


def install_webapi():
    src = os.path.join(TARGET, "webapi", "SYNO.MSSQLBackup.lib")
    if not os.path.isfile(src):
        log("webapi lib missing")
        return
    folder = "/usr/syno/synoman/webapi"
    dest = os.path.join(folder, "SYNO.MSSQLBackup.lib")
    try:
        os.makedirs(folder, exist_ok=True)
        shutil.copyfile(src, dest)
        log("webapi %s" % dest)
    except OSError as exc:
        log("webapi: %s" % exc)
        return
    for pid_path in ("/run/synoscgi.pid", "/var/run/synoscgi.pid"):
        try:
            pid = open(pid_path, encoding="utf-8").read().strip()
        except OSError:
            continue
        if pid.isdigit():
            proc = run(["/bin/kill", "-HUP", pid])
            if proc is not None:
                log("synoscgi HUP %s rc %s" % (pid, proc.returncode))
                return
    for cmd in (
        ["/bin/systemctl", "reload", "synoscgi"],
        ["/usr/bin/systemctl", "reload", "synoscgi"],
        ["/usr/syno/bin/synosystemctl", "reload", "synoscgi"],
    ):
        if os.path.isfile(cmd[0]):
            proc = run(cmd)
            if proc is not None and proc.returncode == 0:
                log("reloaded %s" % " ".join(cmd))
                return


def install_help():
    ui = os.path.join(TARGET, "ui")
    for lang in ("rus", "enu"):
        src_dir = os.path.join(ui, "help", lang)
        if not os.path.isdir(src_dir):
            continue
        dest_dir = "/usr/syno/synoman/webman/help/%s/MSSQLBackup" % lang
        try:
            os.makedirs(dest_dir, exist_ok=True)
            for name in os.listdir(src_dir):
                src = os.path.join(src_dir, name)
                if os.path.isfile(src) and name.endswith(".html"):
                    shutil.copyfile(src, os.path.join(dest_dir, name))
            log("help %s" % dest_dir)
        except OSError as exc:
            log("help %s: %s" % (lang, exc))
    helptoc = os.path.join(ui, "helptoc.conf")
    index = os.path.join(ui, "indexdb", "helpindexdb")
    try:
        os.makedirs(os.path.dirname(index), exist_ok=True)
    except OSError:
        pass
    for binary in ("/usr/syno/bin/pkgindexer_add", "/usr/syno/sbin/pkgindexer_add"):
        if os.path.isfile(binary) and os.access(binary, os.X_OK) and os.path.isfile(helptoc):
            proc = run([binary, helptoc, index])
            log("indexer %s -> %s" % (binary, None if proc is None else proc.returncode))
            if proc is not None:
                log(proc.stdout.decode("utf-8", "replace")[-400:])
            break
    third = "/usr/syno/synoman/webman/3rdparty/MSSQLBackup"
    if not os.path.exists(third):
        try:
            os.symlink(ui, third)
            log("3rdparty link")
        except OSError as exc:
            log("3rdparty: %s" % exc)


def main():
    install_help()
    install_webapi()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        log("hook error: %s" % exc)
        raise
