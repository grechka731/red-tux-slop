#!/usr/bin/env python3
"""Red Tux Slop — GTA VI–styled native GTK4 + Libadwaita launcher for PengVIn.

Includes: sidebar navigation, animated hover/click Red Hat Tux, live hardware/log monitoring,
graphics & system tuning, Mods manager (compatible with PengVIn mod.toml & .so/.disabled),
Saves backup manager, modular Updater (GitLab/Codeberg/Radicle/GitHub/JSON), and RU/EN/UK i18n.
"""

from __future__ import annotations

import datetime
import glob
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

FORK_ROOT = Path(__file__).resolve().parent
if str(FORK_ROOT) not in sys.path:
    sys.path.insert(0, str(FORK_ROOT))
import adaptive  # noqa: E402
import updater  # noqa: E402

BIN_PATH = FORK_ROOT / "bin" / "pengvin"
PLAY_SCRIPT = FORK_ROOT / "play-v4.sh"
SRC_DIR = FORK_ROOT / "src"
CONFIG_PATH = Path.home() / ".config/pengvin-4650g/config.toml"
LAUNCHER_CFG_PATH = Path.home() / ".config/pengvin-4650g/launcher.json"
SAVES_DIR = Path.home() / ".local/share/pengvin-4650g/saves"
BACKUPS_DIR = Path.home() / ".local/share/pengvin-4650g/backups"
MODS_DIR = Path.home() / ".local/share/pengvin-4650g/mods"
STOCK_MODS_DIR = Path.home() / ".local/share/PengVIn/mods"
LOGS_DIR = Path.home() / ".local/state/pengvin-4650g/runs"
CACHE_DIR = Path.home() / ".cache/gta6-4650g-shaders"
ASSETS_DIR = FORK_ROOT / "assets"
BG_IMAGE = ASSETS_DIR / "bg_vice.jpg"
TUX_IMAGE = ASSETS_DIR / "tux_red_hat.png"
TUX_ICON = ASSETS_DIR / "tux_icon.png"

I18N: dict[str, dict[str, str]] = {
    "ru": {
        "sec_main": "ОСНОВНОЕ",
        "sec_settings": "НАСТРОЙКИ",
        "sec_project": "ПРОЕКТ",
        "nav_home": "Главная",
        "nav_mods": "Моды",
        "nav_saves": "Сохранения",
        "nav_monitor": "Мониторинг",
        "nav_graphics": "Графика",
        "nav_tuning": "Тюнинг системы",
        "nav_adaptive": "Адаптивные настройки",
        "pg_adaptive": "Адаптивные настройки",
        "pg_adaptive_s": "Сканирование ПК и автоподбор графики под AMD (RDNA / Vega / GCN)",
        "ad_scan_sec": "Сканирование ПК",
        "ad_scan_btn": "Сканировать ПК",
        "ad_scan_row": "Полный скан ПК",
        "ad_scan_sub": "CPU, GPU, RAM, дисплей, ОС и бенчмарк — несколько секунд",
        "ad_scan_running": "Сканирую…",
        "ad_scan_done": "Скан готов за {sec} с · {ts}",
        "ad_scan_none": "Скан ещё не выполнялся — нажмите «Сканировать ПК»",
        "ad_game_running": "Игра запущена: бенчмарк будет занижен, а настройки вступят в силу только после перезапуска игры",
        "ad_hw_sec": "Железо",
        "ad_cpu": "Процессор",
        "ad_gpu": "Видеокарта",
        "ad_ram": "Память",
        "ad_disp": "Дисплей",
        "ad_os": "Система",
        "ad_goal_sec": "Цель по FPS",
        "ad_fps": "Желаемый FPS",
        "ad_fps_sub": "К цели добавляется запас +15%",
        "ad_eff": "Целевой FPS: {eff} (желаемый {fps} + 15% запаса)",
        "ad_refresh_note": "Монитор {hz} Гц — цель выше частоты обновления",
        "ad_pick_btn": "Подобрать настройки",
        "ad_pick_sec": "Рекомендация",
        "ad_pred": "Прогноз: {fps} FPS (база без FG: {base} FPS)",
        "ad_profile": "Профиль: {profile}",
        "ad_apply_btn": "Применить к config.toml",
        "ad_applied": "Адаптивный профиль «{name}» применён",
        "ad_notes": "Заметки",
        "ad_alts": "Альтернативы",
        "ad_settings": "Настройки",
        "ad_no_scan": "Сначала просканируйте ПК",
        "ad_scan_failed": "Ошибка сканирования: {err}",
        "ad_oc": "разгон +{pct}%",
        "ad_est": "оценка",
        "ad_need_rec": "Сначала нажмите «Подобрать настройки»",
        "nav_display": "Экран",
        "nav_updates": "Обновления",
        "ready": "ГОТОВО",
        "running": "РАБОТАЕТ · PID {pid}",
        "play": "ИГРАТЬ",
        "stop": "ОСТАНОВИТЬ",
        "last_log": "ПОСЛЕДНИЙ ЛОГ",
        "src_clean": "src чист",
        "src_dirty": "{n} правок в src",
        "hw_status": "СОСТОЯНИЕ СИСТЕМЫ",
        "quick_presets": "БЫСТРЫЕ ПРОФИЛИ",
        "last_run": "Последний запуск",
        "no_data": "нет данных",
        "preset_bal": "Баланс 75Hz",
        "preset_bal_d": "FSR 4 Balanced · RT свет · FG 2x",
        "preset_qual": "Качество",
        "preset_qual_d": "FSR 4 Quality · RT свет · FG 2x",
        "preset_fps": "Макс FPS",
        "preset_fps_d": "FSR 4 Perf · без RT · FG 2x",
        "preset_applied": "Профиль «{name}» применён",
        "pg_gfx": "Графика",
        "pg_gfx_s": "Апскейлер, генерация кадров и трассировка лучей",
        "pg_tune": "Тюнинг системы",
        "pg_tune_s": "Планировщик потоков, стабильность и память",
        "pg_disp": "Экран",
        "pg_disp_s": "Режим вывода, оверлей и язык лаунчера",
        "pg_mon": "Мониторинг",
        "pg_mon_s": "Телеметрия железа, логи, кэш и оригинальный GUI",
        "pg_mods": "Моды",
        "pg_mods_s": "Изолированная папка модов pengvin-4650g (~/.local/share/pengvin-4650g/mods)",
        "pg_saves": "Сохранения",
        "pg_saves_s": "Локальные сохранения форка и резервные копии",
        "pg_upd": "Обновления",
        "pg_upd_s": "Автообновление лаунчера и форка (GitLab / Codeberg / Radicle / GitHub / JSON)",
        "saved": "Сохранено",
        "mods_copy_stock": "Скопировать из PengVIn",
        "mods_add": "Добавить .so",
        "mods_open": "Открыть папку",
        "mods_empty": "Моды не установлены. Скопируй из оригинального PengVIn или добавь .so.",
        "mods_copied": "Скопировано модов: {n} (оригинал не тронут)",
        "saves_backup": "Создать бэкап",
        "saves_open": "Открыть сохранения",
        "saves_open_bk": "Открыть бэкапы",
        "saves_bk_done": "Бэкап создан: {name}",
        "saves_none": "Бэкапов пока нет",
        "open_stock_gui": "Оригинальный GUI форка",
        "clear_cache": "Очистить кэш",
        "logs": "Логи",
        "config": "Конфиг",
        "saves": "Сохранения",
        "folders_actions": "ПАПКИ И ДЕЙСТВИЯ",
        "fork_and_run": "Форк и последний запуск",
        "bin_label": "Бинарник",
        "frame_label": "Кадр (last.log)",
        "pager_label": "Пул VRAM (last.log)",
        "cache_label": "Кэш шейдеров",
        "lang_label": "Язык лаунчера",
        "lang_sub": "Применяется сразу",
        "upd_save": "Сохранить",
        "upd_check": "Проверить",
        "upd_fork": "Обновить форк (git)",
        "upd_status": "СТАТУС ОБНОВЛЕНИЙ",
        "upd_checking": "Проверяю обновления…",
        "upd_updating": "Обновляю исходники форка…",
        "nav_controls": "Управление",
        "pg_controls": "Управление",
        "pg_controls_s": "Клавиши игры и клавиша метки HUD",
        "controls_hud": "HUD",
        "controls_hud_hint": "Ctrl+Shift+F10 включает и выключает компактный HUD. F3 переключает уровни HUD.",
        "controls_mark": "Клавиша метки",
        "controls_mark_sub": "Сохраняет момент для отчёта (off — выключено)",
        "controls_binds": "КЛАВИШИ ИГРЫ",
        "controls_binds_hint": "Нажмите «Изменить» и нажмите клавишу. Esc — отмена, Backspace/Delete — сброс. Ctrl+Shift+F10 и F3 заняты HUD.",
        "controls_edit": "Изменить",
        "controls_reset": "Сбросить по умолчанию",
        "controls_reset_done": "Клавиши сброшены по умолчанию",
        "controls_capture": "Нажмите клавишу…",
        "controls_capture_sub": "Esc — отмена · Backspace/Delete — сброс",
        "controls_reserved": "Клавиша {key} занята HUD",
        "controls_taken": "{key} уже назначена на {action}",
        "controls_saved": "Клавиши сохранены",
        "controls_default_action": "Действие по умолчанию",
        "ver_v4": "v4 (unstable+OC)",
        "ver_v3": "v3 (основная)",
        "ver_v6": "v6 (бэкап)",
        "ver_stock": "Stock 0.3.2",
        "preset_console": "Пресет консоли",
        "preset_console_sub": "[graphics] preset: Series S / Series X / PS5 / PS5 Pro",
        "preset_console_hint": "8 ГБ VRAM: Series S — оптимально; PS5 Pro — очень тяжело (Ultra BVH и RT-тени). [title] console не меняется.",
        "log_mode": "Режим логов",
        "log_mode_off": "off — только ошибки",
        "log_mode_normal": "normal — предупреждения и сводки 5 с",
        "log_mode_ultra": "ultra — измерения 1 с и CSV",
        "log_mode_hint": "HUD: Ctrl+Shift+F10 (вкл/выкл). Логи: ~/.local/state/pengvin-4650g/runs/last.log; CSV в ultra: <run>.csv рядом с логом.",
    },
    "en": {
        "sec_main": "MAIN",
        "sec_settings": "SETTINGS",
        "sec_project": "PROJECT",
        "nav_home": "Home",
        "nav_mods": "Mods",
        "nav_saves": "Saves",
        "nav_monitor": "Monitor",
        "nav_graphics": "Graphics",
        "nav_tuning": "System Tuning",
        "nav_adaptive": "Adaptive settings",
        "pg_adaptive": "Adaptive settings",
        "pg_adaptive_s": "PC hardware scan and automatic graphics pick for AMD (RDNA / Vega / GCN)",
        "ad_scan_sec": "PC scan",
        "ad_scan_btn": "Scan PC",
        "ad_scan_row": "Full PC scan",
        "ad_scan_sub": "CPU, GPU, RAM, display, OS and a short benchmark — a few seconds",
        "ad_scan_running": "Scanning…",
        "ad_scan_done": "Scan done in {sec} s · {ts}",
        "ad_scan_none": "No scan yet — press “Scan PC”",
        "ad_game_running": "Game is running: the benchmark will be low and settings apply only after a game restart",
        "ad_hw_sec": "Hardware",
        "ad_cpu": "CPU",
        "ad_gpu": "GPU",
        "ad_ram": "Memory",
        "ad_disp": "Display",
        "ad_os": "System",
        "ad_goal_sec": "FPS target",
        "ad_fps": "Desired FPS",
        "ad_fps_sub": "Adds +15% headroom on top of the target",
        "ad_eff": "Effective target: {eff} FPS (desired {fps} + 15% headroom)",
        "ad_refresh_note": "Monitor is {hz} Hz — target is above the refresh rate",
        "ad_pick_btn": "Pick settings",
        "ad_pick_sec": "Recommendation",
        "ad_pred": "Predicted: {fps} FPS (base without FG: {base} FPS)",
        "ad_profile": "Profile: {profile}",
        "ad_apply_btn": "Apply to config.toml",
        "ad_applied": "Adaptive profile “{name}” applied",
        "ad_notes": "Notes",
        "ad_alts": "Alternatives",
        "ad_settings": "Settings",
        "ad_no_scan": "Scan the PC first",
        "ad_scan_failed": "Scan failed: {err}",
        "ad_oc": "OC +{pct}%",
        "ad_est": "estimated",
        "ad_need_rec": "Press “Pick settings” first",
        "nav_display": "Display",
        "nav_updates": "Updates",
        "ready": "READY",
        "running": "RUNNING · PID {pid}",
        "play": "PLAY",
        "stop": "STOP",
        "last_log": "LAST LOG",
        "src_clean": "src clean",
        "src_dirty": "{n} src edits",
        "hw_status": "SYSTEM STATUS",
        "quick_presets": "QUICK PRESETS",
        "last_run": "Last run",
        "no_data": "no data",
        "preset_bal": "Balance 75Hz",
        "preset_bal_d": "FSR 4 Balanced · RT lighting · FG 2x",
        "preset_qual": "Quality",
        "preset_qual_d": "FSR 4 Quality · RT lighting · FG 2x",
        "preset_fps": "Max FPS",
        "preset_fps_d": "FSR 4 Perf · no RT · FG 2x",
        "preset_applied": "Preset \"{name}\" applied",
        "pg_gfx": "Graphics",
        "pg_gfx_s": "Upscaler, frame generation and ray tracing",
        "pg_tune": "System Tuning",
        "pg_tune_s": "Thread scheduling, stability and memory",
        "pg_disp": "Display",
        "pg_disp_s": "Output mode, HUD overlay and launcher language",
        "pg_mon": "Monitor",
        "pg_mon_s": "Live telemetry, logs, cache and stock GUI",
        "pg_mods": "Mods",
        "pg_mods_s": "Isolated mod folder (~/.local/share/pengvin-4650g/mods)",
        "pg_saves": "Saves",
        "pg_saves_s": "Fork saves and one-click backups",
        "pg_upd": "Updates",
        "pg_upd_s": "Auto-update launcher & fork (GitLab / Codeberg / Radicle / GitHub / JSON)",
        "saved": "Saved",
        "mods_copy_stock": "Copy from PengVIn",
        "mods_add": "Add .so",
        "mods_open": "Open folder",
        "mods_empty": "No mods installed. Copy from stock PengVIn or add a .so file.",
        "mods_copied": "Copied {n} mod(s) (stock untouched)",
        "saves_backup": "Create backup",
        "saves_open": "Open saves",
        "saves_open_bk": "Open backups",
        "saves_bk_done": "Backup created: {name}",
        "saves_none": "No backups yet",
        "open_stock_gui": "Stock fork GUI",
        "clear_cache": "Clear cache",
        "logs": "Logs",
        "config": "Config",
        "saves": "Saves",
        "folders_actions": "FOLDERS & ACTIONS",
        "fork_and_run": "Fork & last run",
        "bin_label": "Binary",
        "frame_label": "Frame (last.log)",
        "pager_label": "VRAM pool (last.log)",
        "cache_label": "Shader cache",
        "lang_label": "Launcher language",
        "lang_sub": "Applies live",
        "upd_save": "Save",
        "upd_check": "Check",
        "upd_fork": "Update fork (git)",
        "upd_status": "UPDATE STATUS",
        "upd_checking": "Checking for updates…",
        "upd_updating": "Updating fork source…",
        "nav_controls": "Controls",
        "pg_controls": "Controls",
        "pg_controls_s": "Game keys and the HUD mark key",
        "controls_hud": "HUD",
        "controls_hud_hint": "Ctrl+Shift+F10 turns the compact HUD on and off. F3 cycles HUD levels.",
        "controls_mark": "Mark key",
        "controls_mark_sub": "Saves a moment for a report (off — disabled)",
        "controls_binds": "GAME KEYS",
        "controls_binds_hint": "Press Edit and press a key. Esc cancels, Backspace/Delete resets. Ctrl+Shift+F10 and F3 are reserved for the HUD.",
        "controls_edit": "Edit",
        "controls_reset": "Reset to defaults",
        "controls_reset_done": "Keys reset to defaults",
        "controls_capture": "Press a key…",
        "controls_capture_sub": "Esc cancels · Backspace/Delete resets",
        "controls_reserved": "Key {key} is reserved for the HUD",
        "controls_taken": "{key} is already bound to {action}",
        "controls_saved": "Keys saved",
        "controls_default_action": "Default action",
        "ver_v4": "v4 (unstable+OC)",
        "ver_v3": "v3 (main)",
        "ver_v6": "v6 (backup)",
        "ver_stock": "Stock 0.3.2",
        "preset_console": "Console preset",
        "preset_console_sub": "[graphics] preset: Series S / Series X / PS5 / PS5 Pro",
        "preset_console_hint": "8 GB VRAM: Series S is optimal; PS5 Pro is very heavy (Ultra BVH and RT shadows). [title] console is unchanged.",
        "log_mode": "Log mode",
        "log_mode_off": "off — errors only",
        "log_mode_normal": "normal — warnings and 5 s summaries",
        "log_mode_ultra": "ultra — 1 s measurements and CSV",
        "log_mode_hint": "HUD: Ctrl+Shift+F10 (on/off). Logs: ~/.local/state/pengvin-4650g/runs/last.log; CSV in ultra: <run>.csv next to the log.",
    },
    "zh": {
        "sec_main": "主要",
        "sec_settings": "设置",
        "sec_project": "项目",
        "nav_home": "主页",
        "nav_mods": "模组",
        "nav_saves": "存档",
        "nav_monitor": "监控",
        "nav_graphics": "图形",
        "nav_tuning": "系统调优",
        "nav_display": "显示",
        "nav_updates": "更新",
        "ready": "就绪",
        "running": "运行中 · PID {pid}",
        "play": "启动",
        "stop": "停止",
        "last_log": "最新日志",
        "src_clean": "src 干净",
        "src_dirty": "{n} 处 src 修改",
        "hw_status": "系统状态",
        "quick_presets": "快捷预设",
        "last_run": "上次运行",
        "no_data": "无数据",
        "preset_bal": "均衡 75Hz",
        "preset_bal_d": "FSR 4 均衡 · RT 光照 · FG 2x",
        "preset_qual": "画质",
        "preset_qual_d": "FSR 4 画质 · RT 光照 · FG 2x",
        "preset_fps": "最高帧率",
        "preset_fps_d": "FSR 4 性能 · 无 RT · FG 2x",
        "preset_applied": "已应用预设「{name}」",
        "pg_gfx": "图形",
        "pg_gfx_s": "超分、帧生成与光线追踪",
        "pg_tune": "系统调优",
        "pg_tune_s": "线程调度、稳定性与内存",
        "pg_disp": "显示",
        "pg_disp_s": "输出模式、HUD 与启动器语言",
        "pg_mon": "监控",
        "pg_mon_s": "实时硬件数据、日志、缓存与原版 GUI",
        "pg_mods": "模组",
        "pg_mods_s": "独立模组目录 (~/.local/share/pengvin-4650g/mods)",
        "pg_saves": "存档",
        "pg_saves_s": "分支存档与一键备份",
        "pg_upd": "更新",
        "pg_upd_s": "自动更新启动器与分支 (GitLab / Codeberg / Radicle / GitHub / JSON)",
        "saved": "已保存",
        "mods_copy_stock": "从 PengVIn 复制",
        "mods_add": "添加 .so",
        "mods_open": "打开目录",
        "mods_empty": "未安装模组。可从原版 PengVIn 复制或添加 .so。",
        "mods_copied": "已复制 {n} 个模组（原版未修改）",
        "saves_backup": "创建备份",
        "saves_open": "打开存档",
        "saves_open_bk": "打开备份",
        "saves_bk_done": "已创建备份：{name}",
        "saves_none": "暂无备份",
        "open_stock_gui": "原版分支 GUI",
        "clear_cache": "清理缓存",
        "logs": "日志",
        "config": "配置",
        "saves": "存档",
        "folders_actions": "目录与操作",
        "fork_and_run": "分支与上次运行",
        "bin_label": "可执行文件",
        "frame_label": "帧数据 (last.log)",
        "pager_label": "显存池 (last.log)",
        "cache_label": "着色器缓存",
        "lang_label": "启动器语言",
        "lang_sub": "立即生效",
        "upd_save": "保存",
        "upd_check": "检查更新",
        "upd_fork": "更新分支 (git)",
        "upd_status": "更新状态",
        "upd_checking": "正在检查更新…",
        "upd_updating": "正在更新分支源码…",
        "nav_controls": "控制",
        "pg_controls": "控制",
        "pg_controls_s": "游戏按键与 HUD 标记键",
        "controls_hud": "HUD",
        "controls_hud_hint": "Ctrl+Shift+F10 开关紧凑 HUD。F3 切换 HUD 级别。",
        "controls_mark": "标记键",
        "controls_mark_sub": "保存时刻用于报告（off — 关闭）",
        "controls_binds": "游戏按键",
        "controls_binds_hint": "点击“编辑”后按键。Esc 取消，Backspace/Delete 重置。Ctrl+Shift+F10 和 F3 为 HUD 保留。",
        "controls_edit": "编辑",
        "controls_reset": "恢复默认",
        "controls_reset_done": "按键已恢复默认",
        "controls_capture": "请按键…",
        "controls_capture_sub": "Esc 取消 · Backspace/Delete 重置",
        "controls_reserved": "按键 {key} 为 HUD 保留",
        "controls_taken": "{key} 已绑定到 {action}",
        "controls_saved": "按键已保存",
        "controls_default_action": "默认操作",
        "ver_v4": "v4 (unstable+OC)",
        "ver_v3": "v3 (主版本)",
        "ver_v6": "v6 (备份)",
        "ver_stock": "Stock 0.3.2",
        "preset_console": "主机预设",
        "preset_console_sub": "[graphics] preset：Series S / Series X / PS5 / PS5 Pro",
        "preset_console_hint": "8 GB 显存：Series S 最佳；PS5 Pro 非常吃配置（Ultra BVH 与 RT 阴影）。[title] console 不变。",
        "log_mode": "日志模式",
        "log_mode_off": "off — 仅错误",
        "log_mode_normal": "normal — 警告与 5 秒摘要",
        "log_mode_ultra": "ultra — 1 秒测量与 CSV",
        "log_mode_hint": "HUD：Ctrl+Shift+F10（开/关）。日志：~/.local/state/pengvin-4650g/runs/last.log；ultra 的 CSV：日志旁的 <run>.csv。",
    },
    "es": {
        "sec_main": "PRINCIPAL",
        "sec_settings": "AJUSTES",
        "sec_project": "PROYECTO",
        "nav_home": "Inicio",
        "nav_mods": "Mods",
        "nav_saves": "Partidas",
        "nav_monitor": "Monitor",
        "nav_graphics": "Gráficos",
        "nav_tuning": "Ajuste del sistema",
        "nav_display": "Pantalla",
        "nav_updates": "Actualizaciones",
        "ready": "LISTO",
        "running": "EJECUTANDO · PID {pid}",
        "play": "JUGAR",
        "stop": "DETENER",
        "last_log": "ÚLTIMO LOG",
        "src_clean": "src limpio",
        "src_dirty": "{n} cambios en src",
        "hw_status": "ESTADO DEL SISTEMA",
        "quick_presets": "PERFILES RÁPIDOS",
        "last_run": "Última ejecución",
        "no_data": "sin datos",
        "preset_bal": "Equilibrio 75Hz",
        "preset_bal_d": "FSR 4 Balanced · luz RT · FG 2x",
        "preset_qual": "Calidad",
        "preset_qual_d": "FSR 4 Quality · luz RT · FG 2x",
        "preset_fps": "Máx. FPS",
        "preset_fps_d": "FSR 4 Perf · sin RT · FG 2x",
        "preset_applied": "Perfil «{name}» aplicado",
        "pg_gfx": "Gráficos",
        "pg_gfx_s": "Reescalado, generación de fotogramas y ray tracing",
        "pg_tune": "Ajuste del sistema",
        "pg_tune_s": "Planificación de hilos, estabilidad y memoria",
        "pg_disp": "Pantalla",
        "pg_disp_s": "Modo de salida, HUD e idioma del lanzador",
        "pg_mon": "Monitor",
        "pg_mon_s": "Telemetría, logs, caché y GUI original",
        "pg_mods": "Mods",
        "pg_mods_s": "Carpeta aislada (~/.local/share/pengvin-4650g/mods)",
        "pg_saves": "Partidas",
        "pg_saves_s": "Partidas del fork y copias de seguridad",
        "pg_upd": "Actualizaciones",
        "pg_upd_s": "Autoactualización (GitLab / Codeberg / Radicle / GitHub / JSON)",
        "saved": "Guardado",
        "mods_copy_stock": "Copiar de PengVIn",
        "mods_add": "Añadir .so",
        "mods_open": "Abrir carpeta",
        "mods_empty": "Sin mods. Copia desde PengVIn original o añade un .so.",
        "mods_copied": "Copiados {n} mods (original intacto)",
        "saves_backup": "Crear copia",
        "saves_open": "Abrir partidas",
        "saves_open_bk": "Abrir copias",
        "saves_bk_done": "Copia creada: {name}",
        "saves_none": "Aún no hay copias",
        "open_stock_gui": "GUI original del fork",
        "clear_cache": "Limpiar caché",
        "logs": "Logs",
        "config": "Config",
        "saves": "Partidas",
        "folders_actions": "CARPETAS Y ACCIONES",
        "fork_and_run": "Fork y última ejecución",
        "bin_label": "Binario",
        "frame_label": "Fotograma (last.log)",
        "pager_label": "Pool VRAM (last.log)",
        "cache_label": "Caché de shaders",
        "lang_label": "Idioma del lanzador",
        "lang_sub": "Se aplica al instante",
        "upd_save": "Guardar",
        "upd_check": "Buscar",
        "upd_fork": "Actualizar fork (git)",
        "upd_status": "ESTADO DE ACTUALIZACIÓN",
        "upd_checking": "Buscando actualizaciones…",
        "upd_updating": "Actualizando el fork…",
        "nav_controls": "Controles",
        "pg_controls": "Controles",
        "pg_controls_s": "Teclas del juego y tecla de marca del HUD",
        "controls_hud": "HUD",
        "controls_hud_hint": "Ctrl+Shift+F10 activa y desactiva el HUD compacto. F3 cambia los niveles del HUD.",
        "controls_mark": "Tecla de marca",
        "controls_mark_sub": "Guarda un momento para un informe (off — desactivado)",
        "controls_binds": "TECLAS DEL JUEGO",
        "controls_binds_hint": "Pulsa Editar y pulsa una tecla. Esc cancela, Backspace/Delete restablece. Ctrl+Shift+F10 y F3 están reservados para el HUD.",
        "controls_edit": "Editar",
        "controls_reset": "Restablecer valores",
        "controls_reset_done": "Teclas restablecidas",
        "controls_capture": "Pulsa una tecla…",
        "controls_capture_sub": "Esc cancela · Backspace/Delete restablece",
        "controls_reserved": "La tecla {key} está reservada para el HUD",
        "controls_taken": "{key} ya está asignada a {action}",
        "controls_saved": "Teclas guardadas",
        "controls_default_action": "Acción predeterminada",
        "ver_v4": "v4 (unstable+OC)",
        "ver_v3": "v3 (principal)",
        "ver_v6": "v6 (respaldo)",
        "ver_stock": "Stock 0.3.2",
        "preset_console": "Preset de consola",
        "preset_console_sub": "[graphics] preset: Series S / Series X / PS5 / PS5 Pro",
        "preset_console_hint": "8 GB de VRAM: Series S es óptimo; PS5 Pro es muy pesado (Ultra BVH y sombras RT). [title] console no cambia.",
        "log_mode": "Modo de registro",
        "log_mode_off": "off — solo errores",
        "log_mode_normal": "normal — avisos y resúmenes de 5 s",
        "log_mode_ultra": "ultra — mediciones de 1 s y CSV",
        "log_mode_hint": "HUD: Ctrl+Shift+F10 (activar/desactivar). Registros: ~/.local/state/pengvin-4650g/runs/last.log; CSV en ultra: <run>.csv junto al registro.",
    },
    "de": {
        "sec_main": "HAUPT",
        "sec_settings": "EINSTELLUNGEN",
        "sec_project": "PROJEKT",
        "nav_home": "Start",
        "nav_mods": "Mods",
        "nav_saves": "Spielstände",
        "nav_monitor": "Monitor",
        "nav_graphics": "Grafik",
        "nav_tuning": "System-Tuning",
        "nav_display": "Anzeige",
        "nav_updates": "Updates",
        "ready": "BEREIT",
        "running": "LÄUFT · PID {pid}",
        "play": "SPIELEN",
        "stop": "STOPPEN",
        "last_log": "LETZTES LOG",
        "src_clean": "src sauber",
        "src_dirty": "{n} src-Änderungen",
        "hw_status": "SYSTEMSTATUS",
        "quick_presets": "SCHNELLPROFILE",
        "last_run": "Letzter Start",
        "no_data": "keine Daten",
        "preset_bal": "Balance 75Hz",
        "preset_bal_d": "FSR 4 Balanced · RT-Licht · FG 2x",
        "preset_qual": "Qualität",
        "preset_qual_d": "FSR 4 Quality · RT-Licht · FG 2x",
        "preset_fps": "Max. FPS",
        "preset_fps_d": "FSR 4 Perf · ohne RT · FG 2x",
        "preset_applied": "Profil „{name}“ angewendet",
        "pg_gfx": "Grafik",
        "pg_gfx_s": "Upscaler, Frame-Generation und Raytracing",
        "pg_tune": "System-Tuning",
        "pg_tune_s": "Thread-Planung, Stabilität und Speicher",
        "pg_disp": "Anzeige",
        "pg_disp_s": "Ausgabemodus, HUD und Launcher-Sprache",
        "pg_mon": "Monitor",
        "pg_mon_s": "Telemetrie, Logs, Cache und Original-GUI",
        "pg_mods": "Mods",
        "pg_mods_s": "Isolierter Ordner (~/.local/share/pengvin-4650g/mods)",
        "pg_saves": "Spielstände",
        "pg_saves_s": "Fork-Spielstände und Backups",
        "pg_upd": "Updates",
        "pg_upd_s": "Auto-Update (GitLab / Codeberg / Radicle / GitHub / JSON)",
        "saved": "Gespeichert",
        "mods_copy_stock": "Aus PengVIn kopieren",
        "mods_add": ".so hinzufügen",
        "mods_open": "Ordner öffnen",
        "mods_empty": "Keine Mods. Aus PengVIn kopieren oder .so hinzufügen.",
        "mods_copied": "{n} Mod(s) kopiert (Original unberührt)",
        "saves_backup": "Backup erstellen",
        "saves_open": "Spielstände öffnen",
        "saves_open_bk": "Backups öffnen",
        "saves_bk_done": "Backup erstellt: {name}",
        "saves_none": "Noch keine Backups",
        "open_stock_gui": "Original-Fork-GUI",
        "clear_cache": "Cache leeren",
        "logs": "Logs",
        "config": "Konfig",
        "saves": "Saves",
        "folders_actions": "ORDNER & AKTIONEN",
        "fork_and_run": "Fork & letzter Start",
        "bin_label": "Binärdatei",
        "frame_label": "Frame (last.log)",
        "pager_label": "VRAM-Pool (last.log)",
        "cache_label": "Shader-Cache",
        "lang_label": "Launcher-Sprache",
        "lang_sub": "Gilt sofort",
        "upd_save": "Speichern",
        "upd_check": "Prüfen",
        "upd_fork": "Fork aktualisieren (git)",
        "upd_status": "UPDATE-STATUS",
        "upd_checking": "Suche nach Updates…",
        "upd_updating": "Aktualisiere Fork-Quellen…",
        "nav_controls": "Steuerung",
        "pg_controls": "Steuerung",
        "pg_controls_s": "Spieltasten und HUD-Markierungstaste",
        "controls_hud": "HUD",
        "controls_hud_hint": "Ctrl+Shift+F10 schaltet das kompakte HUD ein und aus. F3 wechselt die HUD-Stufen.",
        "controls_mark": "Markierungstaste",
        "controls_mark_sub": "Speichert einen Moment für einen Bericht (off — aus)",
        "controls_binds": "SPIELTASTEN",
        "controls_binds_hint": "„Bearbeiten“ drücken und eine Taste drücken. Esc bricht ab, Backspace/Delete setzt zurück. Ctrl+Shift+F10 und F3 sind für das HUD reserviert.",
        "controls_edit": "Bearbeiten",
        "controls_reset": "Auf Standard zurücksetzen",
        "controls_reset_done": "Tasten auf Standard zurückgesetzt",
        "controls_capture": "Taste drücken…",
        "controls_capture_sub": "Esc bricht ab · Backspace/Delete setzt zurück",
        "controls_reserved": "Taste {key} ist für das HUD reserviert",
        "controls_taken": "{key} ist bereits an {action} gebunden",
        "controls_saved": "Tasten gespeichert",
        "controls_default_action": "Standardaktion",
        "ver_v4": "v4 (unstable+OC)",
        "ver_v3": "v3 (Haupt)",
        "ver_v6": "v6 (Backup)",
        "ver_stock": "Stock 0.3.2",
        "preset_console": "Konsolen-Preset",
        "preset_console_sub": "[graphics] preset: Series S / Series X / PS5 / PS5 Pro",
        "preset_console_hint": "8 GB VRAM: Series S ist optimal; PS5 Pro ist sehr schwer (Ultra-BVH und RT-Schatten). [title] console bleibt unverändert.",
        "log_mode": "Protokollmodus",
        "log_mode_off": "off — nur Fehler",
        "log_mode_normal": "normal — Warnungen und 5-s-Zusammenfassungen",
        "log_mode_ultra": "ultra — 1-s-Messungen und CSV",
        "log_mode_hint": "HUD: Ctrl+Shift+F10 (ein/aus). Protokolle: ~/.local/state/pengvin-4650g/runs/last.log; CSV in ultra: <run>.csv neben dem Protokoll.",
    },
    "pt": {
        "sec_main": "PRINCIPAL",
        "sec_settings": "CONFIGURAÇÕES",
        "sec_project": "PROJETO",
        "nav_home": "Início",
        "nav_mods": "Mods",
        "nav_saves": "Saves",
        "nav_monitor": "Monitor",
        "nav_graphics": "Gráficos",
        "nav_tuning": "Ajuste do sistema",
        "nav_display": "Tela",
        "nav_updates": "Atualizações",
        "ready": "PRONTO",
        "running": "RODANDO · PID {pid}",
        "play": "JOGAR",
        "stop": "PARAR",
        "last_log": "ÚLTIMO LOG",
        "src_clean": "src limpo",
        "src_dirty": "{n} edições em src",
        "hw_status": "STATUS DO SISTEMA",
        "quick_presets": "PERFIS RÁPIDOS",
        "last_run": "Última execução",
        "no_data": "sem dados",
        "preset_bal": "Equilíbrio 75Hz",
        "preset_bal_d": "FSR 4 Balanced · luz RT · FG 2x",
        "preset_qual": "Qualidade",
        "preset_qual_d": "FSR 4 Quality · luz RT · FG 2x",
        "preset_fps": "Máx. FPS",
        "preset_fps_d": "FSR 4 Perf · sem RT · FG 2x",
        "preset_applied": "Perfil “{name}” aplicado",
        "pg_gfx": "Gráficos",
        "pg_gfx_s": "Upscaler, geração de quadros e ray tracing",
        "pg_tune": "Ajuste do sistema",
        "pg_tune_s": "Escalonamento, estabilidade e memória",
        "pg_disp": "Tela",
        "pg_disp_s": "Modo de exibição, HUD e idioma",
        "pg_mon": "Monitor",
        "pg_mon_s": "Telemetria, logs, cache e GUI original",
        "pg_mods": "Mods",
        "pg_mods_s": "Pasta isolada (~/.local/share/pengvin-4650g/mods)",
        "pg_saves": "Saves",
        "pg_saves_s": "Saves do fork e backups rápidos",
        "pg_upd": "Atualizações",
        "pg_upd_s": "Auto-update (GitLab / Codeberg / Radicle / GitHub / JSON)",
        "saved": "Salvo",
        "mods_copy_stock": "Copiar do PengVIn",
        "mods_add": "Adicionar .so",
        "mods_open": "Abrir pasta",
        "mods_empty": "Nenhum mod. Copie do PengVIn original ou adicione um .so.",
        "mods_copied": "{n} mod(s) copiado(s) (original intacto)",
        "saves_backup": "Criar backup",
        "saves_open": "Abrir saves",
        "saves_open_bk": "Abrir backups",
        "saves_bk_done": "Backup criado: {name}",
        "saves_none": "Sem backups ainda",
        "open_stock_gui": "GUI original do fork",
        "clear_cache": "Limpar cache",
        "logs": "Logs",
        "config": "Config",
        "saves": "Saves",
        "folders_actions": "PASTAS E AÇÕES",
        "fork_and_run": "Fork e última execução",
        "bin_label": "Binário",
        "frame_label": "Quadro (last.log)",
        "pager_label": "Pool VRAM (last.log)",
        "cache_label": "Cache de shaders",
        "lang_label": "Idioma do launcher",
        "lang_sub": "Aplica na hora",
        "upd_save": "Salvar",
        "upd_check": "Verificar",
        "upd_fork": "Atualizar fork (git)",
        "upd_status": "STATUS DE ATUALIZAÇÃO",
        "upd_checking": "Verificando atualizações…",
        "upd_updating": "Atualizando código do fork…",
        "nav_controls": "Controles",
        "pg_controls": "Controles",
        "pg_controls_s": "Teclas do jogo e tecla de marca do HUD",
        "controls_hud": "HUD",
        "controls_hud_hint": "Ctrl+Shift+F10 liga e desliga o HUD compacto. F3 alterna os níveis do HUD.",
        "controls_mark": "Tecla de marca",
        "controls_mark_sub": "Guarda um momento para um relatório (off — desligado)",
        "controls_binds": "TECLAS DO JOGO",
        "controls_binds_hint": "Pressione Editar e pressione uma tecla. Esc cancela, Backspace/Delete redefine. Ctrl+Shift+F10 e F3 são reservados para o HUD.",
        "controls_edit": "Editar",
        "controls_reset": "Redefinir padrões",
        "controls_reset_done": "Teclas redefinidas",
        "controls_capture": "Pressione uma tecla…",
        "controls_capture_sub": "Esc cancela · Backspace/Delete redefine",
        "controls_reserved": "A tecla {key} está reservada para o HUD",
        "controls_taken": "{key} já está atribuída a {action}",
        "controls_saved": "Teclas salvas",
        "controls_default_action": "Ação padrão",
        "ver_v4": "v4 (unstable+OC)",
        "ver_v3": "v3 (principal)",
        "ver_v6": "v6 (backup)",
        "ver_stock": "Stock 0.3.2",
        "preset_console": "Preset do console",
        "preset_console_sub": "[graphics] preset: Series S / Series X / PS5 / PS5 Pro",
        "preset_console_hint": "8 GB de VRAM: Series S é ideal; PS5 Pro é muito pesado (Ultra BVH e sombras RT). [title] console não muda.",
        "log_mode": "Modo de log",
        "log_mode_off": "off — apenas erros",
        "log_mode_normal": "normal — avisos e resumos de 5 s",
        "log_mode_ultra": "ultra — medições de 1 s e CSV",
        "log_mode_hint": "HUD: Ctrl+Shift+F10 (ligar/desligar). Logs: ~/.local/state/pengvin-4650g/runs/last.log; CSV em ultra: <run>.csv ao lado do log.",
    },
}

CSS = """
window, .background {
    background-color: #0b090e;
    color: #f6f2f3;
}
.bg-scrim {
    background-image: linear-gradient(
        180deg,
        rgba(12, 9, 15, 0.24) 0%,
        rgba(12, 9, 15, 0.54) 36%,
        rgba(10, 8, 13, 0.86) 76%,
        rgba(9, 7, 12, 0.94) 100%
    );
}
headerbar {
    background-color: rgba(11, 8, 14, 0.62);
    box-shadow: none;
    border-bottom: 1px solid rgba(255, 224, 232, 0.08);
    min-height: 40px;
}
.sidebar {
    background-color: rgba(12, 9, 16, 0.86);
    border-right: 1px solid rgba(255, 220, 230, 0.10);
}
.brand-title {
    font-size: 16px;
    font-weight: 900;
    letter-spacing: 0.04em;
    color: #ffffff;
}
.brand-sub {
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.07em;
    color: #bdaeb4;
}
.nav-section {
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.10em;
    color: #7e7278;
    margin-top: 9px;
    margin-bottom: 3px;
    margin-left: 10px;
}
button.nav-btn {
    background: transparent;
    color: #cfc5c9;
    font-size: 13px;
    font-weight: 650;
    border-radius: 10px;
    padding: 9px 12px;
    border: 1px solid transparent;
    box-shadow: none;
}
button.nav-btn:hover {
    background-color: rgba(255, 210, 224, 0.07);
    color: #ffffff;
}
button.nav-btn.active {
    background-image: linear-gradient(90deg, rgba(224, 27, 72, 0.28), rgba(224, 27, 72, 0.08));
    color: #ffffff;
    border: 1px solid rgba(255, 92, 128, 0.34);
}
button.lang-btn {
    background-color: rgba(24, 19, 28, 0.72);
    color: #baaeb4;
    font-size: 10px;
    font-weight: 800;
    border-radius: 7px;
    padding: 4px 8px;
    border: 1px solid rgba(255, 220, 230, 0.10);
    box-shadow: none;
}
button.lang-btn.active {
    background-color: rgba(224, 27, 72, 0.32);
    color: #ffffff;
    border-color: rgba(255, 96, 130, 0.45);
}
.hero-card {
    background-image: linear-gradient(
        135deg,
        rgba(28, 16, 26, 0.56) 0%,
        rgba(12, 10, 17, 0.78) 100%
    );
    border: 1px solid rgba(255, 210, 222, 0.18);
    border-radius: 18px;
}
.hero-title {
    font-size: 38px;
    font-weight: 900;
    letter-spacing: 0.015em;
    color: #ffffff;
}
.hero-sub {
    font-size: 13px;
    font-weight: 600;
    letter-spacing: 0.04em;
    color: #dacdd2;
}
.page-title {
    font-size: 22px;
    font-weight: 850;
    letter-spacing: -0.01em;
    color: #ffffff;
}
.page-sub {
    font-size: 12px;
    color: #b4a7ac;
}
.status-chip {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
    padding: 4px 11px;
    border-radius: 999px;
    background-color: rgba(20, 16, 24, 0.85);
    color: #ded5d9;
    border: 1px solid rgba(255, 225, 232, 0.16);
}
.status-chip.running {
    background-color: rgba(16, 52, 36, 0.90);
    color: #72eba9;
    border-color: rgba(95, 209, 151, 0.40);
}
.status-chip.dirty {
    background-color: rgba(54, 35, 14, 0.90);
    color: #ffc25c;
    border-color: rgba(240, 180, 79, 0.42);
}
.card-box {
    background-color: rgba(16, 13, 20, 0.80);
    border: 1px solid rgba(255, 220, 230, 0.11);
    border-radius: 14px;
}
list.boxed-list {
    background-color: rgba(16, 13, 20, 0.80);
    border: 1px solid rgba(255, 220, 230, 0.11);
    border-radius: 14px;
}
list.boxed-list row {
    background-color: transparent;
}
list.boxed-list row:not(:last-child) {
    border-bottom: 1px solid rgba(255, 220, 230, 0.07);
}
.section-label {
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.09em;
    color: #e4aec0;
    margin-top: 8px;
    margin-bottom: 3px;
}
button.play-btn {
    background-image: linear-gradient(135deg, #f22752 0%, #c41238 100%);
    color: #ffffff;
    font-weight: 900;
    font-size: 16px;
    letter-spacing: 0.08em;
    border-radius: 13px;
    padding: 15px 40px;
    border: 1px solid rgba(255, 175, 194, 0.42);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.28);
}
button.play-btn:hover {
    background-image: linear-gradient(135deg, #ff3a63 0%, #d81a43 100%);
}
button.play-btn:active {
    background-image: linear-gradient(135deg, #c6173c 0%, #a00e2e 100%);
}
button.quiet-btn {
    background-color: rgba(27, 21, 32, 0.84);
    color: #f4eef0;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.03em;
    border-radius: 10px;
    padding: 10px 15px;
    border: 1px solid rgba(255, 220, 230, 0.16);
    box-shadow: none;
}
button.quiet-btn:hover {
    background-color: rgba(44, 32, 50, 0.92);
    border-color: rgba(255, 220, 230, 0.28);
}
button.preset-btn {
    background-color: rgba(20, 15, 24, 0.80);
    color: #f2eaed;
    border-radius: 12px;
    padding: 12px 14px;
    border: 1px solid rgba(255, 220, 230, 0.13);
    box-shadow: none;
}
button.preset-btn:hover {
    background-color: rgba(42, 24, 38, 0.88);
    border-color: rgba(255, 76, 114, 0.42);
}
.preset-name {
    font-size: 13px;
    font-weight: 800;
    color: #ffffff;
}
.preset-desc {
    font-size: 11px;
    color: #b7aab0;
}
.metric-val {
    font-size: 17px;
    font-weight: 850;
    font-variant-numeric: tabular-nums;
    color: #ffffff;
}
.metric-key {
    font-size: 11px;
    font-weight: 600;
    color: #bcaeb4;
}
.log-box {
    background-color: rgba(10, 8, 13, 0.86);
    border: 1px solid rgba(255, 220, 230, 0.12);
    border-radius: 12px;
    padding: 12px;
    font-family: monospace;
    font-size: 12px;
    color: #dfd6da;
}
.footer-bar {
    background-color: rgba(9, 7, 12, 0.78);
    border-top: 1px solid rgba(255, 220, 230, 0.08);
}
.footer-note {
    font-size: 11px;
    font-weight: 500;
    color: #a89ca1;
}
.footer-note.ok { color: #72eba9; }
.footer-note.err { color: #ff7c8e; }
scale trough {
    background-color: rgba(255, 255, 255, 0.16);
    min-height: 5px;
    border-radius: 99px;
}
scale highlight {
    background-image: linear-gradient(90deg, #e01b48, #ff5d7f);
    border-radius: 99px;
}
scale slider {
    background-color: #ffffff;
    min-width: 16px;
    min-height: 16px;
    border-radius: 99px;
    box-shadow: none;
}
switch:checked {
    background-color: #e01b48;
}
"""


def load_launcher_cfg() -> dict:
    data = {"language": "ru"}
    if LAUNCHER_CFG_PATH.exists():
        try:
            loaded = json.loads(LAUNCHER_CFG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except Exception:
            pass
    if data.get("language") not in I18N:
        data["language"] = "ru"
    if data.get("log_mode") not in ("off", "normal", "ultra"):
        data["log_mode"] = "normal"
    return data


def save_launcher_cfg(cfg: dict) -> None:
    LAUNCHER_CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = LAUNCHER_CFG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, LAUNCHER_CFG_PATH)


def format_toml_value(val: object) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return f"{val:.2f}"
    escaped = str(val).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def update_toml_keys(path: Path, updates: dict[tuple[str, str], object]) -> None:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    current_section = ""
    pending = dict(updates)
    out: list[str] = []
    sec_re = re.compile(r"^\s*\[([^\[\]]+)\]\s*(?:#.*)?$")
    kv_re = re.compile(r"^(\s*)([A-Za-z0-9_-]+)(\s*=\s*)([^#\r\n]*?)(\s*(?:#.*)?)$")

    def flush_section(sec: str) -> None:
        to_add = [(k, v) for (s, k), v in list(pending.items()) if s == sec]
        for k, v in to_add:
            out.append(f"{k} = {format_toml_value(v)}\n")
            pending.pop((sec, k), None)

    for line in lines:
        sm = sec_re.match(line)
        if sm:
            if current_section:
                flush_section(current_section)
            current_section = sm.group(1).strip()
            out.append(line)
            continue
        km = kv_re.match(line.rstrip("\r\n"))
        if km and (current_section, km.group(2)) in pending:
            key = km.group(2)
            val = pending.pop((current_section, key))
            ending = "\n" if line.endswith("\n") else ""
            out.append(f"{km.group(1)}{key}{km.group(3)}{format_toml_value(val)}{km.group(5)}{ending}")
            continue
        out.append(line)

    if current_section:
        flush_section(current_section)

    for (sec, key), val in list(pending.items()):
        if out and not out[-1].endswith("\n"):
            out.append("\n")
        if sec:
            out.append(f"\n[{sec}]\n")
        out.append(f"{key} = {format_toml_value(val)}\n")
        pending.pop((sec, key), None)

    new_text = "".join(out)
    tomllib.loads(new_text)
    tmp = path.with_suffix(".toml.tmp")
    tmp.write_text(new_text, encoding="utf-8")
    os.replace(tmp, path)


def read_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    return tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def scan_mods(mods_dir: Path) -> list[dict]:
    """Scans PengVIn mod folders (mod.toml) and standalone .so / .so.disabled files."""
    if not mods_dir.exists():
        return []
    items: list[dict] = []
    for entry in sorted(mods_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir() and (entry / "mod.toml").exists():
            try:
                meta = tomllib.loads((entry / "mod.toml").read_text(encoding="utf-8"))
            except Exception:
                meta = {}
            items.append({
                "kind": "folder",
                "path": entry,
                "name": str(meta.get("name", entry.name)),
                "version": str(meta.get("version", "")),
                "desc": str(meta.get("description", "")),
                "enabled": bool(meta.get("enabled", True)),
            })
        elif entry.is_file() and (entry.name.endswith(".so") or entry.name.endswith(".so.disabled")):
            enabled = entry.name.endswith(".so")
            base_name = entry.name[:-9] if not enabled else entry.name
            items.append({
                "kind": "file",
                "path": entry,
                "name": base_name.removesuffix(".so"),
                "version": "",
                "desc": base_name,
                "enabled": enabled,
            })
    return items


def toggle_mod(mod: dict, enabled: bool) -> None:
    path: Path = mod["path"]
    if mod["kind"] == "folder":
        update_toml_keys(path / "mod.toml", {("", "enabled"): enabled})
    else:
        if enabled and path.name.endswith(".so.disabled"):
            target = path.with_name(path.name[:-9])
            path.rename(target)
            mod["path"] = target
        elif not enabled and path.name.endswith(".so"):
            target = path.with_name(path.name + ".disabled")
            path.rename(target)
            mod["path"] = target
    mod["enabled"] = enabled


def copy_stock_mods() -> int:
    if not STOCK_MODS_DIR.exists():
        return 0
    MODS_DIR.mkdir(parents=True, exist_ok=True)
    copied = 0
    for entry in STOCK_MODS_DIR.iterdir():
        if entry.name.startswith("."):
            continue
        dest = MODS_DIR / entry.name
        if dest.exists():
            continue
        if entry.is_dir():
            shutil.copytree(entry, dest)
            copied += 1
        elif entry.is_file() and (entry.name.endswith(".so") or entry.name.endswith(".so.disabled")):
            shutil.copy2(entry, dest)
            copied += 1
    return copied


VERSIONS_DIR = FORK_ROOT / "bin" / "versions"
V4_BIN = VERSIONS_DIR / "v4-unstable"
V3_BIN = Path.home() / "Applications/pengvin-v3/bin/pengvin"
V6_BIN = VERSIONS_DIR / "v6-redtux"
PLAY_VERSION_SCRIPT = FORK_ROOT / "play-version.sh"
PLAY_V4_SCRIPT = FORK_ROOT / "play-v4.sh"

BUILD_VERSIONS: list[tuple[str, str, Path]] = [
    ("v4-unstable", "ver_v4", V4_BIN),
]


def find_game_pids() -> list[int]:
    pids: list[int] = []
    targets = [str(BIN_PATH), str(V3_BIN), str(V6_BIN)]
    for _, _, p in BUILD_VERSIONS:
        # os.readlink instead of Path.resolve(): resolve() stats the symlink target,
        # which lives on the NTFS mount and blocks the UI while the game compiles shaders.
        for cand in (str(p),):
            if cand not in targets:
                targets.append(cand)
        try:
            real = os.readlink(p)
            if real not in targets:
                targets.append(real)
        except OSError:
            pass
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            cmdline = Path(f"/proc/{entry}/cmdline").read_bytes().decode("utf-8", "ignore")
            flat = cmdline.replace("\x00", " ")
            if " run " in flat and any(t in cmdline for t in targets):
                pids.append(int(entry))
        except OSError:
            continue
    return pids


def read_gpu_stats() -> dict[str, str]:
    info: dict[str, str] = {}
    for dev in sorted(glob.glob("/sys/class/drm/card*/device")):
        try:
            if Path(dev, "vendor").read_text().strip() != "0x1002":
                continue
            if Path(dev, "device").read_text().strip() != "0x73ff":
                continue
        except OSError:
            continue
        try:
            used = int(Path(dev, "mem_info_vram_used").read_text().strip())
            total = int(Path(dev, "mem_info_vram_total").read_text().strip())
            info["vram"] = f"{used / (1024**3):.2f} / {total / (1024**3):.2f} GB"
            info["vram_pct"] = f"{used * 100 / max(total, 1):.0f}%"
        except OSError:
            pass
        try:
            info["busy"] = f"{Path(dev, 'gpu_busy_percent').read_text().strip()}%"
        except OSError:
            pass
        for hw in glob.glob(os.path.join(dev, "hwmon", "hwmon*")):
            for key, fname, div, unit in [
                ("power", "power1_average", 1e6, "W"),
                ("gpu_temp", "temp2_input", 1000.0, "°C"),
                ("sclk", "freq1_input", 1e6, "MHz"),
            ]:
                try:
                    val = int(Path(hw, fname).read_text().strip()) / div
                    info[key] = f"{val:.0f}{unit}" if unit == "°C" else f"{val:.0f} {unit}"
                except OSError:
                    pass
        break
    return info


def read_cpu_and_ram() -> dict[str, str]:
    out: dict[str, str] = {}
    for hw in glob.glob("/sys/class/hwmon/hwmon*"):
        try:
            if Path(hw, "name").read_text().strip() == "k10temp":
                t = int(Path(hw, "temp1_input").read_text().strip()) / 1000
                out["cpu_temp"] = f"{t:.0f}°C"
                break
        except OSError:
            continue
    try:
        mem: dict[str, int] = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2:
                mem[parts[0].rstrip(":")] = int(parts[1])
        avail = mem.get("MemAvailable", 0) / (1024**2)
        total = mem.get("MemTotal", 1) / (1024**2)
        out["ram"] = f"{total - avail:.1f} / {total:.0f} GB"
    except OSError:
        pass
    return out


def read_last_log_metrics() -> dict[str, str]:
    res: dict[str, str] = {}
    log = LOGS_DIR / "last.log"
    if not log.exists():
        return res
    try:
        res["file"] = log.resolve().name
        size = log.stat().st_size
        with log.open("rb") as f:
            if size > 131072:
                f.seek(size - 131072)
            tail = f.read().decode("utf-8", "ignore").splitlines()
        for line in reversed(tail):
            if "gpu_work" not in res and "title frame GPU work:" in line:
                parts = []
                for k, lbl in [
                    ("submits_per_frame", "sub"),
                    ("gpu_busy_per_frame_ms", "busy"),
                    ("gap_per_frame_ms", "gap"),
                ]:
                    m = re.search(rf"{k}=([0-9.]+)", line)
                    if m:
                        parts.append(f"{lbl} {m.group(1)}")
                gm = re.search(r"gear=([a-z-]+)", line)
                if gm:
                    res["gear"] = gm.group(1)
                if parts:
                    res["gpu_work"] = " · ".join(parts)
            if "vram" not in res and "stats: pager_vram" in line:
                items = []
                for k, lbl in [
                    ("slab_mib", "slab"),
                    ("free", "free"),
                    ("budget_skips", "skips"),
                ]:
                    m = re.search(rf"{k}=([0-9]+)", line)
                    if m:
                        items.append(f"{lbl} {m.group(1)}{'M' if k == 'slab_mib' else ''}")
                pm = re.search(r"pressure=([A-Za-z]+)", line)
                if pm:
                    items.insert(0, pm.group(1))
                if items:
                    res["vram"] = " · ".join(items)
            if "gpu_work" in res and "vram" in res:
                break
    except OSError:
        pass
    return res


def dir_size_str(path: Path) -> str:
    if not path.exists():
        return "0 MB"
    total = 0
    for root, _, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    if total >= 1024**3:
        return f"{total / (1024**3):.2f} GB"
    return f"{total / (1024**2):.0f} MB"


def fork_dirty_count() -> int:
    if not (SRC_DIR / ".git").exists():
        return 0
    try:
        out = subprocess.check_output(
            ["git", "-C", str(SRC_DIR), "status", "--porcelain"],
            text=True,
            timeout=2,
            stderr=subprocess.DEVNULL,
        )
        return len([l for l in out.splitlines() if l.strip()])
    except Exception:
        return 0


def open_path(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True) if not target.suffix else None
    if target.exists():
        subprocess.Popen(["xdg-open", str(target)], start_new_session=True)


class AnimatedTux(Gtk.DrawingArea):
    """Interactive Red Hat Tux with hover tilt/bob, crimson glow aura, shimmer sweep, and click hop."""

    def __init__(self, image_path: Path, size: tuple[int, int] = (178, 212)) -> None:
        super().__init__()
        self.set_content_width(size[0])
        self.set_content_height(size[1])
        self.set_cursor_from_name("pointer")
        self._pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(image_path)) if image_path.exists() else None
        self._hover = False
        self._energy = 0.0
        self._phase = 0.0
        self._shimmer = -0.6
        self._hop = 0.0
        self._hop_vel = 0.0
        self._spin_kick = 0.0
        self._tick_id: int | None = None
        self._last_t = time.monotonic()

        self.set_draw_func(self._draw)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._on_enter)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

        click = Gtk.GestureClick()
        click.connect("pressed", self._on_click)
        self.add_controller(click)

    def _ensure_tick(self) -> None:
        if self._tick_id is None:
            self._last_t = time.monotonic()
            self._tick_id = GLib.timeout_add(16, self._step)

    def _on_enter(self, *_args) -> None:
        self._hover = True
        self._shimmer = -0.55
        self._ensure_tick()

    def _on_leave(self, *_args) -> None:
        self._hover = False
        self._ensure_tick()

    def _on_click(self, *_args) -> None:
        self._hop_vel = -260.0
        self._spin_kick = 0.24
        self._shimmer = -0.55
        self._ensure_tick()

    def _step(self) -> bool:
        now = time.monotonic()
        dt = min(0.05, max(0.001, now - self._last_t))
        self._last_t = now

        target = 1.0 if self._hover else 0.0
        self._energy += (target - self._energy) * min(1.0, dt * 11.0)
        if self._energy > 0.01:
            self._phase += dt * 4.4
            self._shimmer += dt * 1.45
            if self._shimmer > 1.8:
                self._shimmer = -0.9

        if abs(self._hop) > 0.05 or abs(self._hop_vel) > 0.5:
            self._hop_vel += 980.0 * dt
            self._hop += self._hop_vel * dt
            if self._hop > 0.0:
                self._hop = 0.0
                self._hop_vel = -self._hop_vel * 0.25 if abs(self._hop_vel) > 40 else 0.0
        self._spin_kick *= math.pow(0.04, dt)

        self.queue_draw()

        idle = (
            not self._hover
            and self._energy < 0.006
            and abs(self._hop) < 0.08
            and abs(self._hop_vel) < 0.8
            and abs(self._spin_kick) < 0.004
        )
        if idle:
            self._energy = 0.0
            self._hop = 0.0
            self._hop_vel = 0.0
            self._spin_kick = 0.0
            self._tick_id = None
            return False
        return True

    def _draw(self, _area, cr: cairo.Context, width: int, height: int) -> None:
        if self._pixbuf is None:
            return
        pw, ph = self._pixbuf.get_width(), self._pixbuf.get_height()
        base_scale = min((width * 0.82) / pw, (height * 0.82) / ph)

        e = self._energy
        bob_y = -math.sin(self._phase) * 6.5 * e + self._hop
        tilt = math.sin(self._phase * 0.85) * 0.085 * e + self._spin_kick
        scale = base_scale * (1.0 + 0.075 * e + 0.018 * math.sin(self._phase * 1.7) * e)

        cx = width * 0.5
        cy = height * 0.53 + bob_y

        if e > 0.01:
            glow = cairo.RadialGradient(cx, cy - 8, 8, cx, cy, min(width, height) * 0.52)
            glow.add_color_stop_rgba(0.0, 1.0, 0.20, 0.37, 0.40 * e)
            glow.add_color_stop_rgba(0.55, 0.86, 0.10, 0.26, 0.16 * e)
            glow.add_color_stop_rgba(1.0, 0.86, 0.10, 0.26, 0.0)
            cr.set_source(glow)
            cr.arc(cx, cy, min(width, height) * 0.54, 0, math.tau)
            cr.fill()

        cr.push_group()
        cr.save()
        cr.translate(cx, cy)
        cr.rotate(tilt)
        cr.scale(scale, scale)
        Gdk.cairo_set_source_pixbuf(cr, self._pixbuf, -pw / 2.0, -ph / 2.0)
        cr.paint()

        if e > 0.02 and -0.55 <= self._shimmer <= 1.55:
            cr.set_operator(cairo.OPERATOR_ATOP)
            sx = -pw * 0.7 + self._shimmer * pw * 1.4
            grad = cairo.LinearGradient(sx - pw * 0.24, -ph * 0.55, sx + pw * 0.24, ph * 0.55)
            grad.add_color_stop_rgba(0.0, 1.0, 0.90, 0.94, 0.0)
            grad.add_color_stop_rgba(0.42, 1.0, 0.96, 0.98, 0.0)
            grad.add_color_stop_rgba(0.50, 1.0, 0.96, 0.98, 0.42 * e)
            grad.add_color_stop_rgba(0.58, 1.0, 0.85, 0.90, 0.0)
            grad.add_color_stop_rgba(1.0, 1.0, 0.90, 0.94, 0.0)
            cr.set_source(grad)
            cr.rectangle(-pw, -ph, pw * 2, ph * 2)
            cr.fill()

        cr.restore()
        cr.pop_group_to_source()
        cr.paint()



DEFAULT_KEY_BINDS_PATH = Path.home() / "Applications/pengvin-v3/src/config/key-binds.rdr2.txt"
CUSTOM_BINDS_PATH = Path.home() / ".config/pengvin-4650g/bindings/keys.txt"
KEY_NAMES = "Space Enter Esc Tab Shift Ctrl Alt Backspace LeftClick RightClick MiddleClick Mouse4 Mouse5 WheelUp WheelDown A B C D E F G H I J K L M N O P Q R S T U V W X Y Z 0 1 2 3 4 5 6 7 8 9 F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 RightShift RightCtrl RightAlt CapsLock Insert Delete Home End PageUp PageDown ArrowUp ArrowDown ArrowLeft ArrowRight Comma Period Minus Equals LeftBracket RightBracket Semicolon Quote Slash Backslash Backquote Numpad0 Numpad1 Numpad2 Numpad3 Numpad4 Numpad5 Numpad6 Numpad7 Numpad8 Numpad9".split()
KEY_SET = {k.lower(): k for k in KEY_NAMES}
SINGLE_ACTIONS = {"MOVE_FORWARD", "MOVE_BACK", "MOVE_LEFT", "MOVE_RIGHT", "PARTIAL_PRESS"}
COMMON_ACTIONS = [
    "MOVE_FORWARD", "MOVE_BACK", "MOVE_LEFT", "MOVE_RIGHT", "PARTIAL_PRESS",
    "INPUT_SPRINT", "INPUT_JUMP", "INPUT_DUCK", "INPUT_COVER", "INPUT_ENTER",
    "INPUT_VEH_EXIT", "INPUT_VEH_HANDBRAKE", "INPUT_MAP", "INPUT_LOOK_BEHIND", "INPUT_NEXT_CAMERA",
]


def key_name_from_event(keyval, state) -> tuple[str | None, bool, bool, bool]:
    name = Gdk.keyval_name(keyval) or ""
    ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
    shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
    alt = bool(state & Gdk.ModifierType.ALT_MASK)
    mapping = {
        "space": "Space", "Return": "Enter", "KP_Enter": "Enter", "Escape": "Esc", "Tab": "Tab",
        "Shift_L": "Shift", "Shift_R": "RightShift", "Control_L": "Ctrl", "Control_R": "RightCtrl",
        "Alt_L": "Alt", "Alt_R": "RightAlt", "Caps_Lock": "CapsLock", "BackSpace": "Backspace",
        "Delete": "Delete", "Insert": "Insert", "Home": "Home", "End": "End",
        "Page_Up": "PageUp", "Page_Down": "PageDown", "Up": "ArrowUp", "Down": "ArrowDown",
        "Left": "ArrowLeft", "Right": "ArrowRight", "comma": "Comma", "period": "Period",
        "minus": "Minus", "equal": "Equals", "bracketleft": "LeftBracket", "bracketright": "RightBracket",
        "semicolon": "Semicolon", "apostrophe": "Quote", "slash": "Slash", "backslash": "Backslash",
        "grave": "Backquote",
    }
    if name in mapping:
        return mapping[name], ctrl, shift, alt
    if name.startswith("F") and name[1:].isdigit() and 1 <= int(name[1:]) <= 12:
        return name, ctrl, shift, alt
    if len(name) == 1 and name.isalpha():
        return name.upper(), ctrl, shift, alt
    if len(name) == 1 and name.isdigit():
        return name, ctrl, shift, alt
    if name.startswith("KP_") and name[3:].isdigit():
        return "Numpad" + name[3:], ctrl, shift, alt
    return None, ctrl, shift, alt


def readable_action(name: str) -> str:
    special = {
        "INPUT_ENTER": "Enter vehicle", "INPUT_VEH_EXIT": "Exit vehicle",
        "INPUT_NEXT_CAMERA": "Change camera", "INPUT_FRONTEND_PAUSE": "Pause", "INPUT_DUCK": "Crouch",
    }
    if name in special:
        return special[name]
    label = name.replace("INPUT_", "").replace("VEH_", "Vehicle ").replace("FRONTEND_", "Menu ").replace("_", " ").lower()
    return label[:1].upper() + label[1:]


def binds_text_from_config(cfg: dict) -> tuple[str, str]:
    raw = cfg.get("input", {}).get("key_binds", "built-in")
    if isinstance(raw, dict):
        return str(raw.get("keys", "")), "inline"
    if isinstance(raw, str) and raw != "built-in":
        path = Path(raw)
        if path.exists():
            try:
                return path.read_text(encoding="utf-8"), "file"
            except OSError:
                pass
    if DEFAULT_KEY_BINDS_PATH.exists():
        try:
            return DEFAULT_KEY_BINDS_PATH.read_text(encoding="utf-8"), "built-in"
        except OSError:
            pass
    return "", "built-in"


def split_key_suffix(token: str) -> tuple[str, str]:
    for mark in ("!", "^", "@"):
        if token.endswith(mark):
            return token[:-1], mark
    return token, ""


def parse_bind_rows(lines: list[str]) -> list[dict]:
    rows: list[dict] = []
    for li, line in enumerate(lines):
        body = line.split("#", 1)[0]
        if "=" not in body:
            continue
        action, keys = body.split("=", 1)
        action = action.strip()
        if not action:
            continue
        single = action in SINGLE_ACTIONS or action.startswith("PAD_")
        if single:
            key, suffix = split_key_suffix(keys.strip())
            if key:
                rows.append({"action": action, "key": key, "suffix": suffix, "line_index": li, "part_index": 0, "single": True})
        else:
            for pi, part in enumerate(keys.split(",")):
                stripped = part.strip()
                if not stripped:
                    continue
                token = stripped.split()[0]
                key, suffix = split_key_suffix(token)
                if key:
                    rows.append({"action": action, "key": key, "suffix": suffix, "line_index": li, "part_index": pi, "single": False})
    return rows


def set_row_key(lines: list[str], row: dict, new_key: str) -> None:
    line = lines[row["line_index"]]
    nl = "\n" if line.endswith("\n") else ""
    raw = line[:-1] if nl else line
    body, sep, comment = raw.partition("#")
    if "=" not in body:
        return
    action, keys = body.split("=", 1)
    suffix = row.get("suffix", "")
    if row["single"]:
        lead = keys[: len(keys) - len(keys.lstrip())]
        trail = keys[len(keys.rstrip()):]
        keys = lead + new_key + suffix + trail
    else:
        parts = keys.split(",")
        idx = row["part_index"]
        if idx < len(parts):
            part = parts[idx]
            stripped = part.strip()
            token = stripped.split()[0] if stripped else ""
            rest = stripped[len(token):]
            lead = part[: len(part) - len(part.lstrip())]
            trail = part[len(part.rstrip()):]
            parts[idx] = lead + new_key + suffix + rest + trail
        keys = ",".join(parts)
    lines[row["line_index"]] = action + "=" + keys + (("#" + comment) if sep else "") + nl


PC_BASE_DEFAULTS: dict[tuple[str, str], object] = {
    ("graphics", "damage_models_enabled"): True,
    ("input", "keyboard_mouse"): True,
    ("input", "keyboard_to_title"): False,
    ("input", "phone_walk"): True,
    ("input", "adaptive_triggers"): False,
    ("input", "trigger_strength"): 0.0,
    ("input", "rumble_strength"): 0.0,
    ("input", "steam_haptics"): False,
    ("input", "haptics_strength"): 0.0,
    ("input", "light_bar_brightness"): 0.0,
    ("input", "background_gamepad"): False,
    ("input", "mouse_capture"): False,
    ("audio", "controller_speaker"): False,
}


def ensure_pc_base_config(path: Path = CONFIG_PATH) -> None:
    """Enforces pure-PC (no gamepad feedback/features) and damage models on config.toml."""
    if not path.exists():
        return
    try:
        cfg = read_config()
    except Exception:
        return
    missing_or_diff = {
        (sec, key): val
        for (sec, key), val in PC_BASE_DEFAULTS.items()
        if cfg.get(sec, {}).get(key) != val
    }
    if missing_or_diff:
        try:
            update_toml_keys(path, missing_or_diff)
        except Exception:
            pass


class LauncherWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, start_page: str = "home") -> None:
        super().__init__(application=app, title="Red Tux Slop")
        self.set_default_size(940, 700)
        self.set_size_request(780, 560)
        self.lcfg = load_launcher_cfg()
        self.lang = self.lcfg.get("language", "ru")
        self._loading = True
        ensure_pc_base_config()
        self.cfg = read_config()
        self.upd_cfg = updater.load_updater_config()
        self._nav_buttons: dict[str, Gtk.Button] = {}
        self._widgets: dict[tuple[str, str], object] = {}
        self._cur_page = start_page

        self._build_ui()
        self._select_page(self._cur_page)
        self._loading = False
        self._refresh_stats()
        GLib.timeout_add_seconds(3, self._refresh_stats)

        if self.upd_cfg.get("auto_check"):
            self._run_check_updates()

    def t(self, key: str, **kw) -> str:
        text = I18N.get(self.lang, I18N["ru"]).get(key, I18N["en"].get(key, key))
        return text.format(**kw) if kw else text

    def _switch_lang(self, code: str) -> None:
        if code == self.lang or code not in I18N:
            return
        self.lang = code
        self.lcfg["language"] = code
        save_launcher_cfg(self.lcfg)
        self._loading = True
        self._nav_buttons.clear()
        self._widgets.clear()
        self._build_ui()
        self._select_page(self._cur_page)
        self._loading = False
        self._refresh_stats()

    def _build_ui(self) -> None:
        overlay = Gtk.Overlay()
        self.set_content(overlay)

        if BG_IMAGE.exists():
            bg_pic = Gtk.Picture.new_for_filename(str(BG_IMAGE))
            bg_pic.set_content_fit(Gtk.ContentFit.COVER)
            bg_pic.set_can_shrink(True)
            bg_pic.set_hexpand(True)
            bg_pic.set_vexpand(True)
            overlay.set_child(bg_pic)
        else:
            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            spacer.set_vexpand(True)
            overlay.set_child(spacer)

        scrim = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scrim.add_css_class("bg-scrim")
        scrim.set_hexpand(True)
        scrim.set_vexpand(True)
        overlay.add_overlay(scrim)

        header = Adw.HeaderBar()
        header.set_show_title(False)
        scrim.append(header)

        main_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        main_row.set_vexpand(True)
        scrim.append(main_row)
        main_row.append(self._build_sidebar())

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        right.set_hexpand(True)
        right.set_vexpand(True)
        main_row.append(right)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(140)
        self.stack.set_vexpand(True)
        right.append(self.stack)

        self.stack.add_named(self._build_home_page(), "home")
        self.stack.add_named(self._build_mods_page(), "mods")
        self.stack.add_named(self._build_saves_page(), "saves")
        self.stack.add_named(self._build_graphics_page(), "graphics")
        self.stack.add_named(self._build_adaptive_page(), "adaptive")
        self.stack.add_named(self._build_tuning_page(), "tuning")
        self.stack.add_named(self._build_display_page(), "display")
        self.stack.add_named(self._build_controls_page(), "controls")
        self.stack.add_named(self._build_monitor_page(), "monitor")
        self.stack.add_named(self._build_updates_page(), "updates")

        footer_wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        footer_wrap.add_css_class("footer-bar")
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        footer.set_margin_start(22)
        footer.set_margin_end(22)
        footer.set_margin_top(8)
        footer.set_margin_bottom(9)
        footer.set_hexpand(True)
        self.footer_lbl = Gtk.Label(label=f"{CONFIG_PATH}", xalign=0)
        self.footer_lbl.add_css_class("footer-note")
        self.footer_lbl.set_hexpand(True)
        footer.append(self.footer_lbl)
        self.footer_hw = Gtk.Label(label="", xalign=1)
        self.footer_hw.add_css_class("footer-note")
        footer.append(self.footer_hw)
        footer_wrap.append(footer)
        scrim.append(footer_wrap)

    def _build_sidebar(self) -> Gtk.Widget:
        sb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sb.add_css_class("sidebar")
        sb.set_size_request(218, -1)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        inner.set_margin_start(12)
        inner.set_margin_end(12)
        inner.set_margin_top(16)
        inner.set_margin_bottom(14)
        inner.set_vexpand(True)
        sb.append(inner)

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        brand.set_margin_start(4)
        brand.set_margin_bottom(10)
        if TUX_ICON.exists():
            ico = Gtk.Picture.new_for_filename(str(TUX_ICON))
            ico.set_content_fit(Gtk.ContentFit.CONTAIN)
            ico.set_size_request(34, 34)
            brand.append(ico)
        bt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        bt.set_valign(Gtk.Align.CENTER)
        l1 = Gtk.Label(label="RED TUX SLOP", xalign=0)
        l1.add_css_class("brand-title")
        l2 = Gtk.Label(label=f"PENGVIN FORK · V{updater.LAUNCHER_VERSION}", xalign=0)
        l2.add_css_class("brand-sub")
        bt.append(l1)
        bt.append(l2)
        brand.append(bt)
        inner.append(brand)

        def add_section(text: str) -> None:
            lbl = Gtk.Label(label=text, xalign=0)
            lbl.add_css_class("nav-section")
            inner.append(lbl)

        def add_nav(key: str, label: str, icon_name: str) -> None:
            btn = Gtk.Button()
            btn.add_css_class("nav-btn")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            img = Gtk.Image.new_from_icon_name(icon_name)
            img.set_pixel_size(16)
            txt = Gtk.Label(label=label, xalign=0)
            row.append(img)
            row.append(txt)
            btn.set_child(row)
            btn.connect("clicked", lambda *_, k=key: self._select_page(k))
            inner.append(btn)
            self._nav_buttons[key] = btn

        add_section(self.t("sec_main"))
        add_nav("home", self.t("nav_home"), "user-home-symbolic")
        add_nav("mods", self.t("nav_mods"), "application-x-addon-symbolic")
        add_nav("saves", self.t("nav_saves"), "document-save-symbolic")
        add_nav("monitor", self.t("nav_monitor"), "utilities-system-monitor-symbolic")

        add_section(self.t("sec_settings"))
        add_nav("graphics", self.t("nav_graphics"), "applications-graphics-symbolic")
        add_nav("adaptive", self.t("nav_adaptive"), "applications-engineering-symbolic")
        add_nav("tuning", self.t("nav_tuning"), "emblem-system-symbolic")
        add_nav("display", self.t("nav_display"), "video-display-symbolic")
        add_nav("controls", self.t("nav_controls"), "input-keyboard-symbolic")

        add_section(self.t("sec_project"))
        add_nav("updates", self.t("nav_updates"), "software-update-available-symbolic")

        spacer = Gtk.Box()
        spacer.set_vexpand(True)
        inner.append(spacer)

        # Quick RU / EN / ZH / ES / DE / PT grid
        lang_grid = Gtk.Grid(column_spacing=4, row_spacing=4)
        lang_grid.set_column_homogeneous(True)
        lang_grid.set_halign(Gtk.Align.FILL)
        lang_grid.set_margin_bottom(6)
        for i, code in enumerate(("ru", "en", "zh", "es", "de", "pt")):
            b = Gtk.Button(label=code.upper())
            b.add_css_class("lang-btn")
            if code == self.lang:
                b.add_css_class("active")
            b.connect("clicked", lambda *_, c=code: self._switch_lang(c))
            lang_grid.attach(b, i % 3, i // 3, 1, 1)
        inner.append(lang_grid)

        self.sb_status = Gtk.Label(label=self.t("ready"), xalign=0.5)
        self.sb_status.add_css_class("status-chip")
        inner.append(self.sb_status)
        return sb

    def _select_page(self, key: str) -> None:
        self._cur_page = key
        self.stack.set_visible_child_name(key)
        for k, btn in self._nav_buttons.items():
            if k == key:
                btn.add_css_class("active")
            else:
                btn.remove_css_class("active")
        if key == "monitor":
            self.lbl_cache_sz.set_text(dir_size_str(CACHE_DIR))
        elif key == "mods":
            self._populate_mods_list()
        elif key == "saves":
            self._populate_saves_list()
        elif key == "adaptive":
            self._ad_on_show()

    def _page_shell(self, title: str, subtitle: str) -> tuple[Gtk.ScrolledWindow, Gtk.Box]:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_margin_start(28)
        body.set_margin_end(28)
        body.set_margin_top(20)
        body.set_margin_bottom(20)
        scroll.set_child(body)

        hdr = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        t = Gtk.Label(label=title, xalign=0)
        t.add_css_class("page-title")
        s = Gtk.Label(label=subtitle, xalign=0)
        s.add_css_class("page-sub")
        hdr.append(t)
        hdr.append(s)
        body.append(hdr)
        return scroll, body

    def _build_home_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        body.set_margin_start(28)
        body.set_margin_end(28)
        body.set_margin_top(20)
        body.set_margin_bottom(20)
        scroll.set_child(body)

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        hero.add_css_class("hero-card")
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=22)
        inner.set_margin_start(26)
        inner.set_margin_end(26)
        inner.set_margin_top(20)
        inner.set_margin_bottom(20)
        inner.set_hexpand(True)
        hero.append(inner)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        left.set_hexpand(True)
        left.set_valign(Gtk.Align.CENTER)

        chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status_chip = Gtk.Label(label=self.t("ready"))
        self.status_chip.add_css_class("status-chip")
        chips.append(self.status_chip)

        dirty = fork_dirty_count()
        self.chip_src = Gtk.Label(label=self.t("src_dirty", n=dirty) if dirty > 0 else self.t("src_clean"))
        self.chip_src.add_css_class("status-chip")
        if dirty > 0:
            self.chip_src.add_css_class("dirty")
        chips.append(self.chip_src)
        left.append(chips)

        lbl_title = Gtk.Label(xalign=0)
        lbl_title.set_markup(
            '<span foreground="#ff335c">RED</span> <span foreground="#ffffff">TUX</span> '
            '<span foreground="#cabec4">SLOP</span>'
        )
        lbl_title.add_css_class("hero-title")
        left.append(lbl_title)

        lbl_sub = Gtk.Label(label="PengVIn fork  ·  Linux  ·  AMD RDNA2 8GB  ·  AMD Ryzen", xalign=0)
        lbl_sub.add_css_class("hero-sub")
        lbl_sub.set_wrap(True)
        left.append(lbl_sub)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btn_row.set_margin_top(10)
        self.btn_play = Gtk.Button(label=self.t("play"))
        self.btn_play.add_css_class("play-btn")
        self.btn_play.connect("clicked", self.on_play_clicked)
        btn_row.append(self.btn_play)

        btn_log = Gtk.Button(label=self.t("last_log"))
        btn_log.add_css_class("quiet-btn")
        btn_log.set_valign(Gtk.Align.CENTER)
        btn_log.connect("clicked", lambda *_: open_path(LOGS_DIR / "last.log"))
        btn_row.append(btn_log)
        left.append(btn_row)

        ver_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ver_row.set_margin_top(6)
        cur_ver = self.lcfg.get("version", "v4-unstable")
        self._ver_btns: dict[str, Gtk.Button] = {}
        for vid, vlabel_key, vpath in BUILD_VERSIONS:
            vb = Gtk.Button(label=self.t(vlabel_key))
            vb.add_css_class("lang-btn")
            if vid == cur_ver:
                vb.add_css_class("active")
            vb.set_tooltip_text(str(vpath))
            vb.connect("clicked", lambda *_, k=vid: self._select_version(k))
            ver_row.append(vb)
            self._ver_btns[vid] = vb
        left.append(ver_row)

        inner.append(left)
        self.tux_widget = AnimatedTux(TUX_IMAGE, size=(178, 212))
        self.tux_widget.set_valign(Gtk.Align.CENTER)
        inner.append(self.tux_widget)
        body.append(hero)

        lbl_s = Gtk.Label(label=self.t("hw_status"), xalign=0)
        lbl_s.add_css_class("section-label")
        body.append(lbl_s)

        grid = Gtk.Grid(column_spacing=10, row_spacing=10)
        grid.set_column_homogeneous(True)
        c1, self.h_vram = self._metric_card("GPU VRAM")
        c2, self.h_gpu = self._metric_card("GPU / PPT")
        c3, self.h_temp = self._metric_card("GPU / CPU")
        c4, self.h_ram = self._metric_card("RAM")
        grid.attach(c1, 0, 0, 1, 1)
        grid.attach(c2, 1, 0, 1, 1)
        grid.attach(c3, 2, 0, 1, 1)
        grid.attach(c4, 3, 0, 1, 1)
        body.append(grid)

        lbl_p = Gtk.Label(label=self.t("quick_presets"), xalign=0)
        lbl_p.add_css_class("section-label")
        body.append(lbl_p)

        presets = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        presets.set_homogeneous(True)
        preset_defs = [
            (
                self.t("preset_bal"), self.t("preset_bal_d"),
                {
                    ("display", "upscaler_quality"): "balanced", ("display", "fsr4_model"): "lite",
                    ("display", "ray_traced_lighting"): True, ("display", "ray_traced_reflections"): False,
                    ("display", "ray_traced_shadows"): False, ("display", "texture_detail"): "half",
                    ("display", "frame_generation"): "fsr", ("display", "frame_generation_frames"): 2,
                    ("display", "fsr_paced"): True,
                },
            ),
            (
                self.t("preset_qual"), self.t("preset_qual_d"),
                {
                    ("display", "upscaler_quality"): "quality", ("display", "fsr4_model"): "auto",
                    ("display", "ray_traced_lighting"): True, ("display", "ray_traced_reflections"): False,
                    ("display", "ray_traced_shadows"): False, ("display", "texture_detail"): "half",
                    ("display", "frame_generation"): "fsr", ("display", "frame_generation_frames"): 2,
                    ("display", "fsr_paced"): True,
                },
            ),
            (
                self.t("preset_fps"), self.t("preset_fps_d"),
                {
                    ("display", "upscaler_quality"): "performance", ("display", "fsr4_model"): "lite",
                    ("display", "ray_traced_lighting"): False, ("display", "ray_traced_reflections"): False,
                    ("display", "ray_traced_shadows"): False, ("display", "texture_detail"): "half",
                    ("display", "heat_haze"): False, ("display", "depth_of_field"): False,
                    ("display", "vignette"): False, ("display", "frame_generation"): "fsr",
                    ("display", "frame_generation_frames"): 2, ("display", "fsr_paced"): True,
                },
            ),
        ]
        for pname, pdesc, pupd in preset_defs:
            b = Gtk.Button()
            b.add_css_class("preset-btn")
            vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            ln = Gtk.Label(label=pname, xalign=0)
            ln.add_css_class("preset-name")
            ld = Gtk.Label(label=pdesc, xalign=0)
            ld.add_css_class("preset-desc")
            vb.append(ln)
            vb.append(ld)
            b.set_child(vb)
            b.connect("clicked", lambda *_, u=pupd, n=pname: self._apply_preset(n, u))
            presets.append(b)
        body.append(presets)

        self.home_run_box = Adw.ActionRow(title=self.t("last_run"), subtitle="—")
        lb = Gtk.ListBox()
        lb.set_selection_mode(Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        lb.append(self.home_run_box)
        body.append(lb)
        return scroll

    def _build_mods_page(self) -> Gtk.Widget:
        scroll, body = self._page_shell(self.t("pg_mods"), self.t("pg_mods_s"))

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_copy = Gtk.Button(label=self.t("mods_copy_stock"))
        b_copy.add_css_class("quiet-btn")
        b_copy.connect("clicked", self._on_copy_stock_mods)
        b_add = Gtk.Button(label=self.t("mods_add"))
        b_add.add_css_class("quiet-btn")
        b_add.connect("clicked", self._on_add_mod_file)
        b_open = Gtk.Button(label=self.t("mods_open"))
        b_open.add_css_class("quiet-btn")
        b_open.connect("clicked", lambda *_: open_path(MODS_DIR))
        bar.append(b_copy)
        bar.append(b_add)
        bar.append(b_open)
        body.append(bar)

        self.mods_list = Gtk.ListBox()
        self.mods_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.mods_list.add_css_class("boxed-list")
        body.append(self.mods_list)
        return scroll

    def _populate_mods_list(self) -> None:
        while (child := self.mods_list.get_first_child()) is not None:
            self.mods_list.remove(child)
        mods = scan_mods(MODS_DIR)
        if not mods:
            self.mods_list.append(Adw.ActionRow(title=self.t("mods_empty")))
            return
        for mod in mods:
            sub = mod["desc"] or (f"v{mod['version']}" if mod["version"] else mod["path"].name)
            title = f"{mod['name']}  v{mod['version']}" if mod["version"] else mod["name"]
            row = Adw.SwitchRow(title=title, subtitle=sub)
            row.set_active(bool(mod["enabled"]))

            def on_toggled(r, _pspec, m=mod):
                try:
                    toggle_mod(m, bool(r.get_active()))
                    self._set_footer(self.t("saved"), "ok")
                except Exception as e:
                    self._set_footer(f"Error: {e}", "err")

            row.connect("notify::active", on_toggled)
            self.mods_list.append(row)

    def _on_copy_stock_mods(self, *_args) -> None:
        try:
            n = copy_stock_mods()
            self._populate_mods_list()
            self._set_footer(self.t("mods_copied", n=n), "ok")
        except Exception as e:
            self._set_footer(f"Error: {e}", "err")

    def _on_add_mod_file(self, *_args) -> None:
        dlg = Gtk.FileDialog(title=self.t("mods_add"))
        flt = Gtk.FileFilter()
        flt.set_name("Linux mod (*.so)")
        flt.add_pattern("*.so")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(flt)
        dlg.set_filters(filters)

        def on_done(d, res):
            try:
                f = d.open_finish(res)
                src = Path(f.get_path())
                MODS_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, MODS_DIR / src.name)
                self._populate_mods_list()
                self._set_footer(f"+ {src.name}", "ok")
            except Exception:
                pass

        dlg.open(self, None, on_done)

    def _build_saves_page(self) -> Gtk.Widget:
        scroll, body = self._page_shell(self.t("pg_saves"), self.t("pg_saves_s"))

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_bk = Gtk.Button(label=self.t("saves_backup"))
        b_bk.add_css_class("quiet-btn")
        b_bk.connect("clicked", self._on_create_backup)
        b_open = Gtk.Button(label=self.t("saves_open"))
        b_open.add_css_class("quiet-btn")
        b_open.connect("clicked", lambda *_: open_path(SAVES_DIR))
        b_open_bk = Gtk.Button(label=self.t("saves_open_bk"))
        b_open_bk.add_css_class("quiet-btn")
        b_open_bk.connect("clicked", lambda *_: open_path(BACKUPS_DIR))
        bar.append(b_bk)
        bar.append(b_open)
        bar.append(b_open_bk)
        body.append(bar)

        self.saves_list = Gtk.ListBox()
        self.saves_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.saves_list.add_css_class("boxed-list")
        body.append(self.saves_list)
        return scroll

    def _populate_saves_list(self) -> None:
        while (child := self.saves_list.get_first_child()) is not None:
            self.saves_list.remove(child)
        cur_row = Adw.ActionRow(
            title=str(SAVES_DIR),
            subtitle=f"{dir_size_str(SAVES_DIR)}",
        )
        self.saves_list.append(cur_row)
        if not BACKUPS_DIR.exists():
            self.saves_list.append(Adw.ActionRow(title=self.t("saves_none")))
            return
        bks = sorted([p for p in BACKUPS_DIR.iterdir() if p.is_dir()], reverse=True)
        if not bks:
            self.saves_list.append(Adw.ActionRow(title=self.t("saves_none")))
            return
        for bk in bks[:12]:
            self.saves_list.append(Adw.ActionRow(title=bk.name, subtitle=dir_size_str(bk)))

    def _on_create_backup(self, *_args) -> None:
        try:
            BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            dest = BACKUPS_DIR / f"save-{stamp}"
            if SAVES_DIR.exists():
                shutil.copytree(SAVES_DIR, dest)
                self._populate_saves_list()
                self._set_footer(self.t("saves_bk_done", name=dest.name), "ok")
        except Exception as e:
            self._set_footer(f"Error: {e}", "err")

    def _apply_preset(self, name: str, updates: dict[tuple[str, str], object]) -> None:
        self._save(updates, self.t("preset_applied", name=name))
        self._loading = True
        for (sec, key), val in updates.items():
            w = self._widgets.get((sec, key))
            if isinstance(w, Adw.SwitchRow):
                w.set_active(bool(val))
            elif isinstance(w, tuple) and isinstance(w[0], Adw.ComboRow):
                row, opts = w
                for i, (_, ov) in enumerate(opts):
                    if ov == val:
                        row.set_selected(i)
                        break
        self._loading = False

    def _build_graphics_page(self) -> Gtk.Widget:
        scroll, body = self._page_shell(self.t("pg_gfx"), self.t("pg_gfx_s"))
        lb_con = self._section(body, self.t("preset_console"))
        self._add_combo(
            lb_con, self.t("preset_console"), self.t("preset_console_sub"),
            "graphics", "preset",
            [("Xbox Series S", "series_s"), ("Xbox Series X", "series_x"), ("PS5", "ps5"), ("PS5 Pro", "ps5_pro")],
            "series_s",
        )
        con_hint = Gtk.Label(label=self.t("preset_console_hint"), xalign=0)
        con_hint.add_css_class("page-sub")
        con_hint.set_wrap(True)
        body.append(con_hint)

        lb_up = self._section(body, "FSR 4 & FG")
        self._add_combo(
            lb_up, "FSR 4", "upscaler_quality",
            "display", "upscaler_quality",
            [("Quality", "quality"), ("Balanced", "balanced"), ("Performance", "performance")], "balanced",
        )
        self._add_combo(
            lb_up, "FSR 4 model", "lite = faster on RDNA 2",
            "display", "fsr4_model",
            [("Lite", "lite"), ("Auto", "auto"), ("INT8 (RDNA 2)", "int8_rdna2"), ("INT8", "int8"), ("FP8", "fp8")], "lite",
        )
        sharp_row = Adw.ActionRow(title="FSR sharpness", subtitle="0.00 – 1.00")
        sharp_val = float(self._cfg_get("display", "fsr_sharpness", 0.25))
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.0, 1.0, 0.05)
        scale.set_size_request(180, -1)
        scale.set_valign(Gtk.Align.CENTER)
        scale.set_value(sharp_val)
        scale_lbl = Gtk.Label(label=f"{sharp_val:.2f}")
        scale_lbl.add_css_class("metric-key")
        scale_lbl.set_width_chars(4)

        def on_sharp(s):
            v = round(s.get_value(), 2)
            scale_lbl.set_text(f"{v:.2f}")
            self._save({("display", "fsr_sharpness"): v})

        scale.connect("value-changed", on_sharp)
        sharp_row.add_suffix(scale_lbl)
        sharp_row.add_suffix(scale)
        lb_up.append(sharp_row)

        fg_row = self._add_combo(
            lb_up, "Frame Generation", "FSR 2x (keeps fsr_paced = true)",
            "display", "frame_generation",
            [("FSR 2x", "fsr"), ("Off", "off")], "fsr",
        )
        fg_row.connect(
            "notify::selected",
            lambda r, _: self._save(
                {("display", "frame_generation_frames"): 2, ("display", "fsr_paced"): True}
                if r.get_selected() == 0
                else {("display", "frame_generation"): "off"}
            ),
        )

        lb_rt = self._section(body, "RT & FX")
        self._add_combo(
            lb_rt, "Texture detail", "half saves VRAM on 8 GB",
            "display", "texture_detail", [("Half (8 GB)", "half"), ("Full", "full")], "half",
        )
        self._add_switch(lb_rt, "RT Lighting", "ray_traced_lighting", "display", "ray_traced_lighting", True)
        self._add_switch(lb_rt, "RT Reflections", "ray_traced_reflections", "display", "ray_traced_reflections", False)
        self._add_switch(lb_rt, "RT Shadows", "ray_traced_shadows", "display", "ray_traced_shadows", False)
        self._add_switch(lb_rt, "Vignette", "vignette", "display", "vignette", False)
        self._add_switch(lb_rt, "Depth of Field", "depth_of_field", "display", "depth_of_field", False)
        self._add_switch(lb_rt, "Heat Haze", "heat_haze", "display", "heat_haze", False)
        return scroll

    # ------------------------------------------------------------------
    # Adaptive settings page
    # ------------------------------------------------------------------
    def _ad_on_show(self) -> None:
        if hasattr(self, "ad_warn"):
            self.ad_warn.set_visible(bool(find_game_pids()))
        if not hasattr(self, "hw_scan"):
            self.hw_scan = adaptive.load_scan()
        self._ad_refresh_hw()
        self._ad_update_goal_label()

    def _ad_refresh_hw(self) -> None:
        if not hasattr(self, "ad_rows"):
            return
        hw = getattr(self, "hw_scan", None)
        if not hw:
            for row in self.ad_rows.values():
                row.set_subtitle("—")
            return
        cpu, gpu, ram, disp, osi = hw["cpu"], hw["gpu"], hw["ram"], hw["display"], hw["os"]
        cpu_oc = f" · {self.t('ad_oc', pct=round(cpu['oc_pct']))}" if cpu.get("oc") else ""
        cpu_est = f" · {self.t('ad_est')}" if cpu.get("estimated") else ""
        self.ad_rows["cpu"].set_subtitle(
            f"{cpu['name']} · {cpu['arch']} · {cpu['cores']}C/{cpu['threads']}T · "
            f"{cpu['base_ghz']:.2f}–{cpu['boost_ghz']:.2f} ГГц · L3 {cpu['l3_mb']:.0f} МБ · "
            f"ST {cpu['score_st']:.0f} / MT {cpu['score_mt']:.0f}{cpu_oc}{cpu_est}"
        )
        gpu_oc = f" · {self.t('ad_oc', pct=round(gpu['oc_pct']))}" if gpu.get("oc") else ""
        gpu_est = f" · {self.t('ad_est')}" if gpu.get("estimated") else ""
        clk = f"{gpu['boost_mhz']} МГц"
        if gpu.get("oc") and gpu.get("max_sclk_mhz"):
            clk += f" → {gpu['max_sclk_mhz']} МГц"
        pcie = f" · {gpu['pcie']}" if gpu.get("pcie") else ""
        self.ad_rows["gpu"].set_subtitle(
            f"{gpu['name']} · {gpu['arch']} · {gpu['vram_gb']:.0f} ГБ · {gpu['cu']} CU · "
            f"{gpu['bandwidth_gbs']:.0f} ГБ/с · {clk}{pcie}{gpu_oc}{gpu_est}"
        )
        meas = f" (измерено {ram['measured_gbs']:.0f})" if ram.get("measured_gbs") else ""
        self.ad_rows["ram"].set_subtitle(
            f"{ram['total_gb']:.0f} ГБ {ram['type']}-{ram['speed_mts']} ×{ram['channels']} · "
            f"~{ram['bandwidth_gbs']:.0f} ГБ/с{meas}"
        )
        self.ad_rows["disp"].set_subtitle(
            f"{disp['output']} · {disp['width']}×{disp['height']} @ {disp['refresh_hz']:.0f} Гц"
        )
        self.ad_rows["os"].set_subtitle(
            f"{osi['name']} · kernel {osi['kernel']} · {osi['session']}/{osi['desktop']} · Mesa {osi['mesa']}"
        )

    def _ad_set_status(self) -> None:
        if not hasattr(self, "ad_status") or getattr(self, "_ad_scanning", False):
            return
        hw = getattr(self, "hw_scan", None)
        if hw:
            self.ad_status.set_text(self.t("ad_scan_done", sec=hw.get("duration_s", 0), ts=hw.get("timestamp", "")))
        else:
            self.ad_status.set_text(self.t("ad_scan_none"))

    def _ad_start_scan(self, *_args) -> None:
        if getattr(self, "_ad_scanning", False):
            return
        self._ad_scanning = True
        self.ad_scan_btn.set_sensitive(False)
        self.ad_progress.set_visible(True)
        self.ad_progress.pulse()
        self.ad_status.set_text(self.t("ad_scan_running"))
        GLib.timeout_add(120, self._ad_pulse)

        def progress(msg: str) -> None:
            GLib.idle_add(self._ad_progress, msg)

        def worker() -> None:
            try:
                scan = adaptive.scan_hardware(progress=progress, bench=True)
                adaptive.save_scan(scan)
                GLib.idle_add(self._ad_scan_done, scan, None)
            except Exception as e:  # noqa: BLE001
                GLib.idle_add(self._ad_scan_done, None, str(e))

        threading.Thread(target=worker, daemon=True).start()

    def _ad_pulse(self) -> bool:
        if not getattr(self, "_ad_scanning", False):
            return False
        if hasattr(self, "ad_progress"):
            self.ad_progress.pulse()
        return True

    def _ad_progress(self, msg: str) -> bool:
        if hasattr(self, "ad_status") and getattr(self, "_ad_scanning", False):
            self.ad_status.set_text(msg)
        return False

    def _ad_scan_done(self, scan, err) -> bool:
        self._ad_scanning = False
        if hasattr(self, "ad_scan_btn"):
            self.ad_scan_btn.set_sensitive(True)
        if hasattr(self, "ad_progress"):
            self.ad_progress.set_visible(False)
        if err:
            if hasattr(self, "ad_status"):
                self.ad_status.set_text(self.t("ad_scan_failed", err=err))
            self._set_footer(self.t("ad_scan_failed", err=err), "err")
            return False
        self.hw_scan = scan
        self.hw_rec = None
        self._ad_refresh_hw()
        self._ad_set_status()
        self._ad_update_goal_label()
        self._ad_clear_rec()
        self._set_footer(self.t("ad_scan_done", sec=scan.get("duration_s", 0), ts=scan.get("timestamp", "")), "ok")
        return False

    def _ad_on_fps_changed(self, row, _pspec) -> None:
        fps = int(row.get_value())
        self.lcfg["adaptive_fps"] = fps
        save_launcher_cfg(self.lcfg)
        self._ad_update_goal_label()

    def _ad_update_goal_label(self) -> None:
        if not hasattr(self, "ad_eff_lbl") or not hasattr(self, "ad_fps_row"):
            return
        fps = int(self.ad_fps_row.get_value())
        eff = fps * (1.0 + adaptive.HEADROOM)
        text = self.t("ad_eff", eff=f"{eff:.0f}", fps=fps)
        hw = getattr(self, "hw_scan", None)
        hz = (hw or {}).get("display", {}).get("refresh_hz", 0) or 0
        if hz and fps > hz + 1:
            text += f" · {self.t('ad_refresh_note', hz=f'{hz:.0f}')}"
        self.ad_eff_lbl.set_text(text)

    def _ad_clear_rec(self) -> None:
        if not hasattr(self, "ad_rec_box"):
            return
        self.ad_rec_box.set_visible(False)
        for lbl in (self.ad_pred_lbl, self.ad_profile_lbl, self.ad_notes_lbl):
            lbl.set_text("")
        for lb in (self.ad_settings_lb, self.ad_alts_lb):
            while (child := lb.get_first_child()) is not None:
                lb.remove(child)

    def _ad_recommend(self, *_args) -> None:
        hw = getattr(self, "hw_scan", None)
        if not hw:
            self._set_footer(self.t("ad_no_scan"), "err")
            return
        fps = int(self.ad_fps_row.get_value())
        try:
            rec = adaptive.recommend(hw, fps)
        except Exception as e:  # noqa: BLE001
            self._set_footer(f"Error: {e}", "err")
            return
        self.hw_rec = rec
        self._ad_show_rec(rec)
        self._set_footer(self.t("ad_pred", fps=f"{rec['predicted_fps']:.0f}", base=f"{rec['predicted_base_fps']:.0f}"), "ok")

    def _ad_show_rec(self, rec: dict) -> None:
        self.ad_rec_box.set_visible(True)
        self.ad_pred_lbl.set_text(self.t("ad_pred", fps=f"{rec['predicted_fps']:.0f}", base=f"{rec['predicted_base_fps']:.0f}"))
        self.ad_profile_lbl.set_text(self.t("ad_profile", profile=rec["profile"]))
        notes = rec.get("notes") or []
        self.ad_notes_lbl.set_text("\n".join(f"• {n}" for n in notes))
        self.ad_notes_lbl.set_visible(bool(notes))
        for lb in (self.ad_settings_lb, self.ad_alts_lb):
            while (child := lb.get_first_child()) is not None:
                lb.remove(child)
        for alt in rec.get("alternatives", []):
            row = Adw.ActionRow(title=alt["name"], subtitle=alt.get("profile", ""))
            row.set_subtitle_lines(0)
            val = Gtk.Label(label=f"{alt['predicted_fps']:.0f} FPS")
            val.add_css_class("metric-key")
            row.add_suffix(val)
            self.ad_alts_lb.append(row)
        for s in rec.get("settings", []):
            row = Adw.ActionRow(title=f"[{s['section']}] {s['key']}", subtitle=s.get("reason", ""))
            row.set_subtitle_lines(0)
            val = Gtk.Label(label=adaptive.format_toml_value(s["value"]))
            val.add_css_class("metric-key")
            val.set_selectable(True)
            row.add_suffix(val)
            self.ad_settings_lb.append(row)

    def _ad_apply(self, *_args) -> None:
        rec = getattr(self, "hw_rec", None)
        if not rec:
            self._set_footer(self.t("ad_need_rec"), "err")
            return
        updates = {(s["section"], s["key"]): s["value"] for s in rec["settings"]}
        self._apply_preset(rec["profile"], updates)
        self._set_footer(self.t("ad_applied", name=rec["profile"]), "ok")

    def _build_adaptive_page(self) -> Gtk.Widget:
        scroll, body = self._page_shell(self.t("pg_adaptive"), self.t("pg_adaptive_s"))
        self.hw_scan = adaptive.load_scan()
        self.hw_rec = None
        self._ad_scanning = False

        lb_scan = self._section(body, self.t("ad_scan_sec"))
        scan_row = Adw.ActionRow(title=self.t("ad_scan_row"), subtitle=self.t("ad_scan_sub"))
        self.ad_scan_btn = Gtk.Button(label=self.t("ad_scan_btn"))
        self.ad_scan_btn.add_css_class("suggested-action")
        self.ad_scan_btn.set_valign(Gtk.Align.CENTER)
        self.ad_scan_btn.connect("clicked", self._ad_start_scan)
        scan_row.add_suffix(self.ad_scan_btn)
        scan_row.set_activatable_widget(self.ad_scan_btn)
        lb_scan.append(scan_row)

        self.ad_progress = Gtk.ProgressBar()
        self.ad_progress.set_pulse_step(0.08)
        self.ad_progress.set_visible(False)
        body.append(self.ad_progress)

        self.ad_status = Gtk.Label(label=self.t("ad_scan_none"), xalign=0)
        self.ad_status.add_css_class("page-sub")
        self.ad_status.set_wrap(True)
        body.append(self.ad_status)

        self.ad_warn = Gtk.Label(label=self.t("ad_game_running"), xalign=0)
        self.ad_warn.add_css_class("page-sub")
        self.ad_warn.set_wrap(True)
        self.ad_warn.set_visible(bool(find_game_pids()))
        body.append(self.ad_warn)

        lb_hw = self._section(body, self.t("ad_hw_sec"))
        self.ad_rows = {}
        for key, title in (
            ("cpu", self.t("ad_cpu")), ("gpu", self.t("ad_gpu")), ("ram", self.t("ad_ram")),
            ("disp", self.t("ad_disp")), ("os", self.t("ad_os")),
        ):
            row = Adw.ActionRow(title=title, subtitle="—")
            row.set_subtitle_lines(0)
            row.set_subtitle_selectable(True)
            lb_hw.append(row)
            self.ad_rows[key] = row

        lb_goal = self._section(body, self.t("ad_goal_sec"))
        self.ad_fps_row = Adw.SpinRow.new_with_range(15, 360, 5)
        self.ad_fps_row.set_title(self.t("ad_fps"))
        self.ad_fps_row.set_subtitle(self.t("ad_fps_sub"))
        default_fps = int(self.lcfg.get("adaptive_fps", 0) or 0)
        if default_fps <= 0:
            hz = (self.hw_scan or {}).get("display", {}).get("refresh_hz", 0) or 0
            default_fps = int(round(hz)) if hz >= 30 else 90
        self.ad_fps_row.set_value(default_fps)
        self.ad_fps_row.connect("notify::value", self._ad_on_fps_changed)
        lb_goal.append(self.ad_fps_row)

        self.ad_eff_lbl = Gtk.Label(label="", xalign=0)
        self.ad_eff_lbl.add_css_class("page-sub")
        self.ad_eff_lbl.set_wrap(True)
        body.append(self.ad_eff_lbl)

        pick_btn = Gtk.Button(label=self.t("ad_pick_btn"))
        pick_btn.add_css_class("suggested-action")
        pick_btn.set_halign(Gtk.Align.START)
        pick_btn.connect("clicked", self._ad_recommend)
        body.append(pick_btn)

        self.ad_rec_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.ad_rec_box.set_visible(False)
        rec_lbl = Gtk.Label(label=self.t("ad_pick_sec").upper(), xalign=0)
        rec_lbl.add_css_class("section-label")
        self.ad_rec_box.append(rec_lbl)
        self.ad_pred_lbl = Gtk.Label(label="", xalign=0)
        self.ad_pred_lbl.add_css_class("metric-val")
        self.ad_rec_box.append(self.ad_pred_lbl)
        self.ad_profile_lbl = Gtk.Label(label="", xalign=0)
        self.ad_profile_lbl.add_css_class("page-sub")
        self.ad_profile_lbl.set_wrap(True)
        self.ad_rec_box.append(self.ad_profile_lbl)
        self.ad_notes_lbl = Gtk.Label(label="", xalign=0)
        self.ad_notes_lbl.add_css_class("page-sub")
        self.ad_notes_lbl.set_wrap(True)
        self.ad_rec_box.append(self.ad_notes_lbl)

        alts_lbl = Gtk.Label(label=self.t("ad_alts").upper(), xalign=0)
        alts_lbl.add_css_class("section-label")
        self.ad_rec_box.append(alts_lbl)
        self.ad_alts_lb = Gtk.ListBox()
        self.ad_alts_lb.set_selection_mode(Gtk.SelectionMode.NONE)
        self.ad_alts_lb.add_css_class("boxed-list")
        self.ad_rec_box.append(self.ad_alts_lb)

        set_lbl = Gtk.Label(label=self.t("ad_settings").upper(), xalign=0)
        set_lbl.add_css_class("section-label")
        self.ad_rec_box.append(set_lbl)
        self.ad_settings_lb = Gtk.ListBox()
        self.ad_settings_lb.set_selection_mode(Gtk.SelectionMode.NONE)
        self.ad_settings_lb.add_css_class("boxed-list")
        self.ad_rec_box.append(self.ad_settings_lb)

        apply_btn = Gtk.Button(label=self.t("ad_apply_btn"))
        apply_btn.add_css_class("suggested-action")
        apply_btn.set_halign(Gtk.Align.START)
        apply_btn.connect("clicked", self._ad_apply)
        self.ad_rec_box.append(apply_btn)
        body.append(self.ad_rec_box)

        self._ad_refresh_hw()
        self._ad_set_status()
        self._ad_update_goal_label()
        return scroll

    def _build_tuning_page(self) -> Gtk.Widget:
        scroll, body = self._page_shell(self.t("pg_tune"), self.t("pg_tune_s"))
        lb_cpu = self._section(body, "CPU")
        self._add_combo(
            lb_cpu, "Thread affinity", "split separates sim & render across CCX",
            "title", "affinity", [("Split (CCX)", "split"), ("Auto", "auto"), ("Off", "off")], "split",
        )
        self._add_combo(
            lb_cpu, "Recording threads", "6 optimal (6c/12t)",
            "experiments", "recording_threads", [("4", 4), ("5", 5), ("6", 6), ("8", 8)], 6,
        )
        self._add_switch(lb_cpu, "Async compute", "recording_async_compute", "experiments", "recording_async_compute", True)

        lb_mem = self._section(body, "MEMORY & STABILITY")
        self._add_switch(
            lb_mem, "GPU-Timed pacing (fsr_paced)", "Prevents Mesa 26.3 anti_lag deadlock with FSR FG",
            "display", "fsr_paced", True,
        )
        self._add_switch(lb_mem, "Fast shaders", "fast_shaders", "display", "fast_shaders", True)
        self._add_combo(
            lb_mem, "RAM keep_free", "RAM reserved from pager",
            "run", "keep_free",
            [("1024M", "1024M"), ("1280M", "1280M"), ("1536M", "1536M"), ("2048M", "2048M")], "1536M",
        )
        self._add_combo(
            lb_mem, "Shader cache limit", "shader_cache",
            "run", "shader_cache", [("4G", "4G"), ("6G", "6G"), ("8G", "8G")], "6G",
        )
        return scroll

    def _build_display_page(self) -> Gtk.Widget:
        scroll, body = self._page_shell(self.t("pg_disp"), self.t("pg_disp_s"))
        lb = self._section(body, "OUTPUT")
        self._add_switch(lb, "Fullscreen", "fullscreen", "display", "fullscreen", True)
        self._add_switch(lb, "VSync", "vsync", "display", "vsync", False)
        self._add_switch(lb, "MangoHud", "hud", "display", "hud", True)
        self._add_combo(
            lb, "Skip Bink", "skip_bink",
            "title", "skip_bink", [("Intro", "intro"), ("All", "all"), ("Off", "off")], "intro",
        )

        lb_log = self._section(body, self.t("log_mode"))
        log_modes = [
            (self.t("log_mode_off"), "off"),
            (self.t("log_mode_normal"), "normal"),
            (self.t("log_mode_ultra"), "ultra"),
        ]
        log_row = Adw.ComboRow(
            title=self.t("log_mode"),
            subtitle=self.t("log_mode_hint"),
            model=Gtk.StringList.new([l for l, _ in log_modes]),
        )
        cur_log = self.lcfg.get("log_mode", "normal")
        log_row.set_selected(next((i for i, (_, v) in enumerate(log_modes) if v == cur_log), 1))

        def on_log_mode(r, _):
            if self._loading:
                return
            sel = r.get_selected()
            if 0 <= sel < len(log_modes):
                self.lcfg["log_mode"] = log_modes[sel][1]
                save_launcher_cfg(self.lcfg)
                self._set_footer(self.t("saved"), "ok")

        log_row.connect("notify::selected", on_log_mode)
        lb_log.append(log_row)
        log_hint = Gtk.Label(label=self.t("log_mode_hint"), xalign=0)
        log_hint.add_css_class("page-sub")
        log_hint.set_wrap(True)
        body.append(log_hint)

        lb_l = self._section(body, "LANGUAGE")
        langs = [
            ("Русский (RU)", "ru"),
            ("English (EN)", "en"),
            ("中文 (ZH)", "zh"),
            ("Español (ES)", "es"),
            ("Deutsch (DE)", "de"),
            ("Português (PT)", "pt"),
        ]
        lrow = Adw.ComboRow(
            title=self.t("lang_label"),
            subtitle=self.t("lang_sub"),
            model=Gtk.StringList.new([l[0] for l in langs]),
        )
        lrow.set_selected(next((i for i, (_, c) in enumerate(langs) if c == self.lang), 0))
        lrow.connect("notify::selected", lambda r, _: self._switch_lang(langs[r.get_selected()][1]) if not self._loading else None)
        lb_l.append(lrow)
        return scroll


    def _mark_key_text(self) -> str:
        raw = self._cfg_get("input", "mark_key", "off")
        return str(raw) if raw else "off"

    def _build_controls_page(self) -> Gtk.Widget:
        scroll, body = self._page_shell(self.t("pg_controls"), self.t("pg_controls_s"))

        lb_hud = self._section(body, self.t("controls_hud"))
        hud_hint = Gtk.Label(label=self.t("controls_hud_hint"), xalign=0)
        hud_hint.add_css_class("page-sub")
        hud_hint.set_wrap(True)
        body.append(hud_hint)

        mark_row = Adw.ActionRow(title=self.t("controls_mark"), subtitle=self.t("controls_mark_sub"))
        self.btn_mark = Gtk.Button(label=self._mark_key_text())
        self.btn_mark.add_css_class("quiet-btn")
        self.btn_mark.set_valign(Gtk.Align.CENTER)
        self.btn_mark.connect("clicked", lambda *_: self._capture_mark_key())
        mark_row.add_suffix(self.btn_mark)
        lb_hud.append(mark_row)

        lb_binds = self._section(body, self.t("controls_binds"))
        binds_hint = Gtk.Label(label=self.t("controls_binds_hint"), xalign=0)
        binds_hint.add_css_class("page-sub")
        binds_hint.set_wrap(True)
        body.append(binds_hint)

        self.binds_list = Gtk.ListBox()
        self.binds_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.binds_list.add_css_class("boxed-list")
        self.binds_scroll = Gtk.ScrolledWindow()
        self.binds_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.binds_scroll.set_min_content_height(320)
        self.binds_scroll.set_child(self.binds_list)
        body.append(self.binds_scroll)

        reset_btn = Gtk.Button(label=self.t("controls_reset"))
        reset_btn.add_css_class("quiet-btn")
        reset_btn.set_halign(Gtk.Align.START)
        reset_btn.connect("clicked", lambda *_: self._reset_binds())
        body.append(reset_btn)

        self._reload_binds()
        return scroll

    def _reload_binds(self) -> None:
        text, _origin = binds_text_from_config(self.cfg)
        self._binds_lines = text.splitlines(keepends=True)
        self._binds_rows = parse_bind_rows(self._binds_lines)

        def sort_key(row: dict) -> tuple[int, object]:
            action = row["action"]
            if action in COMMON_ACTIONS:
                return (0, COMMON_ACTIONS.index(action))
            if action.startswith("0x"):
                return (4, action)
            if action.startswith("PAD_"):
                return (3, action)
            return (1 if row["single"] else 2, action)

        self._binds_rows.sort(key=sort_key)
        while True:
            child = self.binds_list.get_first_child()
            if child is None:
                break
            self.binds_list.remove(child)
        for row in self._binds_rows:
            ar = Adw.ActionRow(title=readable_action(row["action"]), subtitle=row["key"] + row.get("suffix", ""))
            btn = Gtk.Button(label=self.t("controls_edit"))
            btn.add_css_class("quiet-btn")
            btn.set_valign(Gtk.Align.CENTER)
            btn.connect("clicked", lambda *_, r=row: self._capture_bind(r))
            ar.add_suffix(btn)
            self.binds_list.append(ar)

    def _capture_key(self, title: str, subtitle: str, on_key) -> None:
        win = Gtk.Window(title=title)
        win.set_transient_for(self)
        win.set_modal(True)
        win.set_default_size(380, 140)
        win.set_resizable(False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_start(20)
        box.set_margin_end(20)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        lbl = Gtk.Label(label=title)
        lbl.add_css_class("page-title")
        lbl.set_focusable(True)
        sub = Gtk.Label(label=subtitle)
        sub.add_css_class("page-sub")
        sub.set_wrap(True)
        box.append(lbl)
        box.append(sub)
        win.set_child(box)
        controller = Gtk.EventControllerKey()
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def on_pressed(_controller, keyval, _keycode, state):
            name, ctrl, shift, alt = key_name_from_event(keyval, state)
            if name == "Esc":
                win.close()
                return True
            if name in ("Backspace", "Delete"):
                on_key(None, ctrl, shift, alt)
                win.close()
                return True
            if name is not None:
                on_key(name, ctrl, shift, alt)
                win.close()
            return True

        controller.connect("key-pressed", on_pressed)
        win.add_controller(controller)
        win.present()
        lbl.grab_focus()

    def _capture_bind(self, row: dict) -> None:
        def on_key(name, ctrl, shift, alt) -> None:
            if name is None:
                default_text, _ = binds_text_from_config({})
                default_rows = parse_bind_rows(default_text.splitlines(keepends=True))
                default = next((r for r in default_rows if r["action"] == row["action"]), None)
                if default is None:
                    return
                new_key = default["key"]
            else:
                if name == "F3" or (name == "F10" and ctrl and shift):
                    self._set_footer(self.t("controls_reserved", key=name), "err")
                    return
                new_key = name
            self._apply_bind(row, new_key)

        self._capture_key(self.t("controls_capture"), self.t("controls_capture_sub"), on_key)

    def _apply_bind(self, row: dict, new_key: str) -> None:
        rows = self._binds_rows
        old_key = row["key"]
        if not row["single"]:
            taken = next((r for r in rows if r is not row and r["single"] and r["key"].lower() == new_key.lower()), None)
            if taken is not None:
                self._set_footer(self.t("controls_taken", key=new_key, action=readable_action(taken["action"])), "err")
                return
        set_row_key(self._binds_lines, row, new_key)
        if row["single"]:
            for other in rows:
                if other is not row and other["key"].lower() == new_key.lower():
                    set_row_key(self._binds_lines, other, old_key)
        text = "".join(self._binds_lines)
        try:
            CUSTOM_BINDS_PATH.parent.mkdir(parents=True, exist_ok=True)
            CUSTOM_BINDS_PATH.write_text(text, encoding="utf-8")
        except OSError as e:
            self._set_footer(f"Error: {e}", "err")
            return
        self._save({("input", "key_binds"): str(CUSTOM_BINDS_PATH)}, self.t("controls_saved"))
        self._reload_binds()

    def _capture_mark_key(self) -> None:
        def on_key(name, ctrl, shift, alt) -> None:
            if name is None:
                combo = "off"
            else:
                if name == "F3" or (name == "F10" and ctrl and shift):
                    self._set_footer(self.t("controls_reserved", key=name), "err")
                    return
                allowed = (
                    (len(name) == 1 and name.isalnum())
                    or name in ("Insert", "Home", "End", "PageUp", "PageDown")
                    or (name.startswith("F") and name[1:].isdigit() and 1 <= int(name[1:]) <= 12)
                )
                if not allowed:
                    return
                combo = ("Ctrl+" if ctrl else "") + ("Shift+" if shift else "") + ("Alt+" if alt else "") + name
            self._save({("input", "mark_key"): combo}, self.t("saved"))
            self.btn_mark.set_label(combo)

        self._capture_key(self.t("controls_capture"), self.t("controls_capture_sub"), on_key)

    def _reset_binds(self) -> None:
        self._save({("input", "key_binds"): "built-in", ("input", "mark_key"): "off"}, self.t("controls_reset_done"))
        self.btn_mark.set_label("off")
        self._reload_binds()

    def _build_monitor_page(self) -> Gtk.Widget:
        scroll, body = self._page_shell(self.t("pg_mon"), self.t("pg_mon_s"))

        grid = Gtk.Grid(column_spacing=10, row_spacing=10)
        grid.set_column_homogeneous(True)
        c1, self.m_vram = self._metric_card("GPU VRAM")
        c2, self.m_gpu = self._metric_card("GPU / PPT / MHz")
        c3, self.m_temp = self._metric_card("GPU / CPU °C")
        c4, self.m_ram = self._metric_card("RAM")
        grid.attach(c1, 0, 0, 1, 1)
        grid.attach(c2, 1, 0, 1, 1)
        grid.attach(c3, 0, 1, 1, 1)
        grid.attach(c4, 1, 1, 1, 1)
        body.append(grid)

        lb_fork = self._section(body, self.t("fork_and_run"))
        self.row_bin = Adw.ActionRow(title=self.t("bin_label"), subtitle=str(BIN_PATH))
        self.lbl_bin_sz = Gtk.Label(label="—")
        self.lbl_bin_sz.add_css_class("metric-key")
        self.row_bin.add_suffix(self.lbl_bin_sz)
        lb_fork.append(self.row_bin)

        self.row_work = Adw.ActionRow(title=self.t("frame_label"), subtitle="—")
        lb_fork.append(self.row_work)
        self.row_pager = Adw.ActionRow(title=self.t("pager_label"), subtitle="—")
        lb_fork.append(self.row_pager)

        self.row_cache = Adw.ActionRow(title=self.t("cache_label"), subtitle=str(CACHE_DIR))
        self.lbl_cache_sz = Gtk.Label(label="—")
        self.lbl_cache_sz.add_css_class("metric-key")
        self.row_cache.add_suffix(self.lbl_cache_sz)
        lb_fork.append(self.row_cache)

        lbl_act = Gtk.Label(label=self.t("folders_actions"), xalign=0)
        lbl_act.add_css_class("section-label")
        body.append(lbl_act)

        acts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for label, target in [(self.t("logs"), LOGS_DIR), (self.t("config"), CONFIG_PATH), (self.t("saves"), SAVES_DIR)]:
            b = Gtk.Button(label=label)
            b.add_css_class("quiet-btn")
            b.connect("clicked", lambda *_, p=target: open_path(p))
            acts.append(b)
        b_clear = Gtk.Button(label=self.t("clear_cache"))
        b_clear.add_css_class("quiet-btn")
        b_clear.connect("clicked", self._confirm_clear_cache)
        acts.append(b_clear)

        b_stock = Gtk.Button(label=self.t("open_stock_gui"))
        b_stock.add_css_class("quiet-btn")
        b_stock.connect("clicked", self._launch_stock_gui)
        acts.append(b_stock)
        body.append(acts)
        return scroll

    def _launch_stock_gui(self, *_args) -> None:
        if BIN_PATH.exists():
            subprocess.Popen(
                [str(BIN_PATH), "gui", "--config", str(CONFIG_PATH)],
                cwd=str(FORK_ROOT),
                start_new_session=True,
            )

    def _build_updates_page(self) -> Gtk.Widget:
        scroll, body = self._page_shell(self.t("pg_upd"), self.t("pg_upd_s"))

        lb_cfg = self._section(body, "SOURCE")
        providers = [("GitLab", "gitlab"), ("Codeberg", "codeberg"), ("Radicle", "radicle"), ("GitHub", "github"), ("JSON URL", "manifest")]
        prov_row = Adw.ComboRow(title="Provider", model=Gtk.StringList.new([p[0] for p in providers]))
        cur_p = self.upd_cfg.get("provider", "gitlab")
        prov_row.set_selected(next((i for i, (_, v) in enumerate(providers) if v == cur_p), 0))
        self._upd_prov = (prov_row, providers)
        lb_cfg.append(prov_row)

        self.ent_launcher_repo = Adw.EntryRow(title="Launcher repo URL")
        self.ent_launcher_repo.set_text(str(self.upd_cfg.get("launcher_repo", "")))
        lb_cfg.append(self.ent_launcher_repo)

        self.ent_fork_repo = Adw.EntryRow(title="Fork git URL")
        self.ent_fork_repo.set_text(str(self.upd_cfg.get("fork_repo", "")))
        lb_cfg.append(self.ent_fork_repo)

        self.ent_manifest = Adw.EntryRow(title="JSON manifest URL (optional)")
        self.ent_manifest.set_text(str(self.upd_cfg.get("manifest_url", "")))
        lb_cfg.append(self.ent_manifest)

        self.ent_branch = Adw.EntryRow(title="Branch")
        self.ent_branch.set_text(str(self.upd_cfg.get("branch", "main")))
        lb_cfg.append(self.ent_branch)

        self.sw_auto_upd = Adw.SwitchRow(title="Auto-check on launch", subtitle="~/.config/pengvin-4650g/updater.json")
        self.sw_auto_upd.set_active(bool(self.upd_cfg.get("auto_check", False)))
        lb_cfg.append(self.sw_auto_upd)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_save = Gtk.Button(label=self.t("upd_save"))
        b_save.add_css_class("quiet-btn")
        b_save.connect("clicked", self._save_updater_settings)
        b_check = Gtk.Button(label=self.t("upd_check"))
        b_check.add_css_class("quiet-btn")
        b_check.connect("clicked", lambda *_: self._run_check_updates())
        b_upd_fork = Gtk.Button(label=self.t("upd_fork"))
        b_upd_fork.add_css_class("quiet-btn")
        b_upd_fork.connect("clicked", lambda *_: self._run_update_fork())
        b_install = Gtk.Button(label="Install / Build Port")
        b_install.add_css_class("quiet-btn")
        b_install.connect("clicked", lambda *_: self._run_install_port())
        b_find = Gtk.Button(label="Find Game Files")
        b_find.add_css_class("quiet-btn")
        b_find.connect("clicked", lambda *_: self._run_find_game())
        btns.append(b_save)
        btns.append(b_check)
        btns.append(b_upd_fork)
        btns.append(b_install)
        btns.append(b_find)
        body.append(btns)

        lbl_out = Gtk.Label(label=self.t("upd_status"), xalign=0)
        lbl_out.add_css_class("section-label")
        body.append(lbl_out)

        self.upd_log = Gtk.Label(
            label=f"Launcher: v{updater.LAUNCHER_VERSION}\nFork HEAD: {updater.local_fork_commit()}",
            xalign=0,
        )
        self.upd_log.set_wrap(True)
        self.upd_log.set_selectable(True)
        self.upd_log.add_css_class("log-box")
        body.append(self.upd_log)
        return scroll

    def _collect_updater_cfg(self) -> dict:
        row, provs = self._upd_prov
        sel = row.get_selected()
        prov = provs[sel][1] if 0 <= sel < len(provs) else "gitlab"
        return {
            "provider": prov,
            "launcher_repo": self.ent_launcher_repo.get_text().strip(),
            "fork_repo": self.ent_fork_repo.get_text().strip(),
            "manifest_url": self.ent_manifest.get_text().strip(),
            "branch": self.ent_branch.get_text().strip() or "main",
            "auto_check": bool(self.sw_auto_upd.get_active()),
        }

    def _save_updater_settings(self, *_args) -> None:
        self.upd_cfg = self._collect_updater_cfg()
        try:
            updater.save_updater_config(self.upd_cfg)
            self._set_footer(self.t("saved"), "ok")
        except Exception as e:
            self._set_footer(f"Error: {e}", "err")

    def _run_check_updates(self) -> None:
        cfg = self._collect_updater_cfg() if hasattr(self, "ent_branch") else self.upd_cfg
        self.upd_log.set_text(self.t("upd_checking"))

        def worker():
            res = updater.check_updates(cfg)
            GLib.idle_add(lambda: self.upd_log.set_text(res.summary) or False)

        threading.Thread(target=worker, daemon=True).start()

    def _run_update_fork(self) -> None:
        cfg = self._collect_updater_cfg()
        updater.save_updater_config(cfg)
        self.upd_log.set_text(self.t("upd_updating"))

        def worker():
            ok, msg = updater.update_fork_git(cfg)
            GLib.idle_add(lambda: self.upd_log.set_text(msg) or self._set_footer(self.t("saved") if ok else "Error", "ok" if ok else "err") or False)

        threading.Thread(target=worker, daemon=True).start()

    def _run_install_port(self) -> None:
        cfg = self._collect_updater_cfg()
        updater.save_updater_config(cfg)
        self.upd_log.set_text("Cloning/updating port fork and building v4-unstable (this may take several minutes)...")

        def worker():
            ok, msg = updater.install_or_update_port(cfg)
            GLib.idle_add(lambda: self.upd_log.set_text(msg) or self._set_footer("Port ready" if ok else "Build error", "ok" if ok else "err") or False)

        threading.Thread(target=worker, daemon=True).start()

    def _run_find_game(self) -> None:
        self.upd_log.set_text("Scanning local disks for game_scarlett_master.exe / shaders.rpf...")

        def worker():
            found = updater.find_game_dir()
            if found:
                self.lcfg["game_dir"] = str(found)
                save_launcher_cfg(self.lcfg)
                msg = f"Found game directory: {found}"
                ok = True
            else:
                msg = "Game files not found under ~/Games, ~, /mnt, /media, or /run/media. Set GAME_DIR env var."
                ok = False
            GLib.idle_add(lambda: self.upd_log.set_text(msg) or self._set_footer(msg if ok else "Game files not found", "ok" if ok else "err") or False)

        threading.Thread(target=worker, daemon=True).start()

    def _cfg_get(self, sec: str, key: str, default):
        return self.cfg.get(sec, {}).get(key, default)

    def _save(self, updates: dict[tuple[str, str], object], note: str | None = None) -> None:
        if self._loading:
            return
        try:
            update_toml_keys(CONFIG_PATH, updates)
            for (sec, key), val in updates.items():
                self.cfg.setdefault(sec, {})[key] = val
            self._set_footer(note or self.t("saved"), "ok")
        except Exception as e:
            self._set_footer(f"Error: {e}", "err")

    def _set_footer(self, text: str, kind: str = "") -> None:
        self.footer_lbl.set_text(text)
        for c in ("ok", "err"):
            self.footer_lbl.remove_css_class(c)
        if kind:
            self.footer_lbl.add_css_class(kind)

    def _section(self, parent: Gtk.Box, title: str) -> Gtk.ListBox:
        lbl = Gtk.Label(label=title.upper(), xalign=0)
        lbl.add_css_class("section-label")
        parent.append(lbl)
        lb = Gtk.ListBox()
        lb.set_selection_mode(Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        parent.append(lb)
        return lb

    def _add_switch(
        self, lb: Gtk.ListBox, title: str, subtitle: str, sec: str, key: str, default: bool
    ) -> Adw.SwitchRow:
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        row.set_active(bool(self._cfg_get(sec, key, default)))
        row.connect("notify::active", lambda r, _: self._save({(sec, key): bool(r.get_active())}))
        lb.append(row)
        self._widgets[(sec, key)] = row
        return row

    def _add_combo(
        self, lb: Gtk.ListBox, title: str, subtitle: str, sec: str, key: str,
        options: list[tuple[str, object]], default,
    ) -> Adw.ComboRow:
        row = Adw.ComboRow(title=title, subtitle=subtitle, model=Gtk.StringList.new([l for l, _ in options]))
        cur = self._cfg_get(sec, key, default)
        row.set_selected(next((i for i, (_, v) in enumerate(options) if v == cur), 0))

        def on_sel(r, _):
            sel = r.get_selected()
            if 0 <= sel < len(options):
                self._save({(sec, key): options[sel][1]})

        row.connect("notify::selected", on_sel)
        lb.append(row)
        self._widgets[(sec, key)] = (row, options)
        return row

    def _metric_card(self, key: str) -> tuple[Gtk.Box, Gtk.Label]:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("card-box")
        card.set_hexpand(True)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        inner.set_margin_start(14)
        inner.set_margin_end(14)
        inner.set_margin_top(12)
        inner.set_margin_bottom(12)
        k = Gtk.Label(label=key, xalign=0)
        k.add_css_class("metric-key")
        v = Gtk.Label(label="—", xalign=0)
        v.add_css_class("metric-val")
        inner.append(k)
        inner.append(v)
        card.append(inner)
        return card, v

    def _confirm_clear_cache(self, _btn) -> None:
        if find_game_pids():
            self._set_footer("Close game before clearing cache", "err")
            return
        dlg = Adw.AlertDialog(
            heading=self.t("clear_cache"),
            body=str(CACHE_DIR),
        )
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("clear", self.t("clear_cache"))
        dlg.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.connect("response", self._on_clear_response)
        dlg.present(self)

    def _on_clear_response(self, _dlg, resp: str) -> None:
        if resp != "clear":
            return
        try:
            if CACHE_DIR.exists():
                shutil.rmtree(CACHE_DIR)
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            self._set_footer("OK", "ok")
            self.lbl_cache_sz.set_text(dir_size_str(CACHE_DIR))
        except Exception as e:
            self._set_footer(f"Error: {e}", "err")

    def _select_version(self, vid: str) -> None:
        self.lcfg["version"] = vid
        save_launcher_cfg(self.lcfg)
        for k, b in getattr(self, "_ver_btns", {}).items():
            if k == vid:
                b.add_css_class("active")
            else:
                b.remove_css_class("active")
        self._set_footer(f"Active build: {vid}", "ok")

    def on_play_clicked(self, _btn) -> None:
        pids = find_game_pids()
        if pids:
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
            GLib.timeout_add(800, lambda: self._refresh_stats() and False)
            return
        cur_ver = self.lcfg.get("version", "v4-unstable")
        chosen = next((p for vid, _, p in BUILD_VERSIONS if vid == cur_ver), V3_BIN)
        if not chosen.exists():
            self._set_footer("Port binary missing. Open Updates -> Install / Build Port.", "err")
            return
        ensure_pc_base_config()
        if cur_ver == "v4-unstable" and PLAY_V4_SCRIPT.exists():
            script = PLAY_V4_SCRIPT
        else:
            script = PLAY_VERSION_SCRIPT if PLAY_VERSION_SCRIPT.exists() else PLAY_SCRIPT
        env = os.environ.copy()
        if not env.get("GAME_DIR"):
            saved_dir = str(self.lcfg.get("game_dir") or "").strip()
            if saved_dir and Path(saved_dir).is_dir():
                env["GAME_DIR"] = saved_dir
            else:
                found_dir = updater.find_game_dir()
                if found_dir:
                    self.lcfg["game_dir"] = str(found_dir)
                    save_launcher_cfg(self.lcfg)
                    env["GAME_DIR"] = str(found_dir)
        log_mode = self.lcfg.get("log_mode", "normal")
        env["REDTUX_LOG_MODE"] = log_mode
        if log_mode == "off":
            env["RUST_LOG"] = "error"
        try:
            cmd = [str(script), str(chosen)] if script == PLAY_VERSION_SCRIPT else [str(script)]
            subprocess.Popen(
                cmd,
                cwd=str(FORK_ROOT),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._set_footer(f"Launched {cur_ver}", "ok")
            GLib.timeout_add(700, lambda: self._refresh_stats() and False)
        except Exception as e:
            self._set_footer(f"Error: {e}", "err")

    def _refresh_stats(self) -> bool:
        pids = find_game_pids()
        if pids:
            self.status_chip.set_text(self.t("running", pid=pids[0]))
            self.status_chip.add_css_class("running")
            self.sb_status.set_text(f"PID {pids[0]}")
            self.sb_status.add_css_class("running")
            self.btn_play.set_label(self.t("stop"))
        else:
            self.status_chip.set_text(self.t("ready"))
            self.status_chip.remove_css_class("running")
            self.sb_status.set_text(self.t("ready"))
            self.sb_status.remove_css_class("running")
            self.btn_play.set_label(self.t("play"))

        gpu = read_gpu_stats()
        cpu = read_cpu_and_ram()
        self.h_vram.set_text(f"{gpu.get('vram_pct', '—')} · {gpu.get('vram', '—').split('/')[0].strip()}")
        self.h_gpu.set_text(f"{gpu.get('busy', '—')} · {gpu.get('power', '—')}")
        self.h_temp.set_text(f"{gpu.get('gpu_temp', '—')} / {cpu.get('cpu_temp', '—')}")
        self.h_ram.set_text(cpu.get("ram", "—").split("/")[0].strip())

        self.m_vram.set_text(f"{gpu.get('vram', '—')} ({gpu.get('vram_pct', '—')})")
        self.m_gpu.set_text(f"{gpu.get('busy', '—')} · {gpu.get('power', '—')} · {gpu.get('sclk', '—')}")
        self.m_temp.set_text(f"{gpu.get('gpu_temp', '—')} / {cpu.get('cpu_temp', '—')}")
        self.m_ram.set_text(cpu.get("ram", "—"))
        self.footer_hw.set_text(
            f"VRAM {gpu.get('vram_pct', '—')} · {gpu.get('power', '—')} · CPU {cpu.get('cpu_temp', '—')}"
        )

        if BIN_PATH.exists():
            self.lbl_bin_sz.set_text(f"{BIN_PATH.stat().st_size / (1024**2):.0f} MiB")
        else:
            self.lbl_bin_sz.set_text("—")

        lm = read_last_log_metrics()
        gear = f" · gear: {lm['gear']}" if "gear" in lm else ""
        nd = self.t("no_data")
        self.row_work.set_subtitle(f"{lm.get('gpu_work', nd)}{gear}")
        self.row_pager.set_subtitle(lm.get("vram", nd))
        self.home_run_box.set_subtitle(f"{lm.get('gpu_work', nd)}{gear}   |   {lm.get('vram', '')}")

        if self._cur_page == "monitor":
            self.lbl_cache_sz.set_text(dir_size_str(CACHE_DIR))
        if self._cur_page == "adaptive" and hasattr(self, "ad_warn"):
            self.ad_warn.set_visible(bool(pids))
        return True


class RedTuxSlopApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id="local.redtuxslop.launcher")
        self.connect("activate", self.on_activate)

    def on_activate(self, _app) -> None:
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        LauncherWindow(self).present()


def main() -> int:
    return RedTuxSlopApp().run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
