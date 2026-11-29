#!/usr/bin/env python3
"""Щоденне автоматичне оновлення архіву npa-redaktsii на ПК власника (Планувальник завдань Windows).

Автор: В'ячеслав Плескач.

Запускається завданням «npa-onovlennia» через 5 хв після входу в Windows або розблокування.
Раз на добу:
1. якщо всі попередні результати вже надіслано в репозиторій — оновлює з GitHub скрипти, картки і
   тексти з позначкою api_text_issue (щоб робоча копія збігалася з репозиторієм);
2. раз на 7 днів — sync --changed (нові редакції);
3. порція заміни старих текстів: verify --nreg <акт> --repair --include-legacy по актах у порядку
   perelik_aktiv.csv, у межах денного бюджету 150 MiB (заміна — лише за збігу змісту, v4.1.8);
4. змінені файли дня → out_v41\\legacy\\<дата>\\zmineni.zip + manifest.json; прогрес → progres.txt;
5. сповіщення Windows: «напишіть "готово" в чаті Claude».
Якщо порцію дня вже завершено — одразу виходить. Перерваний запуск продовжується під час наступного
входу того самого дня (зміни дня накопичуються від стану на початок дня).

Запити — лише data.rada.gov.ua (User-Agent: OpenData, паузи 5–7 с) і читання GitHub. Push не робить.
"""
import base64
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
OWNER_REPO = "viacheslavpleskach-cpu/npa-redaktsii"
GH_API = f"https://api.github.com/repos/{OWNER_REPO}/"
GH_RAW = f"https://raw.githubusercontent.com/{OWNER_REPO}/"
OLD_COPIES = ["995_j67", "2201-20", "3604-20", "v0011740-14"]
WEEKLY_DAYS = 7
LOCK_STALE_S = 4 * 3600


def find_archive() -> Path:
    home = Path.home()
    cands = [os.environ.get("NPA_ARKHIV")] if os.environ.get("NPA_ARKHIV") else []
    cands += [HERE.parent / "npa-arkhiv", HERE.parent.parent / "npa-arkhiv",
              home / "Documents" / "npa_full" / "npa-arkhiv", home / "npa-arkhiv"]
    for c in cands:
        p = Path(c)
        if (p / ".npa_arkhiv.json").exists() and (p / "skrypty" / "sync_api_v4_1.py").exists():
            return p
    raise SystemExit("Не знайдено робочий архів npa-arkhiv (з позначкою .npa_arkhiv.json).")


ARCH = find_archive()
ROOT_OUT = ARCH.parent / "out_v41" / "legacy"
TODAY = dt.date.today().isoformat()
DAY = ROOT_OUT / TODAY
STATE = ROOT_OUT / "stan.json"
PROGRESS = ROOT_OUT / "progres.txt"
LOCK = ROOT_OUT / ".lock"
STEPS: list[dict] = []


class Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, s):
        for st in self.streams:
            try:
                st.write(s)
                st.flush()
            except Exception:  # noqa: BLE001
                pass

    def flush(self):
        for st in self.streams:
            try:
                st.flush()
            except Exception:  # noqa: BLE001
                pass


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"dni": {}}


def save_state(st: dict) -> None:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STATE)


def notify(title: str, text: str) -> None:
    """Сповіщення Windows (toast); якщо не вдалося — вікно повідомлення, яке не блокує роботу."""
    if os.name != "nt":
        print(f"[сповіщення] {title}: {text}")
        return
    t = title.replace("'", "''")
    x = text.replace("'", "''")
    ps = (
        "$ErrorActionPreference='Stop';"
        "try {"
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "$tpl = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$n = $tpl.GetElementsByTagName('text');"
        f"$n.Item(0).AppendChild($tpl.CreateTextNode('{t}')) > $null;"
        f"$n.Item(1).AppendChild($tpl.CreateTextNode('{x}')) > $null;"
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($tpl);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show($toast)"
        "} catch {"
        "Add-Type -AssemblyName System.Windows.Forms;"
        f"[System.Windows.Forms.MessageBox]::Show('{x}', '{t}') > $null"
        "}"
    )
    enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    try:
        subprocess.Popen(["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-EncodedCommand", enc],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as exc:
        print(f"Сповіщення не показано: {exc}")


def gh_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "npa-redaktsii-avto"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def pending_days() -> list[str]:
    if not ROOT_OUT.exists():
        return []
    return sorted(d.name for d in ROOT_OUT.iterdir()
                  if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.name) and d.name != TODAY
                  and (d / "manifest.json").exists() and not (d / ".nadislano").exists())


def pull_from_github(info) -> None:
    sha = json.loads(gh_get(GH_API + "commits/main"))["sha"]
    info["github_commit"] = sha
    for it in json.loads(gh_get(GH_API + "contents/skrypty?ref=" + sha)):
        if it["type"] == "file":
            (ARCH / it["path"]).write_bytes(gh_get(GH_RAW + sha + "/" + it["path"]))
    restored = []
    for d in sorted((ARCH / "akty").iterdir()):
        if not d.is_dir():
            continue
        rel = f"akty/{d.name}/kartka.json"
        try:
            data = gh_get(GH_RAW + sha + "/" + urllib.parse.quote(rel))
        except Exception as exc:  # noqa: BLE001
            print(f"  {rel}: не отримано з GitHub ({exc}); залишено локальну")
            continue
        (ARCH / rel).write_bytes(data)
        for e in json.loads(data.decode("utf-8")).get("redaktsii", []):
            if e.get("api_text_issue") and e.get("text_status") != "verified":
                trel = f"akty/{d.name}/red/{e['ed']}.txt"
                (ARCH / trel).write_bytes(gh_get(GH_RAW + sha + "/" + urllib.parse.quote(trel)))
                restored.append(trel)
    info["restored_from_github"] = restored
    print(f"З GitHub ({sha[:7]}): скрипти, картки; тексти з api_text_issue: {len(restored)}")


def run(name, args, timeout=3 * 3600):
    started = time.time()
    log = DAY / f"{len(list(DAY.glob('*.txt'))) + 1:03d}_{name}.txt"
    with log.open("w", encoding="utf-8") as f:
        f.write(f"$ {' '.join(map(str, args))}\n\n")
        f.flush()
        try:
            code = subprocess.run([str(a) for a in args], cwd=ARCH, stdout=f, stderr=subprocess.STDOUT,
                                  env=ENV, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            code = "TIMEOUT"
        f.write(f"\n>> exit={code}\n")
    out = log.read_text(encoding="utf-8")
    STEPS.append({"step": name, "exit": code, "seconds": int(time.time() - started), "log": log.name})
    print(f"  {name}: exit={code} ({STEPS[-1]['seconds']} с)")
    return code, out


def sync(*a):
    return [sys.executable, ARCH / "skrypty" / "sync_api_v4_1.py", "--root", ARCH,
            "--request-log", DAY / "http_requests.jsonl", *a]


def snapshot() -> dict:
    res = {}
    for d in ("akty", "dani"):
        for p in (ARCH / d).rglob("*"):
            if p.is_file():
                res[p.relative_to(ARCH).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return res


def acts_in_order() -> list[str]:
    manual = set()
    mo = ARCH / "dani" / "manual_only.json"
    if mo.exists():
        try:
            data = json.loads(mo.read_text(encoding="utf-8"))
            manual = set(data.get("akty", data) if isinstance(data, dict) else data)
        except ValueError:
            pass
    rows = list(csv.DictReader((ARCH / "perelik_aktiv.csv").open(encoding="utf-8"), delimiter=";"))
    return [r["nreg"] for r in rows if r.get("nreg") and r.get("rezhym") != "nemaie" and r["nreg"] not in manual]


def legacy_left() -> tuple[int, int]:
    """(кількість legacy_unverified, їхній обсяг у байтах) — за офлайн-перевіркою verify."""
    tmp = DAY / "verify_stan.json"
    run("verify_stan", sync("verify", "--json", tmp))
    try:
        v = json.loads(tmp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return -1, 0
    n = 0
    size = 0
    for r in v.get("akty", []) or []:
        folder = ARCH / "akty" / r.get("nreg", "").replace("/", "_")
        try:
            card = json.loads((folder / "kartka.json").read_text(encoding="utf-8"))
            issues = {e.get("ed") for e in card.get("redaktsii", []) if e.get("api_text_issue")}
        except (OSError, ValueError):
            issues = set()
        for it in r.get("items", []):
            if it.get("state") == "legacy_unverified" and it.get("ed") not in issues:
                n += 1
                p = folder / "red" / f"{it.get('ed')}.txt"
                if p.exists():
                    size += p.stat().st_size
    return n, size


def write_progress(st: dict, extra: str = "") -> None:
    d = st["dni"].get(TODAY, {})
    lines = [f"Оновлення npa-redaktsii — {dt.datetime.now():%d.%m.%Y %H:%M}",
             f"Сьогодні: замінено {d.get('fixed', 0)}, залишено старих (текст API неточний) {d.get('kept', 0)}, "
             f"не вдалося {d.get('failed', 0)}; трафік {d.get('mib', 0):.1f} / 150 MiB",
             f"Поточний акт: {d.get('current', '—')}",
             f"Залишилось перевірити старих текстів: {st.get('legacy_left', '?')} (≈ {st.get('days_left', '?')} дн.)",
             f"Не надіслано в репозиторій: {', '.join(pending_days() + ([TODAY] if d.get('status') == 'zaversheno' else [])) or '—'}"]
    if extra:
        lines.append(extra)
    PROGRESS.write_text("\n".join(lines) + "\n", encoding="utf-8")


def migrate_old_flat_results() -> None:
    """Результати ручного запуску 24.11.2026 (у корені legacy) уже надіслано — переносимо в теку дня."""
    if (ROOT_OUT / "manifest.json").exists():
        dst = ROOT_OUT / "2026-11-24-ruchnyi"
        dst.mkdir(parents=True, exist_ok=True)
        for p in list(ROOT_OUT.iterdir()):
            if p.is_file() and p.name not in ("stan.json", "progres.txt", ".lock", "journal.txt"):
                shutil.move(str(p), dst / p.name)
        (dst / ".nadislano").write_text("надіслано 24.11.2026 (commits 76781ab, c04bfe2)\n", encoding="utf-8")


def main() -> int:
    ROOT_OUT.mkdir(parents=True, exist_ok=True)
    journal = (ROOT_OUT / "journal.txt").open("a", encoding="utf-8")
    sys.stdout = Tee(sys.__stdout__, journal)
    sys.stderr = Tee(sys.__stderr__, journal)
    print(f"\n=== {dt.datetime.now():%d.%m.%Y %H:%M:%S} · архів {ARCH}")
    migrate_old_flat_results()
    st = load_state()
    day = st["dni"].get(TODAY, {})
    if day.get("status") == "zaversheno":
        print("Порцію за сьогодні вже завершено — вихід.")
        return 0
    if LOCK.exists() and time.time() - LOCK.stat().st_mtime < LOCK_STALE_S:
        print("Інший запуск ще триває (.lock) — вихід.")
        return 0
    LOCK.write_text(str(os.getpid()), encoding="utf-8")
    try:
        return work(st)
    except Exception as exc:  # noqa: BLE001
        print(f"ПОМИЛКА: {exc!r}")
        notify("НПА: помилка оновлення", "Відкрийте Claude і напишіть «готово» в чаті СДІ — я перевірю журнал.")
        return 1
    finally:
        LOCK.unlink(missing_ok=True)


def work(st: dict) -> int:
    DAY.mkdir(parents=True, exist_ok=True)
    info = {"started": dt.datetime.now().isoformat(timespec="seconds"), "arkhiv": str(ARCH)}
    day = st["dni"].setdefault(TODAY, {"status": "pochato", "fixed": 0, "kept": 0, "failed": 0, "mib": 0.0})
    save_state(st)
    base_path = DAY / "baseline.json"
    if not base_path.exists():
        if not pending_days():
            pull_from_github(info)
        else:
            print(f"Є ненадіслані результати ({', '.join(pending_days())}) — оновлення з GitHub пропущено.")
        for a in OLD_COPIES:
            p = ARCH / "akty" / a / "red" / "bez_redaktsii.txt"
            if p.exists():
                p.unlink()
        print("Рахую контрольні суми файлів даних (стан на початок дня)…")
        base_path.write_text(json.dumps(snapshot()), encoding="utf-8")
    c, out = run("version", [sys.executable, "-c", "import sys; sys.path.insert(0, r'%s'); import sync_api_v4_1 as s; "
                             "print(s.VERSION)" % (ARCH / "skrypty")])
    if not re.search(r"4\.1\.(8|9)|4\.[2-9]", out):
        raise RuntimeError("очікувалася версія синхронізатора 4.1.8 або новіша")
    n_left, size_left = legacy_left()
    st["legacy_left"] = n_left
    st["days_left"] = max(1, round(size_left / (150 * 1024 * 1024) + 0.49)) if n_left > 0 else 0
    write_progress(st)

    last_week = st.get("ostannia_tyzhneva")
    if not last_week or (dt.date.today() - dt.date.fromisoformat(last_week)).days >= WEEKLY_DAYS:
        day["current"] = "щотижнева перевірка нових редакцій (sync --changed)"
        write_progress(st)
        c, out = run("sync_changed", sync("sync", "--changed"))
        if c == 0:
            st["ostannia_tyzhneva"] = TODAY
            day["weekly"] = True
        save_state(st)

    stopped = ""
    if n_left != 0:
        for nreg in acts_in_order():
            day["current"] = nreg
            write_progress(st)
            c, out = run(f"repair_{nreg.replace('/', '_')}", sync("verify", "--nreg", nreg, "--repair", "--include-legacy"))
            f_, k_, e_ = (out.count("→ verified)"), len(re.findall(r": залишено старий текст — ", out)),
                          out.count("НЕ відновлено"))
            day["fixed"] += f_
            day["kept"] += k_
            day["failed"] += e_
            m = re.findall(r"використано локального бюджету за добу: ([\d.]+)", out)
            if m:
                day["mib"] = float(m[-1])
            save_state(st)
            if "ЗУПИНКА ЗА БЮДЖЕТОМ" in out:
                stopped = f"бюджет трафіку (акт {nreg})"
                break
            if "(зупинка: HTTP" in out or "HTTP 429" in out:
                stopped = f"портал обмежив доступ (акт {nreg})"
                break
            if e_ >= 5 and f_ + k_ == 0:
                stopped = f"портал недоступний або немає інтернету (акт {nreg}: {e_} помилок поспіль)"
                break
    stopped = stopped or ("усі старі тексти перевірено" if n_left == 0 else "усі акти оброблено")

    base = json.loads(base_path.read_text(encoding="utf-8"))
    after = snapshot()
    changed = sorted(k for k in after if base.get(k) != after[k])
    deleted = sorted(k for k in base if k not in after)
    with zipfile.ZipFile(DAY / "zmineni.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in changed:
            zf.write(ARCH / rel, rel)
    (DAY / "manifest.json").write_text(json.dumps(
        {"date": TODAY, "changed": [{"path": k, "sha256": after[k], "new": k not in base} for k in changed],
         "deleted": deleted, "stopped": stopped, "weekly_sync": bool(day.get("weekly"))},
        ensure_ascii=False, indent=1), encoding="utf-8")
    n_left, size_left = legacy_left()
    st["legacy_left"] = n_left
    st["days_left"] = max(1, round(size_left / (150 * 1024 * 1024) + 0.49)) if n_left > 0 else 0
    failed_run = ("недоступний" in stopped or "обмежив" in stopped) and "бюджет" not in stopped
    day["attempts"] = day.get("attempts", 0) + 1
    final = (not failed_run) or day["attempts"] >= 3
    day.update({"status": "zaversheno" if final else "pomylka", "current": "—", "stopped": stopped,
                "changed_files": len(changed), "finished": dt.datetime.now().isoformat(timespec="seconds")})
    save_state(st)
    (DAY / "steps.json").write_text(json.dumps(STEPS, ensure_ascii=False, indent=1), encoding="utf-8")
    (DAY / "env.json").write_text(json.dumps({**info, **day}, ensure_ascii=False, indent=1), encoding="utf-8")
    write_progress(st, f"Зупинка: {stopped}")
    msg = (f"Замінено {day['fixed']}, залишено {day['kept']}"
           + (", перевірено нові редакції" if day.get("weekly") else "")
           + f". Залишилось {n_left} (≈ {st['days_left']} дн.). Відкрийте Claude і напишіть «готово» в чаті СДІ.")
    if failed_run:
        msg = (f"Не вдалося: {stopped}. " + ("Повторю під час наступного входу в Windows." if not final
               else "Спроби на сьогодні вичерпано.") + " Можна написати «готово» в чаті СДІ — я перевірю журнал.")
        print("Помилка: " + msg)
        notify("НПА: оновлення не виконано", msg)
        return 1
    print("Готово: " + msg)
    notify("НПА: денну порцію завершено", msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
