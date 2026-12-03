#!/usr/bin/env python3
import json, os, sys, datetime, subprocess, re, time, threading, fcntl, hashlib, signal
import lic

VAR = "/var/packages/MSSQLBackup/var"
TARGET = "/var/packages/MSSQLBackup/target"
TASKS = os.path.join(VAR, "tasks.json")
LOG = os.path.join(VAR, "backup.log")
_log_path = LOG
_job_id = ""
_pause_note = "На паузе"
_paused_total = 0.0
_control_off = False

def task_log_path(task_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(task_id or ""))
    if not safe:
        return LOG
    folder = os.path.join(VAR, "logs")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, safe + ".log")

def use_log(task_id):
    global _log_path, _job_id, _paused_total, _pause_note, _control_off
    _job_id = str(task_id or "")
    _paused_total = 0.0
    _pause_note = "На паузе"
    _control_off = False
    _log_path = task_log_path(task_id)
def sqlcmd_bin():
    arch = os.uname().machine
    name = "sqlcmd-linux-arm64" if arch in ("aarch64", "arm64") else "sqlcmd-linux-amd64"
    path = os.path.join(TARGET, "bin", name)
    return path if os.path.isfile(path) else ""


STATUS = os.path.join(VAR, "status.json")

def _safe_id(task_id):
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(task_id or "")) or "x"

def pid_path(task_id):
    return os.path.join(VAR, "run", _safe_id(task_id) + ".pid")

def mark_running(task_id):
    folder = os.path.join(VAR, "run")
    os.makedirs(folder, exist_ok=True)
    path = pid_path(task_id)
    payload = ("%s\n%s\n" % (os.getpid(), task_id)).encode("utf-8")
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            try:
                pid = int(open(path, encoding="utf-8").read().splitlines()[0] or "0")
            except Exception:
                pid = 0
            if _pid_alive(pid) and pid != os.getpid():
                return False
            try:
                os.remove(path)
            except OSError:
                return False
            continue
        else:
            try:
                os.write(fd, payload)
            finally:
                os.close(fd)
            return True
    return False

def clear_running(task_id):
    path = pid_path(task_id)
    try:
        pid = int(open(path, encoding="utf-8").read().splitlines()[0] or "0")
    except Exception:
        return
    if pid != os.getpid():
        return
    try:
        os.remove(path)
    except OSError:
        pass

def _pid_alive(pid):
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True

def alive_ids():
    folder = os.path.join(VAR, "run")
    found = []
    if not os.path.isdir(folder):
        return found
    for name in os.listdir(folder):
        if not name.endswith(".pid"):
            continue
        path = os.path.join(folder, name)
        try:
            lines = open(path, encoding="utf-8").read().splitlines()
            pid = int(lines[0] or "0")
            real = lines[1] if len(lines) > 1 else name[:-4]
        except Exception:
            pid, real = 0, name[:-4]
        if _pid_alive(pid):
            found.append(str(real))
        else:
            try:
                os.remove(path)
            except OSError:
                pass
    return found

def notify(text):
    title = "Synology Microsoft SQL Backup & Restore"
    binary = "/usr/syno/bin/synodsmnotify"
    if not os.path.isfile(binary):
        return
    try:
        subprocess.run([binary, "@administrators", title, text], timeout=20,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

def set_status(**kw):
    task_id = str(kw.get("task_id") or "")
    if kw.get("phase") != "pause" and task_id and control_get(task_id) == "pause":
        return
    data = {
        "running": bool(kw.get("running")),
        "task_id": task_id,
        "db": kw.get("db") or "",
        "percent": int(kw.get("percent") or 0),
        "phase": kw.get("phase") or "",
        "message": kw.get("message") or "",
        "updated": time.time(),
    }
    try:
        folder = os.path.join(VAR, "state")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, _safe_id(task_id) + ".json")
        tmp = "%s.%s.tmp" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass

class JobStopped(Exception):
    pass


def control_path(task_id):
    return os.path.join(VAR, "run", _safe_id(task_id) + ".ctrl")


def clear_control(task_id):
    try:
        os.remove(control_path(task_id))
    except OSError:
        pass


def ignore_control():
    global _control_off
    _control_off = True


def control_get(task_id):
    try:
        text = open(control_path(task_id), encoding="utf-8").read().strip().lower()
    except OSError:
        return ""
    if text in ("pause", "cancel"):
        return text
    return ""


def request_control(task_id, action):
    action = (action or "").strip().lower()
    os.makedirs(os.path.join(VAR, "run"), exist_ok=True)
    path = control_path(task_id)
    if action == "resume":
        clear_control(task_id)
        return True
    if action not in ("pause", "cancel"):
        return False
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(action + "\n")
    os.replace(tmp, path)
    return True


def signal_tree(proc, sig):
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception:
        return
    try:
        os.killpg(proc.pid, sig)
    except OSError:
        try:
            os.kill(proc.pid, sig)
        except OSError:
            pass


def note_pause(task_id):
    path = os.path.join(VAR, "state", _safe_id(task_id) + ".json")
    data = {}
    try:
        with open(path, encoding="utf-8") as handle:
            loaded = json.load(handle)
        if isinstance(loaded, dict):
            data = loaded
    except Exception:
        data = {}
    set_status(
        running=True,
        task_id=task_id,
        db=data.get("db") or "",
        percent=int(data.get("percent") or 0),
        phase="pause",
        message=_pause_note or "На паузе",
    )


def gate(task_id, proc=None):
    global _paused_total
    if _control_off:
        return 0.0
    task_id = str(task_id or "")
    if not task_id:
        return 0.0
    if control_get(task_id) not in ("pause", "cancel"):
        return 0.0
    held = 0.0
    stopped = False
    told = False
    while True:
        action = control_get(task_id)
        if action == "cancel":
            if stopped:
                signal_tree(proc, signal.SIGCONT)
            signal_tree(proc, signal.SIGTERM)
            time.sleep(0.2)
            signal_tree(proc, signal.SIGKILL)
            raise JobStopped("Копирование отменено")
        if action != "pause":
            if stopped:
                signal_tree(proc, signal.SIGCONT)
                log("Продолжение")
            return held
        if not told:
            told = True
            log("Пауза")
            try:
                note_pause(task_id)
            except Exception:
                pass
        if proc is not None and not stopped:
            try:
                alive = proc.poll() is None
            except Exception:
                alive = False
            if alive:
                signal_tree(proc, signal.SIGSTOP)
                stopped = True
        time.sleep(0.5)
        held += 0.5
        _paused_total += 0.5


def _wait_proc(proc, timeout):
    started = time.time()
    deadline = started + max(1, int(timeout or 1))
    noted = started
    while True:
        held = gate(_job_id, proc)
        if held:
            deadline += held
            noted += held
        if proc.poll() is not None:
            return proc.returncode
        now = time.time()
        if now > deadline:
            signal_tree(proc, signal.SIGCONT)
            signal_tree(proc, signal.SIGKILL)
            raise RuntimeError("превышено время ожидания, %d с" % int(timeout or 0))
        if now - noted >= 20:
            noted = now
            log("идёт копирование, прошло %d с" % max(0, int(now - started - _paused_total)))
        time.sleep(1)


def mark(task, db, index, total, frac, phase, message):
    total = max(int(total or 1), 1)
    overall = int(round(((index + max(0.0, min(1.0, frac))) / total) * 100))
    set_status(running=True, task_id=task.get("id"), db=db, percent=overall, phase=phase, message=message)

def log(msg):
    line = "%s %s" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(_log_path), exist_ok=True)
        with open(_log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def update_task_result(task_id, status, message=""):
    if not task_id:
        return
    lock = None
    try:
        os.makedirs(VAR, exist_ok=True)
        lock = open(TASKS + ".lock", "a")
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(TASKS, encoding="utf-8") as handle:
                tasks = json.load(handle)
        except Exception:
            return
        if not isinstance(tasks, list):
            return
        found = False
        for task in tasks:
            if str(task.get("id")) != str(task_id):
                continue
            task["last_status"] = status
            task["last_run"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            task["last_message"] = (message or "")[:300]
            found = True
            break
        if not found:
            return
        tmp = "%s.%s.tmp" % (TASKS, os.getpid())
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(tasks, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, TASKS)
    except Exception:
        return
    finally:
        if lock is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_UN)
            except Exception:
                pass
            lock.close()

def sql_ident(name):
    if not re.match(r"^[A-Za-z0-9_#$@][A-Za-z0-9_#$@ .-]{0,120}$", name or ""):
        raise ValueError("недопустимое имя базы: %s" % name)
    return name.replace("]", "]]")

def win_join(folder, filename):
    folder = (folder or r"C:\SQLBackups").rstrip("\\/")
    return folder + "\\" + filename

def parse_unc(unc):
    s = (unc or "").strip().replace("/", "\\")
    if s.startswith("\\\\"):
        s = s[2:]
    parts = [p for p in s.split("\\") if p]
    if len(parts) < 2:
        raise ValueError("SMB-шара должна быть вида \\\\сервер\\share")
    return parts[0], parts[1], parts[2:]

def smb_bin():
    for cand in ("/usr/bin/smbclient", "/bin/smbclient", "smbclient"):
        if cand == "smbclient" or os.path.isfile(cand):
            return cand
    return ""

def smb_conf():
    os.makedirs(VAR, exist_ok=True)
    path = os.path.join(VAR, "smb-%s.conf" % os.getpid())
    content = "[global]\nclient min protocol = SMB2\nclient max protocol = SMB3\n"
    if not os.path.isfile(path):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
    return path

def smb_noise(text):
    kept = []
    for line in (text or "").splitlines():
        if "ldap ssl ads" in line or "smb.reserved.conf" in line or "lpcfg_do_global_parameter" in line:
            continue
        kept.append(line)
    return "\n".join(kept).strip()

def smb_run(host, share, user, password, command):
    smb = smb_bin()
    if not smb:
        raise RuntimeError("smbclient не найден в DSM")
    auth = "%s%%%s" % (user, password) if user else "%"
    env = dict(os.environ, HOME=VAR, USERPROFILE=VAR)
    cmd = [smb, "//%s/%s" % (host, share), "-s", smb_conf(), "-U", auth, "-c", command]
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, start_new_session=True)
    chunks = []

    def reader():
        for line in proc.stdout:
            chunks.append(line.rstrip("\n"))

    threading.Thread(target=reader, daemon=True).start()
    try:
        rc = _wait_proc(proc, 3600)
    finally:
        if proc.poll() is None:
            signal_tree(proc, signal.SIGCONT)
            signal_tree(proc, signal.SIGKILL)
        time.sleep(0.2)
    raw = "\n".join(chunks).strip()
    return rc, smb_noise(raw), raw

def smb_del(unc, user, password, filename):
    host, share, subs = parse_unc(unc)
    remote = "/".join(subs + [filename]) if subs else filename
    log("smbclient del //%s/%s/%s" % (host, share, remote))
    rc, clean, raw = smb_run(host, share, user, password, 'del "%s"' % remote)
    if rc != 0 or "NT_STATUS_" in raw:
        log("Не удалось удалить временный файл: %s" % ((clean or raw)[-300:]))
        return False
    log("Временный файл удалён: %s" % remote)
    return True

def remove_file(path):
    if not path:
        return
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError as e:
        log("Не удалось удалить %s: %s" % (path, e))

def smb_get(unc, user, password, filename, dest):
    host, share, subs = parse_unc(unc)
    remote = "/".join(subs + [filename]) if subs else filename
    log("smbclient get //%s/%s/%s -> %s" % (host, share, remote, dest))
    rc, clean, raw = smb_run(host, share, user, password, 'get "%s" "%s"' % (remote, dest))
    if os.path.isfile(dest) and os.path.getsize(dest) > 0 and "NT_STATUS_" not in raw:
        return
    remove_file(dest)
    raise RuntimeError(clean or "smbclient не скопировал файл")

def backup_one(task, db, index=0, total=1):
    host = task.get("host") or ""
    port = str(task.get("port") or "1433")
    user = task.get("user") or ""
    password = task.get("pass") or ""
    sql_dir = task.get("sql_dir") or r"C:\SQLBackups"
    nas_dir = task.get("nas_dir") or "/volume1/SQLBackups"
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = "%s_%s.bak" % (re.sub(r"[^A-Za-z0-9_.-]", "_", db), stamp)
    remote = win_join(sql_dir, filename)
    ident = sql_ident(db)
    folder = sql_dir.rstrip("\\/").replace("'", "''")
    mark(task, db, index, total, 0.02, "prepare", "Подготовка %s" % db)
    code, out = sql_exec(host, port, user, password, "EXEC master.dbo.xp_create_subdir N'%s'" % folder, timeout=60)
    if code != 0:
        log("Папку %s заранее создать не удалось: %s" % (sql_dir, (out or "")[-400:]))
    else:
        log("Папка на SQL Server готова: %s" % sql_dir.rstrip("\\/"))
    query_plain = "BACKUP DATABASE [%s] TO DISK = N'%s' WITH INIT, STATS = 10" % (ident, remote.replace("'", "''"))
    query_comp = "BACKUP DATABASE [%s] TO DISK = N'%s' WITH INIT, COMPRESSION, STATS = 10" % (ident, remote.replace("'", "''"))
    sqlcmd = sqlcmd_bin()
    if not sqlcmd:
        raise RuntimeError("sqlcmd не найден в пакете")
    log("BACKUP %s -> %s" % (db, remote))
    mark(task, db, index, total, 0.05, "backup", "Резервное копирование %s" % db)
    pct_rx = re.compile(r"(\d+)\s*(?:проц|percent)", re.I)

    def on_line(line):
        found = pct_rx.search(line or "")
        if not found:
            return
        frac = 0.05 + (int(found.group(1)) / 100.0) * 0.75
        mark(task, db, index, total, frac, "backup", "%s — %s%%" % (db, found.group(1)))

    cmd = [sqlcmd, "-S", "%s,%s" % (host, port), "-U", user, "-P", password, "-C", "-l", "30", "-b", "-Q"]
    unc = (task.get("smb_share") or "").strip()
    try:
        rc, out = run_logged(cmd + [query_comp], 7200, on_line)
        if rc != 0 and ("1844" in (out or "") or "COMPRESSION" in (out or "").upper() or "сжат" in (out or "").lower()):
            log("Редакция SQL не умеет COMPRESSION, повтор без сжатия на сервере")
            rc, out = run_logged(cmd + [query_plain], 7200, on_line)
        if rc != 0:
            text = out or ""
            if "3201" in text or "операционной системы 3" in text.lower() or "cannot find the path" in text.lower():
                raise RuntimeError("На сервере %s нет пути %s. Создайте эту папку на локальном диске SQL Server и дайте службе SQL право записи, либо укажите уже существующий каталог." % (host, sql_dir))
            raise RuntimeError("BACKUP завершился с кодом %s" % rc)
    except JobStopped:
        ignore_control()
        clear_control(task.get("id"))
        if unc:
            try:
                smb_del(unc, task.get("smb_user") or "", task.get("smb_pass") or "", filename)
            except Exception as exc:
                log("Не удалось удалить незаконченный файл: %s" % exc)
        raise
    except Exception:
        if unc:
            smb_del(unc, task.get("smb_user") or "", task.get("smb_pass") or "", filename)
        raise
    os.makedirs(nas_dir, exist_ok=True)
    dest = os.path.join(nas_dir, filename)
    if unc:
        remote_left = True
        try:
            mark(task, db, index, total, 0.86, "copy", "Копирование %s на NAS" % db)
            smb_get(unc, task.get("smb_user") or "", task.get("smb_pass") or "", filename, dest)
            log("Файл скопирован на NAS: %s" % dest)
            smb_del(unc, task.get("smb_user") or "", task.get("smb_pass") or "", filename)
            remote_left = False
            mark(task, db, index, total, 0.94, "archive", "Архивация %s" % db)
            archive_copy(dest)
        except JobStopped:
            ignore_control()
            clear_control(task.get("id"))
            if remote_left:
                try:
                    smb_del(unc, task.get("smb_user") or "", task.get("smb_pass") or "", filename)
                except Exception as exc:
                    log("Не удалось удалить незаконченный файл: %s" % exc)
            remove_file(dest)
            remove_file(dest + ".gz")
            raise
    else:
        log("SMB-шара не задана. Файл остался на SQL Server: %s" % remote)
    rotate(task, nas_dir, db)
    mark(task, db, index, total, 1.0, "done", "База %s готова" % db)
def rotate(task, nas_dir, db):
    if task.get("rot_on") is False or not os.path.isdir(nas_dir):
        return
    prefix = re.sub(r"[^A-Za-z0-9_.-]", "_", db) + "_"
    files = []
    for name in os.listdir(nas_dir):
        path = os.path.join(nas_dir, name)
        if name.startswith(prefix) and (name.endswith(".bak") or name.endswith(".bak.gz")) and os.path.isfile(path):
            files.append(path)
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    mode = task.get("rot_mode")
    if not mode and "keep" not in task:
        days = int(task.get("ret") or 0)
        if days <= 0:
            return
        limit = datetime.datetime.now().timestamp() - days * 86400
        for path in files:
            if os.path.getmtime(path) < limit:
                os.remove(path)
                log("Удалён старый файл: %s" % os.path.basename(path))
        return
    if mode == "smart":
        chosen = smart_keep(files)
        n = int(task.get("keep") or 256)
        if n > 0:
            chosen = sorted(chosen, key=lambda p: os.path.getmtime(p), reverse=True)[:n]
        keep = set(chosen)
    else:
        n = int(task.get("keep") or 30)
        if n <= 0:
            return
        keep = set(files[:n])
    for path in files:
        if path not in keep:
            os.remove(path)
            log("Ротация: удалён %s" % os.path.basename(path))

def smart_keep(files):
    now = datetime.datetime.now()
    chosen = []
    seen_day = set()
    seen_week = set()
    for path in files:
        moment = datetime.datetime.fromtimestamp(os.path.getmtime(path))
        age = now - moment
        if age.total_seconds() <= 86400:
            chosen.append(path)
            continue
        if age.days <= 31:
            key = moment.strftime("%Y-%m-%d")
            if key not in seen_day:
                seen_day.add(key)
                chosen.append(path)
            continue
        year, week, _ = moment.isocalendar()
        key = (year, week)
        if key not in seen_week:
            seen_week.add(key)
            chosen.append(path)
    return chosen

def archive_copy(dest):
    gz = dest + ".gz"
    log("Архивация %s" % os.path.basename(dest))
    err_path = gz + ".err"
    proc = None
    try:
        with open(gz, "wb") as out, open(err_path, "wb") as err:
            proc = subprocess.Popen(["gzip", "-c", dest], stdout=out, stderr=err, start_new_session=True)
            rc = _wait_proc(proc, 7200)
        if rc != 0:
            err_txt = ""
            try:
                err_txt = open(err_path, "rb").read().decode("utf-8", "replace")[:300]
            except OSError:
                pass
            remove_file(gz)
            raise RuntimeError("не удалось заархивировать копию: %s" % err_txt)
        os.remove(dest)
        log("Архив на NAS: %s" % os.path.basename(gz))
    except JobStopped:
        if proc and proc.poll() is None:
            signal_tree(proc, signal.SIGCONT)
            signal_tree(proc, signal.SIGKILL)
        remove_file(gz)
        remove_file(dest)
        raise
    except Exception:
        if proc and proc.poll() is None:
            signal_tree(proc, signal.SIGCONT)
            signal_tree(proc, signal.SIGKILL)
        remove_file(gz)
        raise
    finally:
        remove_file(err_path)

def unpack_archive(path, on_progress=None):
    if not str(path).lower().endswith(".gz"):
        return path, False
    folder = os.path.dirname(path) or VAR
    if not os.access(folder, os.W_OK):
        folder = VAR
    base = os.path.basename(path)
    if base.lower().endswith(".gz"):
        base = base[:-3]
    raw = os.path.join(folder, ".restore-%s-%s" % (os.getpid(), base))
    err_path = raw + ".err"
    log("Распаковка %s, временный файл %s" % (os.path.basename(path), raw))
    proc = None
    try:
        with open(raw, "wb") as out, open(err_path, "wb") as err:
            proc = subprocess.Popen(
                ["gzip", "-dc", path], stdout=out, stderr=err,
                env=dict(os.environ, HOME=VAR, USERPROFILE=VAR), start_new_session=True)
            last = 0
            while True:
                held = gate(_job_id, proc)
                rc = proc.poll()
                size = os.path.getsize(raw) if os.path.isfile(raw) else 0
                if on_progress and (size - last >= 64 * 1048576 or rc is not None):
                    on_progress(size)
                    last = size
                if rc is not None:
                    break
                time.sleep(1)
            if proc.returncode != 0:
                err_txt = ""
                try:
                    err_txt = open(err_path, "rb").read().decode("utf-8", "replace")[:300]
                except OSError:
                    pass
                raise RuntimeError(err_txt or "gzip завершился с кодом %s" % proc.returncode)
        size = os.path.getsize(raw)
        log("Распаковано %d МБ" % (size // 1048576))
        return raw, True
    except Exception:
        if proc and proc.poll() is None:
            proc.kill()
        remove_file(raw)
        raise
    finally:
        remove_file(err_path)

def run_logged(cmd, timeout, on_line=None):
    env = dict(os.environ, HOME=VAR, USERPROFILE=VAR)
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, start_new_session=True)
    chunks = []

    def reader():
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            if "home directory" in line or "Install/Create/Query" in line:
                continue
            chunks.append(line)
            log(line)
            if on_line:
                try:
                    on_line(line)
                except Exception:
                    pass

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        rc = _wait_proc(proc, timeout)
    finally:
        if proc.poll() is None:
            signal_tree(proc, signal.SIGCONT)
            signal_tree(proc, signal.SIGKILL)
        thread.join(2)
    return rc, "\n".join(chunks)

def smb_put(unc, user, password, local, filename):
    host, share, subs = parse_unc(unc)
    remote = "/".join(subs + [filename]) if subs else filename
    log("smbclient put %s -> //%s/%s/%s" % (os.path.basename(local), host, share, remote))
    rc, clean, raw = smb_run(host, share, user, password, 'put "%s" "%s"' % (local, remote))
    if rc != 0 or "NT_STATUS_" in raw:
        raise RuntimeError(clean or "smbclient не записал файл")

def sql_exec(host, port, user, password, query, timeout=7200):
    sqlcmd = sqlcmd_bin()
    if not sqlcmd:
        raise RuntimeError("sqlcmd не найден в пакете")
    cmd = [sqlcmd, "-S", "%s,%s" % (host, port), "-U", user, "-P", password,
           "-C", "-l", "30", "-b", "-s", "|", "-W", "-h", "-1", "-y", "0", "-Q", query]
    env = dict(os.environ, HOME=VAR, USERPROFILE=VAR)
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, start_new_session=True)
    chunks = []

    def reader():
        for line in proc.stdout:
            chunks.append(line.rstrip("\n"))

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        rc = _wait_proc(proc, timeout)
    finally:
        if proc.poll() is None:
            signal_tree(proc, signal.SIGCONT)
            signal_tree(proc, signal.SIGKILL)
        thread.join(2)
    return rc, "\n".join(chunks).strip()

def parse_filelist(text):
    rows = []
    for line in (text or "").splitlines():
        parts = [x.strip() for x in line.split("|")]
        if len(parts) < 3:
            continue
        kind = parts[2].upper()
        if kind not in ("D", "L"):
            continue
        logical = parts[0]
        if not logical or logical.lower() == "logicalname":
            continue
        rows.append((logical, kind))
    return rows

def restore_job(job):
    job = open_task(job)
    bak = os.path.realpath(job.get("bak") or "")
    if not bak.startswith("/volume") or not os.path.isfile(bak):
        raise RuntimeError("файл копии недоступен")
    if not (bak.lower().endswith(".bak") or bak.lower().endswith(".bak.gz")):
        raise RuntimeError("файл копии недоступен")
    host = job.get("host") or ""
    port = str(job.get("port") or "1433")
    user = job.get("user") or ""
    password = job.get("pass") or ""
    dbname = job.get("dbname") or ""
    task_id = job.get("task_id") or ""
    sql_dir = (job.get("sql_dir") or r"C:\SQLBackups").rstrip("\\/")
    ident = sql_ident(dbname)
    local = None
    temporary = False
    uploaded = False
    filename = ""
    pct_rx = re.compile(r"(\d+)\s*(?:проц|percent)", re.I)

    def progress(percent, phase, message):
        set_status(running=True, task_id=task_id, db=dbname, percent=percent, phase=phase, message=message)

    try:
        progress(2, "prepare", "Подготовка восстановления %s" % dbname)
        use_log(task_id)
        update_task_result(task_id, "run", "Восстановление")
        log("=== Восстановление %s на %s ===" % (os.path.basename(bak), host))
        progress(8, "unpack", "Распаковка архива")
        def on_unpack(size):
            progress(8, "unpack", "Распаковка, %d МБ" % (size // 1048576))
        local, temporary = unpack_archive(bak, on_unpack)
        filename = os.path.basename(local)
        if not filename.lower().endswith(".bak"):
            filename += ".bak"
        copied = os.path.getsize(local) // 1048576 if os.path.isfile(local) else 0
        progress(15, "copy", "Копирование %d МБ на Microsoft SQL Server" % copied)
        smb_put(job.get("smb_share") or "", job.get("smb_user") or "", job.get("smb_pass") or "", local, filename)
        uploaded = True
        progress(28, "restore", "Чтение состава копии")
        remote = win_join(sql_dir, filename)
        code, out = sql_exec(host, port, user, password,
                             "RESTORE FILELISTONLY FROM DISK = N'%s'" % remote.replace("'", "''"), timeout=600)
        log(out[-1500:] if out else "FILELISTONLY без вывода")
        if code != 0:
            raise RuntimeError("FILELISTONLY завершился с кодом %s" % code)
        files = parse_filelist(out)
        if not files:
            raise RuntimeError("Не удалось прочитать состав копии")
        moves = []
        data_i = 0
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", dbname) or "db"
        for logical, kind in files:
            if kind == "L":
                ext = "_log.ldf"
            elif data_i == 0:
                ext = ".mdf"
                data_i += 1
            else:
                ext = "_%d.ndf" % data_i
                data_i += 1
            dest = sql_dir + "\\" + safe + ext
            moves.append("MOVE N'%s' TO N'%s'" % (logical.replace("'", "''"), dest.replace("'", "''")))
        disk = remote.replace("'", "''")
        batch = (
            "IF DB_ID(N'%s') IS NOT NULL ALTER DATABASE [%s] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
            "RESTORE DATABASE [%s] FROM DISK = N'%s' WITH %s, REPLACE, STATS = 10; "
            "IF DB_ID(N'%s') IS NOT NULL ALTER DATABASE [%s] SET MULTI_USER;"
        ) % (ident.replace("'", "''"), ident, ident, disk, ", ".join(moves), ident.replace("'", "''"), ident)
        log("RESTORE DATABASE [%s]" % ident)
        progress(30, "restore", "Восстановление %s" % dbname)
        sqlcmd = sqlcmd_bin()
        if not sqlcmd:
            raise RuntimeError("sqlcmd не найден в пакете")

        def on_line(line):
            found = pct_rx.search(line or "")
            if not found:
                return
            percent = 30 + int(int(found.group(1)) * 0.65)
            progress(percent, "restore", "Восстановление %s — %s%%" % (dbname, found.group(1)))

        cmd = [sqlcmd, "-S", "%s,%s" % (host, port), "-U", user, "-P", password,
               "-C", "-l", "30", "-b", "-Q", batch]
        code, out = run_logged(cmd, 7200, on_line)
        if code != 0:
            raise RuntimeError("RESTORE завершился с кодом %s" % code)
        log("Восстановление завершено: %s на %s" % (dbname, host))
        notify("Восстановление завершено: %s на %s" % (dbname, host))
        if temporary:
            remove_file(local)
            temporary = False
        if uploaded and filename:
            smb_del(job.get("smb_share") or "", job.get("smb_user") or "", job.get("smb_pass") or "", filename)
            uploaded = False
        set_status(running=False, task_id=task_id, db=dbname, percent=100, phase="done",
                   message="Восстановление завершено: %s" % dbname)
        update_task_result(task_id, "ok", "Восстановление завершено")
    finally:
        ignore_control()
        clear_control(task_id)
        if temporary:
            remove_file(local)
        if uploaded and filename:
            try:
                smb_del(job.get("smb_share") or "", job.get("smb_user") or "", job.get("smb_pass") or "", filename)
            except Exception as e:
                log("Не удалось удалить временный файл на сервере: %s" % e)

def book_name(task):
    raw = task.get("file_prefix") or ("job" + re.sub(r"\D", "", str(task.get("id") or ""))[-12:])
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(raw))[:40] or "job"
    return safe + ".mssqlbackup.json"


def _stamp_of(name):
    found = re.search(r"_(\d{8})_(\d{6})\.bak", name)
    if not found:
        return "", name
    ymd, hms = found.group(1), found.group(2)
    label = "%s.%s.%s %s:%s" % (ymd[6:8], ymd[4:6], ymd[0:4], hms[0:2], hms[2:4])
    return ymd + hms, label


def collect_archives(folder, task):
    rows = []
    if not folder or not os.path.isdir(folder):
        return rows
    dbs = list(task.get("dbs") or [])
    safe_dbs = [re.sub(r"[^A-Za-z0-9_.-]", "_", db) for db in dbs]
    try:
        names = os.listdir(folder)
    except OSError:
        return rows
    for name in names:
        low = name.lower()
        if not (low.endswith(".bak") or low.endswith(".bak.gz")):
            continue
        matched = ""
        for db, safe in zip(dbs, safe_dbs):
            if name.startswith(safe + "_"):
                matched = db
                break
        if dbs and not matched:
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        stamp, label = _stamp_of(name)
        rows.append({
            "file": name,
            "db": matched,
            "label": label,
            "size": os.path.getsize(path),
            "stamp": stamp,
        })
    rows.sort(key=lambda item: item.get("stamp") or "", reverse=True)
    return rows


def _task_from_disk(task):
    tid = str(task.get("id") or "")
    try:
        with open(TASKS, encoding="utf-8") as handle:
            tasks = json.load(handle)
    except Exception:
        return dict(task)
    for item in tasks:
        if str(item.get("id")) == tid:
            return item
    return dict(task)


_SECRET = ("user", "pass", "cluster_user", "cluster_pass", "smb_user", "smb_pass")
_prepared = False
# Один ключ во всех копиях пакета: файл не читается блокнотом, но открывается на любом NAS.
_BOOK_SECRET = b"ip-ermakov.mssql-task-book.v1"


def book_key():
    return hashlib.sha256(_BOOK_SECRET).digest()


def _key_candidates():
    keys = [book_key()]
    path = os.path.join(VAR, "book.key")
    try:
        if os.path.isfile(path) and os.path.getsize(path) >= 32:
            local = open(path, "rb").read()[:32]
            if local not in keys:
                keys.append(local)
    except OSError:
        pass
    return keys


def seal_task(task):
    out = dict(task or {})
    key = book_key()
    for name in _SECRET:
        value = out.get(name)
        if value in (None, "", "********"):
            continue
        text = str(value)
        if text.startswith("enc1."):
            continue
        try:
            out[name] = "enc1." + lic.aes_seal(text, key)
        except Exception:
            pass
    return out


def open_task(task):
    out = dict(task or {})
    keys = None
    for name in _SECRET:
        value = str(out.get(name) or "")
        if not value.startswith("enc1."):
            continue
        if keys is None:
            keys = _key_candidates()
        plain = None
        token = value[5:]
        for key in keys:
            try:
                plain = lic.aes_open(token, key)
            except Exception:
                plain = None
            if plain is not None:
                break
        out[name] = plain if plain is not None else ""
    return out


def secrets_opened(raw, opened):
    for name in _SECRET:
        token = str((raw or {}).get(name) or "")
        if token.startswith("enc1.") and not str((opened or {}).get(name) or ""):
            return False
    return True


def normalize_tasks(tasks):
    out = []
    changed = False
    for task in tasks:
        dbs = [str(db).strip() for db in (task.get("dbs") or []) if str(db).strip()]
        if len(dbs) <= 1:
            if list(task.get("dbs") or []) != dbs:
                task = dict(task)
                task["dbs"] = dbs
                changed = True
            out.append(task)
            continue
        changed = True
        for index, db in enumerate(dbs):
            item = dict(task)
            item["dbs"] = [db]
            if index:
                item["id"] = "%s_%s" % (task.get("id"), index)
                item["name"] = "%s — %s" % (task.get("name") or "Задание", db)
                item["file_prefix"] = "job" + re.sub(r"\D", "", str(item["id"]))[-12:]
                item["last_status"] = ""
                item["last_run"] = ""
                item["last_message"] = ""
            out.append(item)
    return out, changed


def _save_tasks(tasks):
    os.makedirs(VAR, exist_ok=True)
    lock = open(TASKS + ".lock", "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        tmp = "%s.%s.tmp" % (TASKS, os.getpid())
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(tasks, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, TASKS)
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def prepare_store():
    global _prepared
    if _prepared:
        return
    try:
        with open(TASKS, encoding="utf-8") as handle:
            tasks = json.load(handle)
    except Exception:
        _prepared = True
        return
    if not isinstance(tasks, list):
        _prepared = True
        return
    tasks, changed = normalize_tasks(tasks)
    if changed:
        try:
            _save_tasks(tasks)
        except Exception:
            pass
    for task in tasks:
        try:
            write_task_book(open_task(task))
        except Exception:
            pass
    _prepared = True


def write_task_book(task):
    folder = os.path.realpath(task.get("nas_dir") or "")
    if not folder.startswith("/volume"):
        return ""
    fresh = _task_from_disk(task)
    if not fresh.get("nas_dir"):
        fresh["nas_dir"] = folder
    if not fresh.get("file_prefix"):
        fresh["file_prefix"] = task.get("file_prefix") or ("job" + re.sub(r"\D", "", str(fresh.get("id") or ""))[-12:])
    os.makedirs(folder, exist_ok=True)
    payload = {
        "kind": "synology-mssql-backup-task",
        "version": 3,
        "task": seal_task(fresh),
        "archives": collect_archives(folder, fresh),
    }
    dest = os.path.join(folder, book_name(fresh))
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, dest)
    log("Файл задания записан рядом с копиями: %s (%s)" % (os.path.basename(dest), len(payload["archives"])))
    return dest


def read_books(folder):
    folder = os.path.realpath(folder or "")
    if not folder.startswith("/volume") or not os.path.isdir(folder):
        return []
    found = []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    for name in names:
        if not name.endswith(".mssqlbackup.json"):
            continue
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception:
            continue
        if isinstance(data, dict) and data.get("kind") == "synology-mssql-backup-task" and isinstance(data.get("task"), dict):
            found.append(data)
    return found


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--restore":
        req = sys.argv[2]
        task_id = ""
        held_run = False
        try:
            with open(req, encoding="utf-8") as f:
                job = json.load(f)
            task_id = job.get("task_id") or ""
            use_log(task_id)
            if task_id:
                if not mark_running(task_id):
                    log("Задание уже выполняется, восстановление не запущено")
                    return 1
                held_run = True
                clear_control(task_id)
            try:
                restore_job(job)
                return 0
            except JobStopped:
                log("Копирование отменено")
                notify("Восстановление отменено")
                update_task_result(task_id, "cancel", "Отменено")
                set_status(running=False, task_id=task_id, percent=0, phase="cancel", message="Отменено")
                return 0
            finally:
                clear_control(task_id)
                if held_run:
                    clear_running(task_id)
        except Exception as e:
            log("Ошибка восстановления: %s" % e)
            notify("Ошибка восстановления: %s" % e)
            update_task_result(task_id, "error", "Ошибка восстановления: %s" % e)
            set_status(running=False, task_id=task_id, percent=0, phase="error", message="Ошибка восстановления: %s" % e)
            return 1
        finally:
            remove_file(req)
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        with open(TASKS, encoding="utf-8") as f:
            tasks = json.load(f)
    except Exception as e:
        log("Нет задач: %s" % e)
        return 1
    rc = 0
    for task in tasks:
        if only and str(task.get("id")) != only:
            continue
        name = task.get("name") or task.get("host") or "task"
        task = open_task(task)
        dbs = task.get("dbs") or []
        use_log(task.get("id"))
        if not mark_running(task.get("id")):
            log("Задание «%s» уже выполняется, повторный запуск пропущен" % name)
            continue
        try:
            clear_control(task.get("id"))
            log("=== Задача %s ===" % name)
            update_task_result(task.get("id"), "run", "Выполняется")
            set_status(running=True, task_id=task.get("id"), percent=0, phase="start", message="Запуск «%s»" % name)
            task_rc = 0
            cancelled = False
            if not dbs:
                task_rc = 1
                log("В задаче нет баз")
            for i, db in enumerate(dbs):
                try:
                    backup_one(task, db, i, len(dbs) or 1)
                except JobStopped:
                    cancelled = True
                    break
                except Exception as e:
                    task_rc = 1
                    log("Ошибка %s: %s" % (db, e))
            if cancelled:
                log("Копирование отменено")
                notify("Задание «%s» отменено" % name)
                update_task_result(task.get("id"), "cancel", "Отменено")
                set_status(running=False, task_id=task.get("id"), percent=0, phase="cancel", message="Отменено")
            elif task_rc:
                rc = 1
                log("Готово с ошибками")
                notify("Задание «%s»: готово с ошибками" % name)
                update_task_result(task.get("id"), "error", "Готово с ошибками")
                set_status(running=False, task_id=task.get("id"), percent=100, phase="error", message="Готово с ошибками")
            else:
                log("Готово без ошибок")
                notify("Задание «%s»: готово без ошибок" % name)
                update_task_result(task.get("id"), "ok", "Готово без ошибок")
                set_status(running=False, task_id=task.get("id"), percent=100, phase="done", message="Готово без ошибок")
            try:
                write_task_book(task)
            except Exception as e:
                log("Не удалось записать файл задания рядом с копиями: %s" % e)
        finally:
            clear_control(task.get("id"))
            clear_running(task.get("id"))
    return rc

if __name__ == "__main__":
    sys.exit(main())
