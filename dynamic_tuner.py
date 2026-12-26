#!/usr/bin/env python3
"""Dynamic mode & VRAM Cliff Guard for PengVIn (Ryzen 5 PRO 4650G + RX 6600 8 GB).

Monitors the newest ultra CSV + sysfs GPU/CPU telemetry every 2 seconds and
switches ONLY safe, live PengVIn settings via `pengvin console set --json`
(requires `[dev] console_socket = true`). Never touches lighting/RT/upscaler
mid-game to avoid flashes or stalls. Restores baseline config.toml and OS
tuning cleanly when the game exits.
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PENGVIN_BIN = Path(os.environ.get("PENGVIN_BIN", str(Path(__file__).resolve().parent / "bin/versions/v4-unstable")))
CONFIG_FILE = Path(os.environ.get("CONFIG_FILE", str(Path.home() / ".config/pengvin-4650g/config.toml")))
STATE_DIR = Path.home() / ".local/state/pengvin-4650g"
RUNS_DIR = STATE_DIR / "runs"
STATUS_FILE = STATE_DIR / "dynamic_state.json"
LOG_FILE = STATE_DIR / "dynamic_tuner.log"
BACKUP_FILE = STATE_DIR / "config.dynamic-baseline.toml"

DGPU = Path("/sys/class/drm/card1/device")
POLL_SEC = 2.0
DOWNGRADE_HOLD_SEC = 10.0
UPGRADE_HOLD_SEC = 25.0

# Modes intentionally exclude ray_traced_lighting/upscaler/frame_generation
# so there are zero brightness flashes or pipeline stalls during gameplay.
MODE_SETTINGS: dict[str, dict[str, str]] = {
    "CRUISE": {
        "display.frame_start": "anti_lag",
        "display.texture_detail": "half",
        "display.small_objects": "fewer",
        "graphics.lod_scale": "1.0",
        "graphics.grass_lod": "0.8",
    },
    "BOOST": {
        "display.frame_start": "present_timed",
        "display.texture_detail": "half",
        "display.small_objects": "fewer",
        "graphics.lod_scale": "0.85",
        "graphics.grass_lod": "0.6",
    },
    "VRAM_GUARD": {
        "display.frame_start": "present_timed",
        "display.texture_detail": "quarter",
        "display.small_objects": "fewest",
        "graphics.lod_scale": "0.7",
        "graphics.grass_lod": "0.45",
    },
    "THERMAL_SAFE": {
        "display.frame_start": "present_timed",
        "display.texture_detail": "quarter",
        "display.small_objects": "fewest",
        "graphics.lod_scale": "0.65",
        "graphics.grass_lod": "0.4",
    },
}

MODE_SEVERITY = {"CRUISE": 0, "BOOST": 1, "VRAM_GUARD": 2, "THERMAL_SAFE": 3}


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def notify(title: str, body: str) -> None:
    if shutil.which("notify-send"):
        try:
            subprocess.Popen(
                ["notify-send", "-t", "3000", "-u", "low", title, body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass


def read_int(path: Path, default: int = 0) -> int:
    try:
        return int(path.read_text().strip())
    except Exception:
        return default


def find_hwmon(name: str, parent_hint: str | None = None) -> Path | None:
    for p in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        try:
            if (p / "name").read_text().strip() != name:
                continue
            if parent_hint and parent_hint not in os.path.realpath(p):
                continue
            return p
        except OSError:
            continue
    return None


HWMON_DGPU = find_hwmon("amdgpu", "03:00.0")
HWMON_CPU = find_hwmon("k10temp")


def read_hw() -> dict:
    vram_mib = read_int(DGPU / "mem_info_vram_used") // (1024 * 1024)
    gtt_mib = read_int(DGPU / "mem_info_gtt_used") // (1024 * 1024)
    gpu_busy = read_int(DGPU / "gpu_busy_percent")
    dgpu_junc = read_int(HWMON_DGPU / "temp2_input") / 1000.0 if HWMON_DGPU else 0.0
    dgpu_ppt = (
        read_int(HWMON_DGPU / "power1_average", -1)
        if HWMON_DGPU
        else -1
    )
    if dgpu_ppt < 0 and HWMON_DGPU:
        dgpu_ppt = read_int(HWMON_DGPU / "power1_input")
    cpu_tctl = read_int(HWMON_CPU / "temp1_input") / 1000.0 if HWMON_CPU else 0.0
    return {
        "vram_mib": vram_mib,
        "gtt_mib": gtt_mib,
        "gpu_busy": gpu_busy,
        "gpu_w": round(dgpu_ppt / 1e6, 1) if dgpu_ppt >= 0 else 0.0,
        "gpu_junc_c": round(dgpu_junc, 1),
        "cpu_tctl_c": round(cpu_tctl, 1),
    }


def read_latest_log_metrics() -> dict | None:
    log_path = RUNS_DIR / "last.log"
    if not log_path.exists():
        return None
    try:
        real = log_path.resolve()
        size = real.stat().st_size
        with real.open("rb") as f:
            f.seek(max(0, size - 262144))
            lines = f.read().decode("utf-8", "ignore").splitlines()
        out: dict = {"_file": real.name, "_mtime": real.stat().st_mtime, "fps_base": "0"}
        found = False
        for line in reversed(lines):
            if "stats: pager_vram" in line:
                for k in ("budget_skips", "outside_kib", "pressure"):
                    idx = line.find(f"{k}=")
                    if idx >= 0:
                        val = line[idx + len(k) + 1 :].split()[0]
                        out[k] = val
                found = True
                break
        if not found:
            return None
        # Estimate base FPS from latest "title frame GPU work:" if present
        for line in reversed(lines):
            if "first_to_last_per_frame_ms=" in line:
                idx = line.find("first_to_last_per_frame_ms=")
                val = line[idx + len("first_to_last_per_frame_ms=") :].split()[0]
                ms = float(val)
                if ms > 1.0:
                    out["fps_base"] = f"{1000.0 / ms:.1f}"
                break
        return out
    except Exception:
        return None


def read_latest_csv_row() -> dict | None:
    csv_files = sorted(glob.glob(str(RUNS_DIR / "*.csv")), key=os.path.getmtime)
    csv_mtime = os.path.getmtime(csv_files[-1]) if csv_files else 0.0
    log_meta = read_latest_log_metrics()
    if log_meta and log_meta.get("_mtime", 0.0) > csv_mtime + 5.0:
        return log_meta
    if not csv_files:
        return log_meta
    p = csv_files[-1]
    try:
        with open(p, "rb") as f:
            header = f.readline().decode("utf-8", "ignore").strip().split(",")
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 4096))
            lines = [ln for ln in f.read().decode("utf-8", "ignore").splitlines() if ln.strip()]
        if not lines or len(header) < 10:
            return log_meta
        last = lines[-1].split(",")
        if last[0] == "ts" or len(last) != len(header):
            return log_meta
        row = dict(zip(header, last))
        row["_file"] = os.path.basename(p)
        return row
    except OSError:
        return log_meta


def find_game_pid() -> int | None:
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
            if "pengvin" in cmd and " title " in cmd:
                return int(pid)
        except OSError:
            continue
    return None


class OsTuner:
    def __init__(self) -> None:
        self.saved_sched: dict[str, str] = {}
        self.saved_ra: dict[str, str] = {}
        self.saved_vfs: str | None = None
        self.applied = False

    def _sudo_write(self, path: str, value: str) -> bool:
        try:
            r = subprocess.run(
                ["sudo", "-n", "tee", path],
                input=(value + "\n").encode(),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
            return r.returncode == 0
        except Exception:
            return False

    def apply(self) -> None:
        if self.applied:
            return
        for dev in ("sda", "sdc"):
            sp = Path(f"/sys/block/{dev}/queue/scheduler")
            rp = Path(f"/sys/block/{dev}/queue/read_ahead_kb")
            if sp.exists():
                raw = sp.read_text().strip()
                cur = next((t.strip("[]") for t in raw.split() if t.startswith("[")), None)
                if cur and cur != "mq-deadline":
                    self.saved_sched[dev] = cur
                    self._sudo_write(str(sp), "mq-deadline")
            if rp.exists():
                cur_ra = rp.read_text().strip()
                if cur_ra.isdigit() and int(cur_ra) < 512:
                    self.saved_ra[dev] = cur_ra
                    self._sudo_write(str(rp), "512")
        vfs_p = Path("/proc/sys/vm/vfs_cache_pressure")
        if vfs_p.exists():
            cur_v = vfs_p.read_text().strip()
            if cur_v != "50":
                self.saved_vfs = cur_v
                self._sudo_write(str(vfs_p), "50")
        self.applied = True
        log("OS tuning applied (SSD mq-deadline, ra=512, vfs_cache_pressure=50)")

    def boost_pid(self, pid: int) -> None:
        if shutil.which("ionice"):
            subprocess.run(
                ["ionice", "-c", "2", "-n", "0", "-p", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )

    def restore(self) -> None:
        if not self.applied:
            return
        for dev, old in self.saved_sched.items():
            self._sudo_write(f"/sys/block/{dev}/queue/scheduler", old)
        for dev, old in self.saved_ra.items():
            self._sudo_write(f"/sys/block/{dev}/queue/read_ahead_kb", old)
        if self.saved_vfs is not None:
            self._sudo_write("/proc/sys/vm/vfs_cache_pressure", self.saved_vfs)
        self.applied = False
        log("OS tuning restored")


class DynamicController:
    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self.mode = "BOOST"
        self.applied_mode: str | None = None
        self.last_switch = 0.0
        self.fps_hist: collections.deque[float] = collections.deque(maxlen=4)
        self.last_skips: int | None = None
        self.skip_delta_hist: collections.deque[int] = collections.deque(maxlen=3)
        self.blacklisted: set[str] = set()
        self.console_ok: bool | None = None
        self.last_io_pid: int | None = None
        self.baseline_saved = False
        self.os_tuner = OsTuner()

    def save_baseline(self) -> None:
        if not self.dry_run and CONFIG_FILE.exists() and not self.baseline_saved:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(CONFIG_FILE, BACKUP_FILE)
            self.baseline_saved = True
            log(f"Baseline config saved -> {BACKUP_FILE.name}")

    def restore_baseline(self) -> None:
        if not self.dry_run and self.baseline_saved and BACKUP_FILE.exists():
            shutil.copy2(BACKUP_FILE, CONFIG_FILE)
            try:
                BACKUP_FILE.unlink()
            except OSError:
                pass
            self.baseline_saved = False
            log("Baseline config.toml restored")

    def send_settings(self, target_mode: str) -> bool:
        desired = {
            k: v
            for k, v in MODE_SETTINGS[target_mode].items()
            if k not in self.blacklisted
        }
        if not desired:
            return False
        if self.dry_run:
            log(f"[dry-run] would apply {target_mode}: {desired}")
            return True
        if not PENGVIN_BIN.exists():
            return False
        args = [str(PENGVIN_BIN), "console", "--json", "set"] + [
            f"{k}={v}" for k, v in desired.items()
        ]
        try:
            r = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
        except Exception as e:
            log(f"console error: {e}")
            return False
        if r.returncode != 0:
            if self.console_ok is not False:
                err = (r.stderr or r.stdout).strip().splitlines()[:1]
                log(f"console unavailable (restart with dev.console_socket=true): {err}")
            self.console_ok = False
            return False
        self.console_ok = True
        try:
            payload = json.loads(r.stdout.strip().splitlines()[-1])
            nxt = payload.get("next_launch") or payload.get("result", {}).get("next_launch") or []
            if nxt:
                for k in nxt:
                    self.blacklisted.add(k)
                log(f"skipping non-live keys this session: {sorted(self.blacklisted)}")
        except Exception:
            pass
        log(f"LIVE SWITCH -> {target_mode}: {desired}")
        notify(f"PengVIn Dynamic: {target_mode}", ", ".join(f"{k.split('.')[-1]}={v}" for k, v in desired.items()))
        return True

    def classify(self, hw: dict, row: dict | None) -> tuple[str, dict]:
        fps_base = 0.0
        outside_mib = 0.0
        skips = 0
        pressure = "Unknown"
        in_gameplay = False
        if row:
            try:
                fps_base = float(row.get("fps_base", 0) or 0)
                outside_mib = float(row.get("outside_kib", 0) or 0) / 1024.0
                skips = int(float(row.get("budget_skips", 0) or 0))
                pressure = row.get("pressure", "Unknown")
                in_gameplay = 0.0 < fps_base < 100.0
            except ValueError:
                pass
        if in_gameplay:
            self.fps_hist.append(fps_base)
            if self.last_skips is not None and skips >= self.last_skips:
                self.skip_delta_hist.append(skips - self.last_skips)
            self.last_skips = skips

        avg_fps = sum(self.fps_hist) / len(self.fps_hist) if self.fps_hist else 0.0
        skips_rising = sum(self.skip_delta_hist) > 0

        if hw["cpu_tctl_c"] >= 84.0 or hw["gpu_junc_c"] >= 88.0:
            rec = "THERMAL_SAFE"
        elif (
            skips_rising
            or outside_mib >= 32.0
            or hw["vram_mib"] >= 7120
            or (len(self.fps_hist) >= 3 and avg_fps < 27.0)
        ):
            rec = "VRAM_GUARD"
        elif (
            len(self.fps_hist) >= 3
            and avg_fps >= 44.0
            and not skips_rising
            and outside_mib < 16.0
            and hw["vram_mib"] < 7000
        ):
            rec = "CRUISE"
        else:
            rec = "BOOST"

        meta = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "in_gameplay": in_gameplay,
            "avg_fps_base": round(avg_fps, 1),
            "fps_base_now": round(fps_base, 1),
            "pressure": pressure,
            "budget_skips": skips,
            "skips_rising": skips_rising,
            "outside_mib": round(outside_mib, 1),
            "hw": hw,
            "recommended_mode": rec,
            "active_mode": self.mode,
            "console_ok": self.console_ok,
            "blacklisted": sorted(self.blacklisted),
        }
        return rec, meta

    def write_status(self, meta: dict) -> None:
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = STATUS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
            tmp.replace(STATUS_FILE)
        except OSError:
            pass

    def step(self, force_apply: bool = False) -> dict:
        pid = find_game_pid()
        if pid is not None and pid != self.last_io_pid:
            if not self.dry_run:
                self.os_tuner.apply()
                self.os_tuner.boost_pid(pid)
            self.save_baseline()
            self.last_io_pid = pid
        hw = read_hw()
        row = read_latest_csv_row()
        rec, meta = self.classify(hw, row)
        now = time.monotonic()

        if pid is not None and meta["in_gameplay"]:
            cur_sev = MODE_SEVERITY[self.mode]
            rec_sev = MODE_SEVERITY[rec]
            elapsed = now - self.last_switch
            should_switch = (
                force_apply
                or self.applied_mode is None
                or (rec_sev > cur_sev and elapsed >= DOWNGRADE_HOLD_SEC)
                or (rec_sev < cur_sev and elapsed >= UPGRADE_HOLD_SEC)
            )
            if should_switch and (rec != self.applied_mode or force_apply):
                self.mode = rec
                if self.send_settings(rec):
                    self.applied_mode = rec
                self.last_switch = now
        meta["active_mode"] = self.mode
        meta["game_pid"] = pid
        self.write_status(meta)
        return meta

    def watch(self) -> None:
        stop = False

        def handle(_sig, _frame):
            nonlocal stop
            stop = True

        signal.signal(signal.SIGTERM, handle)
        signal.signal(signal.SIGINT, handle)
        log("Dynamic tuner started (CRUISE / BOOST / VRAM_GUARD / THERMAL_SAFE)")
        try:
            while not stop:
                self.step()
                time.sleep(POLL_SEC)
        finally:
            self.restore_baseline()
            self.os_tuner.restore()
            log("Dynamic tuner stopped")


def main() -> int:
    ap = argparse.ArgumentParser(description="PengVIn dynamic performance & VRAM guard")
    ap.add_argument("cmd", nargs="?", default="status", choices=["watch", "once", "status"])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.cmd == "status":
        if STATUS_FILE.exists():
            print(STATUS_FILE.read_text().strip())
        else:
            print(json.dumps(DynamicController(dry_run=True).step(), indent=2))
        return 0
    if args.cmd == "once":
        meta = DynamicController(dry_run=args.dry_run).step(force_apply=args.dry_run)
        print(json.dumps(meta, indent=2))
        return 0
    DynamicController(dry_run=args.dry_run).watch()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
