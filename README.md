# Red Tux Slop Launcher

Companion GTK4/libadwaita launcher, hardware recommender, live tuner, and auto-updater for the **Red Tux Slop** PengVIn fork ([grechka731/red-tux-slop-port](https://github.com/grechka731/red-tux-slop-port), GPL-3.0, Linux AMD RADV).

- **Kind:** Companion launcher for [red-tux-slop-port](https://github.com/grechka731/red-tux-slop-port)
- **Port fork (source code):** [grechka731/red-tux-slop-port](https://github.com/grechka731/red-tux-slop-port) (GPL-3.0, derived from PengVIn `rad:z2K8fticzSEZb5PF9YDFk2GHY3V3b` at `b894edd6`)
- **Platform:** Linux (x86_64), AMD GPU (RADV, tested on RDNA 2)
- **Game files / binaries / keys / downloads:** None included. The launcher clones and builds our port fork from source and scans local disks for your own game files (`game_scarlett_master.exe` or `shaders.rpf`).
- **License:** MIT (launcher scripts); port fork is GPL-3.0
- **Status of benchmarks:** Self-reported measurements from local CSV telemetry logs

---

## English

### Contents
- `launcher.py`: GTK4/libadwaita UI, `config.toml` editor, mod/save tools, one-click port install/build and game-file discovery.
- `adaptive.py`: hardware scanner (CPU, GPU, RAM, display, PCIe) and graphics recommender using a GPU/CPU bottleneck model calibrated from real gameplay logs.
- `updater.py`: clones/updates [grechka731/red-tux-slop-port](https://github.com/grechka731/red-tux-slop-port), compiles `v4-unstable` with `cargo build --release`, updates `launcher.py`, and finds local game files (`find-game`). Does not touch saves or `config.toml`.
- `dynamic_tuner.py`: optional live tuner (monitors CSV telemetry, sysfs VRAM and temperature, switches safe live keys via `pengvin console set`, restores baseline on exit).
- `play-v4.sh`: launch wrapper for `v4-unstable` (auto-resolves `GAME_DIR`, keeps `config.toml` values without overriding `recording_threads`).
- `assets/`: launcher background and icons (no game screenshots).

### Requirements
- Linux with GTK4, libadwaita, PyGObject (`gi`), PyCairo, Python 3.11+
- To build the port fork: Rust (`rustup`), C compiler, `glslang`, AMD GPU (RADV)
- Optional: `gamemode`, `mangohud`, `vulkan-tools` (`vulkaninfo`), `xrandr`

### Quick Start
```bash
git clone https://github.com/grechka731/red-tux-slop.git
cd red-tux-slop
python3 updater.py install   # clones & builds grechka731/red-tux-slop-port
python3 updater.py find-game # checks ~/Games, ~, /mnt, /media, /run/media
./launcher.py
```

Direct `adaptive.py` CLI:
```bash
python3 adaptive.py scan
python3 adaptive.py recommend --fps 60
python3 adaptive.py apply --fps 60
```

### Automatic PC Defaults
On startup and before every launch, `launcher.py` and `adaptive.py` enforce:
- `graphics.damage_models_enabled = true`
- `input.keyboard_mouse = true`, `input.keyboard_to_title = false`, `input.phone_walk = true`, `input.mouse_capture = false`
- `input.adaptive_triggers = false`, `input.trigger_strength = 0.0`
- `input.rumble_strength = 0.0`, `input.steam_haptics = false`, `input.haptics_strength = 0.0`
- `input.light_bar_brightness = 0.0`, `input.background_gamepad = false`
- `audio.controller_speaker = false`

In-game language, metric units (km/h, Celsius), subtitles, and targeting mode live inside the game's `SettingsProfileSettings` (`ASAV`) save file, not in `config.toml`.

### Auto-Updater
Open the **Updates** tab in `launcher.py` or edit `~/.config/pengvin-4650g/updater.json`:
```json
{
  "provider": "github",
  "launcher_repo": "https://github.com/grechka731/red-tux-slop.git",
  "fork_repo": "https://github.com/grechka731/red-tux-slop-port.git",
  "manifest_url": "",
  "branch": "main",
  "auto_check": true
}
```

### Reference Hardware Benchmarks (Self-Reported)
- CPU: AMD Ryzen 5 PRO 4650G (6C/12T, Zen 2, 2x4 MiB L3)
- GPU: AMD Radeon RX 6600 (8 GB VRAM, RDNA 2, ReBAR ON, PCIe 3.0 x8)
- RAM: 32 GB DDR4
- Output: 1920x1080, `HDMI-A-1` (60 Hz)
- Settings: `preset = "series_s"`, `upscaler = "fsr4"`, `upscaler_quality = "performance"` (`960x528`), `fsr4_model = "lite"`, `frame_generation = "fsr"` (`2x`), `ray_traced_lighting = true`

| Log | Samples (s) | Base FPS p10 / p50 / p90 | FG FPS p50 / p90 / max | Est. input lag (p50) | GPU power (p50) | VRAM (p50 / max) |
|---|---:|---:|---:|---:|---:|---:|
| `20261226-121733-13165` (`fast_shaders=true`, `half`) | 1659 | 25.0 / 32.0 / 42.0 | 63.8 / 83.8 / 111.7 | 86.6 ms | 70 W | 7367 / 7808 MiB |
| `20261226-175443-75864` (`quarter`) | 223 | 26.0 / 32.9 / 39.9 | 64.9 / 76.9 / 87.7 | 84.3 ms | 70 W | 7245 / 7346 MiB |
| `20261226-231251-124815` (`quarter`, `v4-unstable`) | 39 | 26.0 / 36.9 / 43.0 | 72.7 / 83.9 / 89.9 | 76.0 ms | 73 W | 7369 / 7476 MiB |

Caveats:
- CPU-bound on Ryzen 5 PRO 4650G (RX 6600 draws ~70 W median).
- 8 GB VRAM stays in `Tight` pressure with RT lighting enabled (7.2-7.8 GiB used even at `quarter` textures).
- FG `2x` adds latency (~76-87 ms at `frame_latency = 2`, ~55-68 ms estimated at `frame_latency = 1` with `anti_lag`).

Recommended locked 60 FPS config (`30 base x 2 FG`):
- `frame_interval = 33.33`, `frame_latency = 1`, `frame_start = "anti_lag"`, `vsync = false`, `upscaler_quality = "balanced"` (or `"performance"` for fewer dips), `texture_detail = "quarter"`, `small_objects = "fewest"`, `recording_threads = 6`, `recording_async_compute = false`, `RADV_PERFTEST = "sam"`, `dev.console_socket = false`.
- Keep `ray_traced_lighting = true` and `ambient_lighting_quality`, `global_illumination_quality`, `lighting_quality`, `reflection_quality` at `medium` or higher to avoid interior sky-light leaks and overexposure.

### Paths
Scripts resolve paths relative to the repo directory and `$HOME` (`XDG_CONFIG_HOME`, `XDG_CACHE_HOME`). Set `PENGVIN_BIN`, `GAME_DIR`, `UNSTABLE_DEPS`, and `UNSTABLE_CACHE` when calling `play-v4.sh` if your binary or game files live elsewhere.

### Security / Transparency
- No compiled executables, no DLLs, no shaders, no game assets, no telemetry upload, no credential storage.
- `updater.py` only runs git/HTTP checks against URLs configured by the user.

---

## Русский

### Описание
Лаунчер GTK4/libadwaita, подбор настроек по железу, живой тюнер и автообновление для форка PengVIn **Red Tux Slop** ([grechka731/red-tux-slop-port](https://github.com/grechka731/red-tux-slop-port), GPL-3.0, Linux AMD RADV).

- **Тип проекта:** лаунчер-компаньон для [red-tux-slop-port](https://github.com/grechka731/red-tux-slop-port)
- **Исходники форка порта:** [grechka731/red-tux-slop-port](https://github.com/grechka731/red-tux-slop-port) (GPL-3.0, база upstream PengVIn `rad:z2K8fticzSEZb5PF9YDFk2GHY3V3b`, коммит `b894edd6`)
- **Платформа:** Linux (x86_64), AMD GPU (RADV, проверено на RDNA 2)
- **Файлы игры / бинарники / ключи / загрузки:** отсутствуют. Лаунчер сам клонирует и собирает наш форк из исходников и ищет файлы игры на дисках (`game_scarlett_master.exe` или `shaders.rpf`).
- **Лицензия:** MIT (скрипты лаунчера); форк порта: GPL-3.0
- **Статус замеров:** локальные самозамеры (`self-reported`) из CSV-телеметрии

### Состав
- `launcher.py`: интерфейс GTK4/libadwaita, редактор `config.toml`, моды, сохранения, кнопки установки/сборки порта и поиска файлов игры.
- `adaptive.py`: сканер железа (CPU, GPU, RAM, дисплей, PCIe) и подбор графики по модели узкого места GPU/CPU, откалиброванной по реальным логам.
- `updater.py`: клонирует и обновляет [grechka731/red-tux-slop-port](https://github.com/grechka731/red-tux-slop-port), собирает `v4-unstable` через `cargo build --release`, обновляет `launcher.py` и ищет файлы игры (`find-game`). Сохранения и `config.toml` не затрагивает.
- `dynamic_tuner.py`: опциональный живой тюнер (читает CSV и sysfs VRAM/температуру, меняет безопасные live-ключи через `pengvin console set`, при выходе возвращает бэкап).
- `play-v4.sh`: скрипт запуска `v4-unstable` (сам определяет `GAME_DIR`, не перезаписывает `recording_threads` из `config.toml`).
- `assets/`: фон и иконки лаунчера (без скриншотов игры).

### Требования
- Linux, GTK4, libadwaita, PyGObject (`gi`), PyCairo, Python 3.11+
- Для сборки форка: Rust (`rustup`), компилятор C, `glslang`, AMD GPU (RADV)
- Опционально: `gamemode`, `mangohud`, `vulkan-tools` (`vulkaninfo`), `xrandr`

### Быстрый старт
```bash
git clone https://github.com/grechka731/red-tux-slop.git
cd red-tux-slop
python3 updater.py install   # клонирует и собирает grechka731/red-tux-slop-port
python3 updater.py find-game # ищет файлы игры в ~/Games, ~, /mnt, /media, /run/media
./launcher.py
```

CLI автоподбора:
```bash
python3 adaptive.py scan
python3 adaptive.py recommend --fps 60
python3 adaptive.py apply --fps 60
```

### Автоматические ПК-настройки
При старте лаунчера и перед каждым запуском автоматически выставляются:
- `graphics.damage_models_enabled = true`
- `input.keyboard_mouse = true`, `input.keyboard_to_title = false`, `input.phone_walk = true`, `input.mouse_capture = false`
- `input.adaptive_triggers = false`, `input.trigger_strength = 0.0`
- `input.rumble_strength = 0.0`, `input.steam_haptics = false`, `input.haptics_strength = 0.0`
- `input.light_bar_brightness = 0.0`, `input.background_gamepad = false`
- `audio.controller_speaker = false`

Язык самой игры, метрические единицы (км/ч, °C), субтитры и режим прицеливания хранятся в файле профиля `SettingsProfileSettings` (`ASAV`), а не в `config.toml`.

### Автообновление
Настраивается на вкладке **Обновления** в лаунчере или в `~/.config/pengvin-4650g/updater.json`:
```json
{
  "provider": "github",
  "launcher_repo": "https://github.com/grechka731/red-tux-slop.git",
  "fork_repo": "https://github.com/grechka731/red-tux-slop-port.git",
  "manifest_url": "",
  "branch": "main",
  "auto_check": true
}
```

### Замеры FPS на эталонном железе (self-reported)
- CPU: AMD Ryzen 5 PRO 4650G (6C/12T, Zen 2, 2x4 MiB L3)
- GPU: AMD Radeon RX 6600 (8 ГБ VRAM, RDNA 2, ReBAR ON, PCIe 3.0 x8)
- RAM: 32 ГБ DDR4
- Вывод: 1920x1080, `HDMI-A-1` (60 Гц)
- Настройки: `preset = "series_s"`, `upscaler = "fsr4"`, `upscaler_quality = "performance"` (`960x528`), `fsr4_model = "lite"`, `frame_generation = "fsr"` (`2x`), `ray_traced_lighting = true`

| Лог | Сэмплы (с) | Base FPS p10 / p50 / p90 | FG FPS p50 / p90 / max | Инпут-лаг (p50) | Потребление GPU (p50) | VRAM (p50 / max) |
|---|---:|---:|---:|---:|---:|---:|
| `20261226-121733-13165` (`fast_shaders=true`, `half`) | 1659 | 25.0 / 32.0 / 42.0 | 63.8 / 83.8 / 111.7 | 86.6 мс | 70 Вт | 7367 / 7808 МиБ |
| `20261226-175443-75864` (`quarter`) | 223 | 26.0 / 32.9 / 39.9 | 64.9 / 76.9 / 87.7 | 84.3 мс | 70 Вт | 7245 / 7346 МиБ |
| `20261226-231251-124815` (`quarter`, `v4-unstable`) | 39 | 26.0 / 36.9 / 43.0 | 72.7 / 83.9 / 89.9 | 76.0 мс | 73 Вт | 7369 / 7476 МиБ |

Ограничения:
- Упор в CPU на Ryzen 5 PRO 4650G (RX 6600 потребляет ~70 Вт в медиане).
- На 8 ГБ VRAM при включённом RT память держится в `Tight` (7.2-7.8 ГиБ даже при `texture_detail = "quarter"`).
- FG `2x` добавляет задержку (~76-87 мс при `frame_latency = 2`, ~55-68 мс ориентировочно при `frame_latency = 1` + `anti_lag`).

Рекомендуемый конфиг для стабильных 60 FPS (`30 base x 2 FG`):
- `frame_interval = 33.33`, `frame_latency = 1`, `frame_start = "anti_lag"`, `vsync = false`, `upscaler_quality = "balanced"` (или `"performance"` для меньших просадок), `texture_detail = "quarter"`, `small_objects = "fewest"`, `recording_threads = 6`, `recording_async_compute = false`, `RADV_PERFTEST = "sam"`, `dev.console_socket = false`.
- `ray_traced_lighting = true` и значения `medium` для `ambient_lighting_quality`, `global_illumination_quality`, `lighting_quality`, `reflection_quality` обязательны: без них в помещениях появляются синие засветы и пересветы.

### Пути
Скрипты используют пути относительно папки репозитория и `$HOME` (`XDG_CONFIG_HOME`, `XDG_CACHE_HOME`). Если бинарник или файлы игры лежат в другом месте, передайте `PENGVIN_BIN`, `GAME_DIR`, `UNSTABLE_DEPS` и `UNSTABLE_CACHE` для `play-v4.sh`.

### Безопасность
- Нет бинарников, DLL, шейдеров, ассетов игры, телеметрии и хранения паролей/токенов.
- `updater.py` обращается только к URL, указанным пользователем.
