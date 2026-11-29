#!/usr/bin/env python3
"""NAS: обмін результатами оновлення архіву НПА з приватним репозиторієм npa-vkhid.

Автор: В'ячеслав Плескач.

  vkhid.py pryiniaty   — перенести позначки «надіслано» з npa-vkhid (nadislano/<день>.txt)
                         у теки днів out_v41/legacy/<день>/.nadislano
  vkhid.py vidpravyty  — надіслати в npa-vkhid завершені дні, яких там ще немає
                         (dni/<день>/manifest.json, zmineni/…, zhurnaly/…), і поточний стан (stan/)
  vkhid.py test        — перевірити доступ: клон, тестовий коміт test/nas_<час>.txt, push

Пише лише в npa-vkhid. Архів (npa-arkhiv) і репозиторій npa-redaktsii не змінює.
Ключ доступу — файл <дані>/.secrets/gh_token (fine-grained token лише на npa-vkhid).
"""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

DATA = Path(os.environ.get("NPA_DATA", "/data"))
LEG = DATA / "out_v41" / "legacy"
VK = DATA / "vkhid"
TOKEN = DATA / ".secrets" / "gh_token"
URL = os.environ.get("NPA_VKHID_URL", "https://github.com/viacheslavpleskach-cpu/npa-vkhid")
DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
ZHURNALY = ("steps.json", "env.json", "http_requests.jsonl")


def git(*args: str, cwd: Path | None = VK) -> str:
    helper = f'!f() {{ echo username=x-access-token; printf "password=%s\\n" "$(cat {TOKEN})"; }}; f'
    cmd = ["git", "-c", "credential.helper=", "-c", f"credential.helper={helper}", *args]
    res = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if res.returncode != 0:
        raise SystemExit(f"git {' '.join(args)}: помилка {res.returncode}\n{res.stderr.strip()}")
    return res.stdout


def ensure_clone() -> None:
    if not TOKEN.is_file() or not TOKEN.read_text(encoding="utf-8").strip():
        raise SystemExit(f"Немає ключа доступу {TOKEN}")
    if not (VK / ".git").exists():
        git("clone", "-q", URL, str(VK), cwd=DATA)
    git("pull", "-q", "--rebase", "origin", "main")


def push(message: str) -> bool:
    git("add", "-A")
    if git("status", "--porcelain").strip():
        git("commit", "-q", "-m", message)
    if not int(git("rev-list", "--count", "origin/main..HEAD").strip() or 0):
        return False
    try:
        git("push", "-q", "origin", "main")
    except SystemExit:
        git("pull", "-q", "--rebase", "origin", "main")
        git("push", "-q", "origin", "main")
    return True


def pryiniaty() -> int:
    ensure_clone()
    n = 0
    src = VK / "nadislano"
    for f in sorted(src.glob("*.txt")) if src.is_dir() else []:
        d = LEG / f.stem
        if DAY_RE.fullmatch(f.stem) and (d / "manifest.json").is_file() and not (d / ".nadislano").exists():
            (d / ".nadislano").write_text(f.read_text(encoding="utf-8").strip() + "\n", encoding="utf-8")
            n += 1
            print(f"  {f.stem}: позначено надісланим")
    print(f"Позначок «надіслано» з npa-vkhid: {n}")
    return 0


def safe_extract(zip_path: Path, dst: Path) -> int:
    n = 0
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = info.filename
            if info.is_dir():
                continue
            if name.startswith("/") or "\\" in name or ".." in Path(name).parts or ":" in name:
                raise SystemExit(f"{zip_path}: недозволений шлях у архіві: {name}")
            target = dst / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as s, target.open("wb") as t:
                shutil.copyfileobj(s, t)
            n += 1
    return n


def vidpravyty() -> int:
    ensure_clone()
    try:
        stan = json.loads((LEG / "stan.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stan = {"dni": {}}
    sent = []
    for d in sorted(LEG.iterdir()) if LEG.is_dir() else []:
        if not (d.is_dir() and DAY_RE.fullmatch(d.name) and (d / "manifest.json").is_file()):
            continue
        if (d / ".nadislano").exists():
            continue  # уже надіслано в npa-redaktsii (зокрема дні, перенесені з ПК)
        if stan.get("dni", {}).get(d.name, {}).get("status") != "zaversheno":
            continue
        dst = VK / "dni" / d.name
        if (dst / "manifest.json").exists():
            continue
        dst.mkdir(parents=True, exist_ok=True)
        n = safe_extract(d / "zmineni.zip", dst / "zmineni") if (d / "zmineni.zip").exists() else 0
        zh = dst / "zhurnaly"
        zh.mkdir(exist_ok=True)
        for p in sorted(d.iterdir()):
            if p.is_file() and (p.suffix == ".txt" or p.name in ZHURNALY):
                shutil.copy2(p, zh / p.name)
        shutil.copy2(d / "manifest.json", dst / "manifest.json")
        sent.append(f"{d.name} ({n} файлів)")
    (VK / "stan").mkdir(exist_ok=True)
    for name in ("progres.txt", "stan.json", "journal.txt"):
        if (LEG / name).is_file():
            shutil.copy2(LEG / name, VK / "stan" / name)
    msg = ("NAS: дні " + ", ".join(sent)) if sent else "NAS: стан"
    pushed = push(msg)
    print(f"У npa-vkhid: {msg}" if pushed else "У npa-vkhid нових даних немає")
    return 0


def test() -> int:
    ensure_clone()
    t = VK / "test"
    t.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    (t / f"nas_{stamp}.txt").write_text(f"Перевірка доступу з NAS {stamp}\n", encoding="utf-8")
    push(f"NAS: перевірка доступу {stamp}")
    print("OK: клон, коміт і push у npa-vkhid працюють; коміт", git("rev-parse", "--short", "HEAD").strip())
    return 0


if __name__ == "__main__":
    cmds = {"pryiniaty": pryiniaty, "vidpravyty": vidpravyty, "test": test}
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        raise SystemExit("Використання: vkhid.py pryiniaty | vidpravyty | test")
    sys.exit(cmds[sys.argv[1]]())
