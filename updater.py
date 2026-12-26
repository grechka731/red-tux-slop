#!/usr/bin/env python3
"""Safe modular auto-updater for Red Tux Slop launcher & pengvin-4650g fork.

Supports GitLab, Codeberg, GitHub, Radicle, plain git remotes, and optional JSON manifest URLs.
Never touches stock PengVIn, user saves, or config.toml.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

FORK_ROOT = Path(__file__).resolve().parent
LAUNCHER_PATH = FORK_ROOT / "launcher.py"
SRC_DIR = FORK_ROOT / "src"
CONFIG_PATH = Path.home() / ".config/pengvin-4650g/updater.json"
LAUNCHER_VERSION = "0.5.0"

DEFAULT_CONFIG = {
    "provider": "gitlab",
    "launcher_repo": "",
    "fork_repo": "",
    "manifest_url": "",
    "branch": "main",
    "auto_check": False,
}


@dataclass
class CheckResult:
    ok: bool
    summary: str
    launcher_update: bool = False
    fork_update: bool = False
    launcher_remote: str = ""
    fork_remote: str = ""
    fork_local: str = ""


def load_updater_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update({k: data[k] for k in DEFAULT_CONFIG if k in data})
        except Exception:
            pass
    return cfg


def save_updater_config(cfg: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    clean = {k: cfg.get(k, DEFAULT_CONFIG[k]) for k in DEFAULT_CONFIG}
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)


def local_fork_commit() -> str:
    if not (SRC_DIR / ".git").exists():
        return "не git"
    try:
        return subprocess.check_output(
            ["git", "-C", str(SRC_DIR), "rev-parse", "--short=10", "HEAD"],
            text=True,
            timeout=5,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return "неизвестно"


def _ls_remote(repo_url: str, branch: str) -> str:
    repo_url = repo_url.strip()
    if not repo_url:
        return ""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    out = subprocess.check_output(
        ["git", "ls-remote", repo_url, f"refs/heads/{branch}"],
        text=True,
        timeout=15,
        stderr=subprocess.STDOUT,
        env=env,
    ).strip()
    if not out:
        return ""
    return out.splitlines()[0].split()[0][:10]


def _fetch_json(url: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"RedTuxSlop-Updater/{LAUNCHER_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_updates(cfg: dict | None = None) -> CheckResult:
    cfg = cfg if cfg is not None else load_updater_config()
    branch = (cfg.get("branch") or "main").strip()
    manifest_url = (cfg.get("manifest_url") or "").strip()
    launcher_repo = (cfg.get("launcher_repo") or "").strip()
    fork_repo = (cfg.get("fork_repo") or "").strip()
    local_commit = local_fork_commit()

    if not manifest_url and not launcher_repo and not fork_repo:
        return CheckResult(
            ok=True,
            summary=(
                "Удалённый репозиторий ещё не задан.\n"
                "Когда зальёшь код на GitLab / Codeberg / Radicle — укажи URL выше "
                "и нажми «Проверить»."
            ),
            fork_local=local_commit,
        )

    notes: list[str] = []
    l_upd = False
    f_upd = False
    l_rem = ""
    f_rem = ""

    if manifest_url:
        try:
            data = _fetch_json(manifest_url)
            l_rem = str(data.get("launcher_version", "")).strip()
            f_rem = str(data.get("fork_commit", "")).strip()[:10]
            if l_rem and l_rem != LAUNCHER_VERSION:
                l_upd = True
                notes.append(f"Лаунчер: {LAUNCHER_VERSION} → {l_rem}")
            else:
                notes.append(f"Лаунчер: актуален ({LAUNCHER_VERSION})")
            if f_rem and local_commit and not local_commit.startswith(f_rem):
                f_upd = True
                notes.append(f"Форк: {local_commit} → {f_rem}")
            elif f_rem:
                notes.append(f"Форк: актуален ({local_commit})")
            extra = str(data.get("notes", "")).strip()
            if extra:
                notes.append(f"Заметка: {extra}")
        except (urllib.error.URLError, json.JSONDecodeError, OSError) as e:
            return CheckResult(ok=False, summary=f"Ошибка манифеста: {e}", fork_local=local_commit)
    else:
        if launcher_repo:
            try:
                l_rem = _ls_remote(launcher_repo, branch)
                notes.append(f"Лаунчер ({branch}): {l_rem or 'ветка не найдена'}")
                l_upd = bool(l_rem)
            except Exception as e:
                notes.append(f"Лаунчер: ошибка проверки ({e})")
        if fork_repo:
            try:
                f_rem = _ls_remote(fork_repo, branch)
                if f_rem and local_commit and not local_commit.startswith(f_rem):
                    f_upd = True
                    notes.append(f"Форк: есть обновление ({local_commit} → {f_rem})")
                elif f_rem:
                    notes.append(f"Форк: актуален ({local_commit})")
                else:
                    notes.append(f"Форк: ветка {branch} не найдена")
            except Exception as e:
                notes.append(f"Форк: ошибка проверки ({e})")

    return CheckResult(
        ok=True,
        summary="\n".join(notes),
        launcher_update=l_upd,
        fork_update=f_upd,
        launcher_remote=l_rem,
        fork_remote=f_rem,
        fork_local=local_commit,
    )


def update_launcher_from_url(url: str) -> tuple[bool, str]:
    """Downloads launcher.py to temp file, compiles to verify syntax, backs up old, swaps atomically."""
    url = url.strip()
    if not url:
        return False, "Не указан URL для скачивания launcher.py."
    if not (url.startswith("https://") or url.startswith("http://")):
        return False, "Поддерживаются только http:// / https:// URL."
    tmp = LAUNCHER_PATH.with_suffix(".py.new")
    bak = LAUNCHER_PATH.with_suffix(".py.bak")
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": f"RedTuxSlop-Updater/{LAUNCHER_VERSION}"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
        if len(raw) < 2000 or b"LauncherWindow" not in raw:
            return False, "Скачанный файл не похож на launcher.py — обновление отменено."
        tmp.write_bytes(raw)
        subprocess.check_call([sys.executable, "-m", "py_compile", str(tmp)])
        if LAUNCHER_PATH.exists():
            shutil.copy2(LAUNCHER_PATH, bak)
        os.chmod(tmp, 0o755)
        os.replace(tmp, LAUNCHER_PATH)
        return True, "Лаунчер обновлён (резервная копия: launcher.py.bak). Перезапусти redtux."
    except Exception as e:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        return False, f"Ошибка обновления лаунчера: {e}"


def update_fork_git(cfg: dict | None = None) -> tuple[bool, str]:
    """Safely fetches fork_repo into local git repo without touching saves or config.toml."""
    cfg = cfg if cfg is not None else load_updater_config()
    fork_repo = (cfg.get("fork_repo") or "").strip()
    branch = (cfg.get("branch") or "main").strip()
    if not fork_repo:
        return False, "Сначала укажи fork_repo (GitLab / Codeberg / Radicle URL)."
    if not (SRC_DIR / ".git").exists():
        return False, f"Не найден git-репозиторий: {SRC_DIR}"
    try:
        dirty = subprocess.check_output(
            ["git", "-C", str(SRC_DIR), "status", "--porcelain"],
            text=True,
            timeout=5,
        ).strip()
        if dirty:
            return False, (
                "В src/ есть незакоммиченные локальные правки.\n"
                "Сначала закоммить их или сделай git stash, чтобы обновление не затёрло код."
            )
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        subprocess.check_call(
            ["git", "-C", str(SRC_DIR), "fetch", fork_repo, branch],
            env=env,
            timeout=60,
        )
        subprocess.check_call(
            ["git", "-C", str(SRC_DIR), "merge", "--ff-only", "FETCH_HEAD"],
            env=env,
            timeout=15,
        )
        return True, f"Исходники обновлены до {local_fork_commit()}. Теперь нужно пересобрать бинарник."
    except Exception as e:
        return False, f"Ошибка обновления форка: {e}"


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "check":
        res = check_updates()
        print(res.summary)
        return 0 if res.ok else 1
    cfg = load_updater_config()
    print(f"Red Tux Slop updater v{LAUNCHER_VERSION}")
    print(f"config:   {CONFIG_PATH}")
    print(f"provider: {cfg['provider']}")
    print(f"branch:   {cfg['branch']}")
    print(f"fork:     {local_fork_commit()}")
    print(f"launcher_repo: {cfg['launcher_repo'] or '(не задан)'}")
    print(f"fork_repo:     {cfg['fork_repo'] or '(не задан)'}")
    print(f"manifest_url:  {cfg['manifest_url'] or '(не задан)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
