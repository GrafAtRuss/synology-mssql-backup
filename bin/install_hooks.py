#!/usr/bin/env python3
"""Подключает API пакета к nginx DSM и кладёт справку в Справку DSM."""
import os, re, shutil, subprocess

MARKER = "MSSQLBackup-begin"
SNIPPET = """
    # MSSQLBackup-begin
    location ^~ /webman/3rdparty/MSSQLBackup/api/ {
        proxy_pass http://127.0.0.1:8088/;
        proxy_http_version 1.1;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_buffering off;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
    # MSSQLBackup-end
"""
LOG = "/var/packages/MSSQLBackup/var/nginx.log"
HELP_SRC = "/var/packages/MSSQLBackup/target/ui/help/rus/index.html"


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(msg.rstrip() + "\n")
    except OSError:
        pass


def nginx_bin():
    for path in ("/usr/sbin/nginx", "/usr/bin/nginx", "/usr/local/sbin/nginx", "/usr/syno/sbin/nginx"):
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return "nginx"


NGINX = nginx_bin()


def run(cmd):
    if cmd and cmd[0] == "nginx":
        cmd = [NGINX] + cmd[1:]
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=40)


def nginx_dump():
    proc = run(["nginx", "-T"])
    return proc.returncode, proc.stdout.decode("utf-8", "replace")


def nginx_ok():
    proc = run(["nginx", "-t"])
    text = proc.stdout.decode("utf-8", "replace")
    return proc.returncode == 0, text


def prefix():
    proc = run(["nginx", "-V"])
    text = proc.stdout.decode("utf-8", "replace")
    found = re.search(r"--prefix=(\S+)", text)
    return found.group(1) if found else "/etc/nginx"


def split_dump(text):
    parts = re.split(r"# configuration file (.+):\n", text)
    files = []
    index = 1
    while index + 1 < len(parts):
        files.append((parts[index].strip(), parts[index + 1]))
        index += 2
    return files


def server_bodies(text):
    bodies = []
    start_at = 0
    while True:
        match = re.search(r"\bserver\s*\{", text[start_at:])
        if not match:
            break
        brace = start_at + match.end() - 1
        depth = 0
        pos = brace
        while pos < len(text):
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
                if depth == 0:
                    body = text[brace:pos + 1]
                    if re.search(r"\blisten\b[^;]*\b500[01]\b", body):
                        bodies.append(body)
                    start_at = pos + 1
                    break
            pos += 1
        else:
            break
    return bodies


def include_dirs(body, root):
    found = []
    for raw in re.findall(r"include\s+([^;]+);", body):
        path = raw.strip().strip("\"'")
        if not path.startswith("/"):
            path = os.path.join(root, path)
        folder = os.path.dirname(path)
        name = os.path.basename(path)
        if not folder or not name:
            continue
        if name in ("dsm.*.conf", "*.conf", "dsm.MSSQLBackup.conf"):
            found.append(folder)
    return found


def write_snippet_file(folder):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "dsm.MSSQLBackup.conf")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(SNIPPET)
    return path


def insert_into_file(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        original = handle.read()
    if MARKER in original:
        return False
    lines = original.splitlines(keepends=True)
    out = []
    depth = 0
    in_server = False
    armed = False
    changed = False
    for line in lines:
        out.append(line)
        if re.search(r"\bserver\s*\{", line):
            in_server = True
            armed = False
        if in_server and not armed and re.search(r"\blisten\b", line) and re.search(r"\b500[01]\b", line):
            out.append(SNIPPET if SNIPPET.endswith("\n") else SNIPPET + "\n")
            armed = True
            changed = True
        depth += line.count("{") - line.count("}")
        if in_server and depth <= 0:
            in_server = False
            depth = 0
    if not changed:
        return False
    backup = path + ".mssqlbak"
    if not os.path.exists(backup):
        shutil.copy2(path, backup)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("".join(out))
    return True


def restore(path):
    backup = path + ".mssqlbak"
    if os.path.exists(backup):
        shutil.copy2(backup, path)


def install_help():
    src = HELP_SRC
    if not os.path.isfile(src):
        log("help source missing")
        return
    for lang in ("rus", "enu"):
        for folder in (
            "/usr/syno/synoman/webman/help/%s/MSSQLBackup" % lang,
            "/usr/syno/synoman/webman/3rdparty/MSSQLBackup/help/%s" % lang,
        ):
            try:
                os.makedirs(folder, exist_ok=True)
                shutil.copyfile(src, os.path.join(folder, "index.html"))
            except OSError as exc:
                log("help %s: %s" % (folder, exc))


def install_rc():
    folder = "/usr/local/etc/rc.d"
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        return
    path = os.path.join(folder, "MSSQLBackup.sh")
    text = """#!/bin/sh
case "$1" in
  start)
    PY=$(cat /var/packages/MSSQLBackup/var/python.path 2>/dev/null)
    [ -x "$PY" ] || PY=/usr/bin/python3
    "$PY" /var/packages/MSSQLBackup/target/bin/install_hooks.py >/var/packages/MSSQLBackup/var/nginx.log 2>&1 || true
    ;;
esac
"""
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(path, 0o755)
    except OSError as exc:
        log("rc.d: %s" % exc)


def main():
    install_help()
    install_rc()
    code, dump = nginx_dump()
    log("nginx -T %s" % code)
    if MARKER in dump and code == 0:
        run(["nginx", "-s", "reload"])
        log("proxy already loaded")
        return 0
    root = prefix()
    dirs = []
    for _path, body in split_dump(dump):
        for server in server_bodies(body):
            dirs.extend(include_dirs(server, root))
    written = []
    for folder in dict.fromkeys(dirs):
        try:
            written.append(write_snippet_file(folder))
            log("snippet %s" % written[-1])
        except OSError as exc:
            log("snippet failed %s: %s" % (folder, exc))
    ok, text = nginx_ok()
    if written and not ok:
        log("nginx -t failed, drop snippets: %s" % text[-400:])
        for path in written:
            try:
                os.remove(path)
            except OSError:
                pass
        written = []
        ok, text = nginx_ok()
    edited = []
    if MARKER not in dump or not written:
        code2, dump2 = nginx_dump()
        if MARKER not in dump2:
            for path, body in split_dump(dump2 if code2 == 0 else dump):
                if path.endswith(".mustache"):
                    continue
                if not os.path.isfile(path):
                    continue
                if not re.search(r"\blisten\b[^;]*\b500[01]\b", body):
                    continue
                if insert_into_file(path):
                    edited.append(path)
                    log("edited %s" % path)
                    break
    ok, text = nginx_ok()
    if not ok:
        log("nginx -t failed after edit: %s" % text[-400:])
        for path in edited:
            restore(path)
        ok, text = nginx_ok()
        log("restored, nginx -t %s" % ok)
        return 1
    run(["nginx", "-s", "reload"])
    log("nginx reloaded")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        log("hook error: %s" % exc)
        raise
