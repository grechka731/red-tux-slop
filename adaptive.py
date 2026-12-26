#!/usr/bin/env python3
"""Adaptive hardware scanner and graphics preset recommender for Red Tux Slop (PengVIn AMD port).

Scans the PC (CPU, GPU, RAM, display, OS), benchmarks CPU single/multi-thread and memory
bandwidth, matches the hardware against built-in AMD GPU / CPU databases, and computes the
best graphics settings for a desired FPS (with +15% headroom) for the PengVIn AMD port.

CLI:
  python3 adaptive.py scan [--no-bench] [--json]
  python3 adaptive.py recommend --fps 90 [--json]
  python3 adaptive.py apply --fps 90 [--config PATH] [--dry-run]
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

CONFIG_PATH = Path.home() / ".config/pengvin-4650g/config.toml"
SCAN_PATH = Path.home() / ".config/pengvin-4650g/hw-scan.json"

# ---------------------------------------------------------------------------
# Reference machine: Ryzen 5 PRO 4650G (6c/12t Zen 2, 2x4 MiB L3) + Radeon RX 6600 8 GB
# Calibrated from ~1,880 s of real gameplay ultra CSV logs at 1920x1080, FSR4 Performance
# (960x528), Series S + REFERENCE_TIER, RT lighting ON, FG 2x, texture_detail=quarter:
#   - Active-FG base FPS: p10=25.0-26.0, p50=32.0-32.9, mean=32.8-32.9, p90=39.9-42.0
#   - GPU-heavy (>=85 W) base FPS: ~43.5 FPS -> REF_GPU_BASE_FPS = 44.0
#   - CPU/heavy (<=65 W) base FPS: ~27-29 FPS -> REF_CPU_BASE_FPS = 35.5 (p50 smooth min = 32.7)
#   - Active FG ratio: ~1.997x reported (1.92x net accounting for ~4% FG overhead) -> ~62.8 FPS
#   - VRAM usage: 7,245-7,367 MiB median, 7,808 MiB peak (Tight 99.9%) even at quarter textures.
# ---------------------------------------------------------------------------
REF_GPU_SCORE = 100.0
REF_CPU_SCORE = 100.0
REF_RAM_GBS = 51.2
REF_GPU_BASE_FPS = 44.0  # RX 6600, 960x528 -> 1080p, Series S + REFERENCE_TIER, RT lighting ON
REF_CPU_BASE_FPS = 35.5  # 4650G, Series S + REFERENCE_TIER, RT lighting ON, small_objects=fewer
REF_FPS = 32.7  # Combined reference base FPS (kept for backward compatibility)
REF_BENCH_ST = 4.61  # Mops/s, measured on the reference machine (adaptive.bench_cpu_st)
REF_BENCH_MT = 29.45  # Mops/s, measured on the reference machine (adaptive.bench_cpu_mt)
REF_BENCH_MEM = 30.8  # GB/s, measured on the reference machine (adaptive.bench_memory)
HEADROOM = 0.15  # +15% headroom over the desired FPS

# ---------------------------------------------------------------------------
# AMD GPU database. score = relative raster performance, RX 6600 = 100.
# (pattern, name, arch, vram_gb, bus_bits, mem_gbps, cu, boost_mhz, score, rt, fsr4)
# ---------------------------------------------------------------------------
AMD_GPUS: list[dict] = [
    # RDNA 4 (RX 9000)
    dict(pat=r"RX\s*9070\s*XT", name="Radeon RX 9070 XT", arch="RDNA4", vram=16, bus=256, mem=20.0, cu=64, boost=2970, score=255, rt=True, fsr4="native"),
    dict(pat=r"RX\s*9070\s*GRE", name="Radeon RX 9070 GRE", arch="RDNA4", vram=12, bus=192, mem=18.0, cu=48, boost=2790, score=190, rt=True, fsr4="native"),
    dict(pat=r"RX\s*9070", name="Radeon RX 9070", arch="RDNA4", vram=16, bus=256, mem=20.0, cu=56, boost=2520, score=225, rt=True, fsr4="native"),
    dict(pat=r"RX\s*9060\s*XT", name="Radeon RX 9060 XT 16GB", arch="RDNA4", vram=16, bus=128, mem=20.0, cu=32, boost=3130, score=160, rt=True, fsr4="native"),
    dict(pat=r"RX\s*9060\s*XT", name="Radeon RX 9060 XT 8GB", arch="RDNA4", vram=8, bus=128, mem=20.0, cu=32, boost=3130, score=150, rt=True, fsr4="native"),
    dict(pat=r"RX\s*9060", name="Radeon RX 9060", arch="RDNA4", vram=8, bus=128, mem=18.0, cu=28, boost=2700, score=135, rt=True, fsr4="native"),
    # RDNA 3 (RX 7000)
    dict(pat=r"RX\s*7900\s*XTX", name="Radeon RX 7900 XTX", arch="RDNA3", vram=24, bus=384, mem=20.0, cu=96, boost=2500, score=260, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7900\s*XT", name="Radeon RX 7900 XT", arch="RDNA3", vram=20, bus=320, mem=20.0, cu=84, boost=2394, score=225, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7900\s*GRE", name="Radeon RX 7900 GRE", arch="RDNA3", vram=16, bus=256, mem=18.0, cu=80, boost=2245, score=190, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7800\s*XT", name="Radeon RX 7800 XT", arch="RDNA3", vram=16, bus=256, mem=19.5, cu=60, boost=2430, score=180, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7700\s*XT", name="Radeon RX 7700 XT", arch="RDNA3", vram=12, bus=192, mem=18.0, cu=54, boost=2544, score=160, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7650\s*GRE", name="Radeon RX 7650 GRE", arch="RDNA3", vram=8, bus=128, mem=18.0, cu=32, boost=2695, score=125, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7600\s*XT", name="Radeon RX 7600 XT", arch="RDNA3", vram=16, bus=128, mem=18.0, cu=32, boost=2755, score=128, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7600", name="Radeon RX 7600", arch="RDNA3", vram=8, bus=128, mem=18.0, cu=32, boost=2655, score=118, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7700S", name="Radeon RX 7700S", arch="RDNA3", vram=8, bus=128, mem=18.0, cu=32, boost=2200, score=110, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7600M\s*XT", name="Radeon RX 7600M XT", arch="RDNA3", vram=8, bus=128, mem=18.0, cu=32, boost=2300, score=105, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7600S", name="Radeon RX 7600S", arch="RDNA3", vram=8, bus=128, mem=16.0, cu=28, boost=1865, score=85, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*7600M", name="Radeon RX 7600M", arch="RDNA3", vram=8, bus=128, mem=16.0, cu=28, boost=2070, score=80, rt=True, fsr4="lite"),
    # RDNA 2 (RX 6000)
    dict(pat=r"RX\s*6950\s*XT", name="Radeon RX 6950 XT", arch="RDNA2", vram=16, bus=256, mem=18.0, cu=80, boost=2310, score=218, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6900\s*XT", name="Radeon RX 6900 XT", arch="RDNA2", vram=16, bus=256, mem=16.0, cu=80, boost=2250, score=205, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6800\s*XT", name="Radeon RX 6800 XT", arch="RDNA2", vram=16, bus=256, mem=16.0, cu=72, boost=2250, score=190, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6800M", name="Radeon RX 6800M", arch="RDNA2", vram=12, bus=192, mem=16.0, cu=40, boost=2300, score=150, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6800", name="Radeon RX 6800", arch="RDNA2", vram=16, bus=256, mem=16.0, cu=60, boost=2105, score=168, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6750\s*XT", name="Radeon RX 6750 XT", arch="RDNA2", vram=12, bus=192, mem=18.0, cu=40, boost=2600, score=143, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6700\s*XT", name="Radeon RX 6700 XT", arch="RDNA2", vram=12, bus=192, mem=16.0, cu=40, boost=2581, score=135, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6700M", name="Radeon RX 6700M", arch="RDNA2", vram=10, bus=160, mem=16.0, cu=36, boost=2300, score=120, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6700", name="Radeon RX 6700 10GB", arch="RDNA2", vram=10, bus=160, mem=16.0, cu=36, boost=2545, score=122, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6650\s*XT", name="Radeon RX 6650 XT", arch="RDNA2", vram=8, bus=128, mem=17.5, cu=32, boost=2635, score=119, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6600\s*XT", name="Radeon RX 6600 XT", arch="RDNA2", vram=8, bus=128, mem=16.0, cu=32, boost=2589, score=113, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6600M", name="Radeon RX 6600M", arch="RDNA2", vram=8, bus=128, mem=14.0, cu=28, boost=2177, score=95, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6600", name="Radeon RX 6600", arch="RDNA2", vram=8, bus=128, mem=14.0, cu=28, boost=2491, score=100, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6500\s*XT", name="Radeon RX 6500 XT", arch="RDNA2", vram=4, bus=64, mem=18.0, cu=16, boost=2815, score=55, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6500M", name="Radeon RX 6500M", arch="RDNA2", vram=4, bus=64, mem=18.0, cu=16, boost=2191, score=45, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6400", name="Radeon RX 6400", arch="RDNA2", vram=4, bus=64, mem=16.0, cu=12, boost=2321, score=42, rt=True, fsr4="lite"),
    dict(pat=r"RX\s*6300M", name="Radeon RX 6300M", arch="RDNA2", vram=2, bus=64, mem=16.0, cu=12, boost=1800, score=30, rt=True, fsr4="lite"),
    # RDNA 1 (RX 5000)
    dict(pat=r"RX\s*5700\s*XT", name="Radeon RX 5700 XT", arch="RDNA1", vram=8, bus=256, mem=14.0, cu=40, boost=1905, score=95, rt=False, fsr4="none"),
    dict(pat=r"RX\s*5700M", name="Radeon RX 5700M", arch="RDNA1", vram=8, bus=256, mem=14.0, cu=36, boost=1720, score=80, rt=False, fsr4="none"),
    dict(pat=r"RX\s*5700", name="Radeon RX 5700", arch="RDNA1", vram=8, bus=256, mem=14.0, cu=36, boost=1725, score=85, rt=False, fsr4="none"),
    dict(pat=r"RX\s*5600\s*XT", name="Radeon RX 5600 XT", arch="RDNA1", vram=6, bus=192, mem=14.0, cu=36, boost=1560, score=75, rt=False, fsr4="none"),
    dict(pat=r"RX\s*5600M", name="Radeon RX 5600M", arch="RDNA1", vram=6, bus=192, mem=12.0, cu=36, boost=1265, score=62, rt=False, fsr4="none"),
    dict(pat=r"RX\s*5500\s*XT", name="Radeon RX 5500 XT 8GB", arch="RDNA1", vram=8, bus=128, mem=14.0, cu=22, boost=1845, score=55, rt=False, fsr4="none"),
    dict(pat=r"RX\s*5500\s*XT", name="Radeon RX 5500 XT 4GB", arch="RDNA1", vram=4, bus=128, mem=14.0, cu=22, boost=1845, score=50, rt=False, fsr4="none"),
    dict(pat=r"RX\s*5500M", name="Radeon RX 5500M", arch="RDNA1", vram=4, bus=128, mem=14.0, cu=22, boost=1645, score=45, rt=False, fsr4="none"),
    dict(pat=r"RX\s*5300", name="Radeon RX 5300", arch="RDNA1", vram=3, bus=96, mem=14.0, cu=22, boost=1645, score=40, rt=False, fsr4="none"),
    # Vega / GCN
    dict(pat=r"RADEON\s*VII", name="Radeon VII", arch="Vega", vram=16, bus=4096, mem=2.0, cu=60, boost=1750, score=80, rt=False, fsr4="none"),
    dict(pat=r"VEGA\s*64", name="Radeon RX Vega 64", arch="Vega", vram=8, bus=2048, mem=1.89, cu=64, boost=1546, score=65, rt=False, fsr4="none"),
    dict(pat=r"VEGA\s*56", name="Radeon RX Vega 56", arch="Vega", vram=8, bus=2048, mem=1.6, cu=56, boost=1471, score=55, rt=False, fsr4="none"),
    dict(pat=r"RX\s*590", name="Radeon RX 590", arch="GCN4", vram=8, bus=256, mem=8.0, cu=36, boost=1545, score=45, rt=False, fsr4="none"),
    dict(pat=r"RX\s*580", name="Radeon RX 580 8GB", arch="GCN4", vram=8, bus=256, mem=8.0, cu=36, boost=1340, score=40, rt=False, fsr4="none"),
    dict(pat=r"RX\s*580", name="Radeon RX 580 4GB", arch="GCN4", vram=4, bus=256, mem=7.0, cu=36, boost=1340, score=38, rt=False, fsr4="none"),
    dict(pat=r"RX\s*570", name="Radeon RX 570 8GB", arch="GCN4", vram=8, bus=256, mem=7.0, cu=32, boost=1244, score=35, rt=False, fsr4="none"),
    dict(pat=r"RX\s*570", name="Radeon RX 570 4GB", arch="GCN4", vram=4, bus=256, mem=7.0, cu=32, boost=1244, score=33, rt=False, fsr4="none"),
    dict(pat=r"RX\s*480", name="Radeon RX 480 8GB", arch="GCN4", vram=8, bus=256, mem=8.0, cu=36, boost=1266, score=38, rt=False, fsr4="none"),
    dict(pat=r"RX\s*480", name="Radeon RX 480 4GB", arch="GCN4", vram=4, bus=256, mem=8.0, cu=36, boost=1266, score=36, rt=False, fsr4="none"),
    dict(pat=r"RX\s*470", name="Radeon RX 470", arch="GCN4", vram=4, bus=256, mem=6.6, cu=32, boost=1206, score=32, rt=False, fsr4="none"),
    dict(pat=r"RX\s*560", name="Radeon RX 560", arch="GCN4", vram=4, bus=128, mem=7.0, cu=16, boost=1275, score=22, rt=False, fsr4="none"),
    dict(pat=r"RX\s*550", name="Radeon RX 550", arch="GCN4", vram=4, bus=128, mem=7.0, cu=8, boost=1183, score=15, rt=False, fsr4="none"),
    dict(pat=r"FURY\s*X", name="Radeon R9 Fury X", arch="GCN3", vram=4, bus=4096, mem=1.0, cu=64, boost=1050, score=55, rt=False, fsr4="none"),
    dict(pat=r"FURY\s*NANO", name="Radeon R9 Nano", arch="GCN3", vram=4, bus=4096, mem=1.0, cu=64, boost=1000, score=45, rt=False, fsr4="none"),
    dict(pat=r"R9\s*FURY", name="Radeon R9 Fury", arch="GCN3", vram=4, bus=4096, mem=1.0, cu=56, boost=1000, score=48, rt=False, fsr4="none"),
    dict(pat=r"R9\s*390\s*X", name="Radeon R9 390X", arch="GCN2", vram=8, bus=512, mem=6.0, cu=44, boost=1050, score=35, rt=False, fsr4="none"),
    dict(pat=r"R9\s*390", name="Radeon R9 390", arch="GCN2", vram=8, bus=512, mem=6.0, cu=40, boost=1000, score=32, rt=False, fsr4="none"),
    dict(pat=r"R9\s*380\s*X", name="Radeon R9 380X", arch="GCN3", vram=4, bus=256, mem=5.7, cu=32, boost=970, score=25, rt=False, fsr4="none"),
    dict(pat=r"R9\s*380", name="Radeon R9 380", arch="GCN3", vram=4, bus=256, mem=5.5, cu=28, boost=970, score=23, rt=False, fsr4="none"),
    dict(pat=r"R9\s*290\s*X", name="Radeon R9 290X", arch="GCN2", vram=4, bus=512, mem=5.0, cu=44, boost=1000, score=30, rt=False, fsr4="none"),
    dict(pat=r"R9\s*290", name="Radeon R9 290", arch="GCN2", vram=4, bus=512, mem=5.0, cu=40, boost=947, score=28, rt=False, fsr4="none"),
    dict(pat=r"R9\s*280\s*X", name="Radeon R9 280X", arch="GCN1", vram=3, bus=384, mem=6.0, cu=32, boost=1000, score=22, rt=False, fsr4="none"),
    dict(pat=r"R9\s*280", name="Radeon R9 280", arch="GCN1", vram=3, bus=384, mem=5.0, cu=28, boost=933, score=19, rt=False, fsr4="none"),
    dict(pat=r"HD\s*7970", name="Radeon HD 7970", arch="GCN1", vram=3, bus=384, mem=5.5, cu=32, boost=925, score=20, rt=False, fsr4="none"),
    dict(pat=r"HD\s*7950", name="Radeon HD 7950", arch="GCN1", vram=3, bus=384, mem=5.0, cu=28, boost=800, score=17, rt=False, fsr4="none"),
    dict(pat=r"HD\s*7870", name="Radeon HD 7870", arch="GCN1", vram=2, bus=256, mem=4.8, cu=20, boost=1000, score=15, rt=False, fsr4="none"),
    dict(pat=r"HD\s*7850", name="Radeon HD 7850", arch="GCN1", vram=2, bus=256, mem=4.8, cu=16, boost=860, score=12, rt=False, fsr4="none"),
    dict(pat=r"HD\s*7770", name="Radeon HD 7770", arch="GCN1", vram=1, bus=128, mem=4.5, cu=10, boost=1000, score=8, rt=False, fsr4="none"),
    # iGPUs
    dict(pat=r"RADEON\s*890M", name="Radeon 890M", arch="RDNA3.5", vram=0, bus=128, mem=0, cu=16, boost=2900, score=45, rt=True, fsr4="lite"),
    dict(pat=r"RADEON\s*880M", name="Radeon 880M", arch="RDNA3.5", vram=0, bus=128, mem=0, cu=12, boost=2900, score=38, rt=True, fsr4="lite"),
    dict(pat=r"RADEON\s*860M", name="Radeon 860M", arch="RDNA3.5", vram=0, bus=128, mem=0, cu=8, boost=2900, score=28, rt=True, fsr4="lite"),
    dict(pat=r"RADEON\s*840M", name="Radeon 840M", arch="RDNA3.5", vram=0, bus=128, mem=0, cu=4, boost=2900, score=15, rt=True, fsr4="lite"),
    dict(pat=r"RADEON\s*780M", name="Radeon 780M", arch="RDNA3", vram=0, bus=128, mem=0, cu=12, boost=2700, score=35, rt=True, fsr4="lite"),
    dict(pat=r"RADEON\s*760M", name="Radeon 760M", arch="RDNA3", vram=0, bus=128, mem=0, cu=8, boost=2600, score=25, rt=True, fsr4="lite"),
    dict(pat=r"RADEON\s*740M", name="Radeon 740M", arch="RDNA3", vram=0, bus=128, mem=0, cu=4, boost=2500, score=15, rt=True, fsr4="lite"),
    dict(pat=r"RADEON\s*680M", name="Radeon 680M", arch="RDNA2", vram=0, bus=128, mem=0, cu=12, boost=2200, score=28, rt=True, fsr4="lite"),
    dict(pat=r"RADEON\s*660M", name="Radeon 660M", arch="RDNA2", vram=0, bus=128, mem=0, cu=6, boost=1900, score=15, rt=True, fsr4="lite"),
    dict(pat=r"RADEON\s*610M", name="Radeon 610M", arch="RDNA2", vram=0, bus=128, mem=0, cu=2, boost=1900, score=8, rt=True, fsr4="lite"),
    dict(pat=r"VEGA\s*11", name="Radeon Vega 11", arch="Vega", vram=0, bus=128, mem=0, cu=11, boost=1400, score=12, rt=False, fsr4="none"),
    dict(pat=r"VEGA\s*8", name="Radeon Vega 8", arch="Vega", vram=0, bus=128, mem=0, cu=8, boost=2000, score=10, rt=False, fsr4="none"),
    dict(pat=r"VEGA\s*7", name="Radeon Vega 7", arch="Vega", vram=0, bus=128, mem=0, cu=7, boost=1900, score=8, rt=False, fsr4="none"),
    dict(pat=r"VEGA\s*6", name="Radeon Vega 6", arch="Vega", vram=0, bus=128, mem=0, cu=6, boost=1800, score=6, rt=False, fsr4="none"),
    dict(pat=r"VEGA\s*3", name="Radeon Vega 3", arch="Vega", vram=0, bus=128, mem=0, cu=3, boost=1100, score=4, rt=False, fsr4="none"),
    dict(pat=r"RENOIR", name="Radeon Vega 7 (Renoir iGPU)", arch="Vega", vram=0, bus=128, mem=0, cu=7, boost=1900, score=8, rt=False, fsr4="none"),
    dict(pat=r"CEZANNE", name="Radeon Vega 8 (Cezanne iGPU)", arch="Vega", vram=0, bus=128, mem=0, cu=8, boost=2000, score=10, rt=False, fsr4="none"),
    dict(pat=r"PICASSO", name="Radeon Vega 11 (Picasso iGPU)", arch="Vega", vram=0, bus=128, mem=0, cu=11, boost=1400, score=12, rt=False, fsr4="none"),
    dict(pat=r"RAVEN", name="Radeon Vega 8 (Raven iGPU)", arch="Vega", vram=0, bus=128, mem=0, cu=8, boost=1100, score=9, rt=False, fsr4="none"),
    dict(pat=r"REMBRANDT", name="Radeon 680M (Rembrandt iGPU)", arch="RDNA2", vram=0, bus=128, mem=0, cu=12, boost=2200, score=28, rt=True, fsr4="lite"),
    dict(pat=r"PHOENIX", name="Radeon 780M (Phoenix iGPU)", arch="RDNA3", vram=0, bus=128, mem=0, cu=12, boost=2700, score=35, rt=True, fsr4="lite"),
    dict(pat=r"STRIX", name="Radeon 890M (Strix iGPU)", arch="RDNA3.5", vram=0, bus=128, mem=0, cu=16, boost=2900, score=45, rt=True, fsr4="lite"),
    dict(pat=r"GRANITE", name="Radeon 2CU (Granite Ridge iGPU)", arch="RDNA2", vram=0, bus=128, mem=0, cu=2, boost=2200, score=8, rt=True, fsr4="lite"),
]

# ---------------------------------------------------------------------------
# CPU database. st/mt = relative single/multi-thread score, Ryzen 5 PRO 4650G = 100.
# (pattern, name, vendor, arch, cores, threads, base_ghz, boost_ghz, l3_mb, st, mt)
# ---------------------------------------------------------------------------
CPUS: list[dict] = [
    # AMD Ryzen 1000 (Zen 1)
    dict(pat=r"RYZEN\s*3\s*1200", name="Ryzen 3 1200", vendor="AMD", arch="Zen 1", cores=4, threads=4, base=3.1, boost=3.4, l3=8, st=72, mt=45),
    dict(pat=r"RYZEN\s*3\s*1300X", name="Ryzen 3 1300X", vendor="AMD", arch="Zen 1", cores=4, threads=4, base=3.5, boost=3.7, l3=8, st=78, mt=48),
    dict(pat=r"RYZEN\s*5\s*1400", name="Ryzen 5 1400", vendor="AMD", arch="Zen 1", cores=4, threads=8, base=3.2, boost=3.4, l3=8, st=72, mt=62),
    dict(pat=r"RYZEN\s*5\s*1500X", name="Ryzen 5 1500X", vendor="AMD", arch="Zen 1", cores=4, threads=8, base=3.5, boost=3.7, l3=16, st=78, mt=68),
    dict(pat=r"RYZEN\s*5\s*1600AF", name="Ryzen 5 1600 AF", vendor="AMD", arch="Zen+", cores=6, threads=12, base=3.2, boost=3.6, l3=16, st=76, mt=88),
    dict(pat=r"RYZEN\s*5\s*1600X", name="Ryzen 5 1600X", vendor="AMD", arch="Zen 1", cores=6, threads=12, base=3.6, boost=4.0, l3=16, st=84, mt=98),
    dict(pat=r"RYZEN\s*5\s*1600", name="Ryzen 5 1600", vendor="AMD", arch="Zen 1", cores=6, threads=12, base=3.2, boost=3.6, l3=16, st=76, mt=88),
    dict(pat=r"RYZEN\s*7\s*1700X", name="Ryzen 7 1700X", vendor="AMD", arch="Zen 1", cores=8, threads=16, base=3.4, boost=3.8, l3=16, st=82, mt=118),
    dict(pat=r"RYZEN\s*7\s*1700", name="Ryzen 7 1700", vendor="AMD", arch="Zen 1", cores=8, threads=16, base=3.0, boost=3.7, l3=16, st=78, mt=110),
    dict(pat=r"RYZEN\s*7\s*1800X", name="Ryzen 7 1800X", vendor="AMD", arch="Zen 1", cores=8, threads=16, base=3.6, boost=4.0, l3=16, st=86, mt=124),
    dict(pat=r"THREADRIPPER\s*1920X", name="Ryzen Threadripper 1920X", vendor="AMD", arch="Zen 1", cores=12, threads=24, base=3.5, boost=4.0, l3=32, st=84, mt=175),
    dict(pat=r"THREADRIPPER\s*1950X", name="Ryzen Threadripper 1950X", vendor="AMD", arch="Zen 1", cores=16, threads=32, base=3.4, boost=4.0, l3=32, st=84, mt=230),
    # AMD Ryzen 2000 (Zen+)
    dict(pat=r"RYZEN\s*3\s*2200G", name="Ryzen 3 2200G", vendor="AMD", arch="Zen", cores=4, threads=4, base=3.5, boost=3.7, l3=4, st=76, mt=46),
    dict(pat=r"RYZEN\s*5\s*2400G", name="Ryzen 5 2400G", vendor="AMD", arch="Zen", cores=4, threads=8, base=3.6, boost=3.9, l3=4, st=80, mt=64),
    dict(pat=r"RYZEN\s*5\s*2600X", name="Ryzen 5 2600X", vendor="AMD", arch="Zen+", cores=6, threads=12, base=3.6, boost=4.2, l3=16, st=92, mt=108),
    dict(pat=r"RYZEN\s*5\s*2600", name="Ryzen 5 2600", vendor="AMD", arch="Zen+", cores=6, threads=12, base=3.4, boost=3.9, l3=16, st=86, mt=100),
    dict(pat=r"RYZEN\s*7\s*2700X", name="Ryzen 7 2700X", vendor="AMD", arch="Zen+", cores=8, threads=16, base=3.7, boost=4.3, l3=16, st=96, mt=132),
    dict(pat=r"RYZEN\s*7\s*2700E", name="Ryzen 7 2700E", vendor="AMD", arch="Zen+", cores=8, threads=16, base=2.8, boost=4.0, l3=16, st=86, mt=110),
    dict(pat=r"RYZEN\s*7\s*2700", name="Ryzen 7 2700", vendor="AMD", arch="Zen+", cores=8, threads=16, base=3.2, boost=4.1, l3=16, st=90, mt=122),
    dict(pat=r"THREADRIPPER\s*2920X", name="Ryzen Threadripper 2920X", vendor="AMD", arch="Zen+", cores=12, threads=24, base=3.5, boost=4.3, l3=32, st=90, mt=190),
    dict(pat=r"THREADRIPPER\s*2950X", name="Ryzen Threadripper 2950X", vendor="AMD", arch="Zen+", cores=16, threads=32, base=3.5, boost=4.4, l3=32, st=90, mt=250),
    dict(pat=r"THREADRIPPER\s*2970WX", name="Ryzen Threadripper 2970WX", vendor="AMD", arch="Zen+", cores=24, threads=48, base=3.0, boost=4.2, l3=64, st=88, mt=330),
    dict(pat=r"THREADRIPPER\s*2990WX", name="Ryzen Threadripper 2990WX", vendor="AMD", arch="Zen+", cores=32, threads=64, base=3.0, boost=4.2, l3=64, st=88, mt=420),
    # AMD Ryzen 3000 (Zen 2)
    dict(pat=r"RYZEN\s*3\s*3100", name="Ryzen 3 3100", vendor="AMD", arch="Zen 2", cores=4, threads=8, base=3.6, boost=3.9, l3=16, st=94, mt=72),
    dict(pat=r"RYZEN\s*3\s*3300X", name="Ryzen 3 3300X", vendor="AMD", arch="Zen 2", cores=4, threads=8, base=3.8, boost=4.3, l3=16, st=102, mt=78),
    dict(pat=r"RYZEN\s*3\s*3200G", name="Ryzen 3 3200G", vendor="AMD", arch="Zen+", cores=4, threads=4, base=3.6, boost=4.0, l3=4, st=82, mt=50),
    dict(pat=r"RYZEN\s*5\s*3400G", name="Ryzen 5 3400G", vendor="AMD", arch="Zen+", cores=4, threads=8, base=3.7, boost=4.2, l3=4, st=88, mt=70),
    dict(pat=r"RYZEN\s*5\s*3500X", name="Ryzen 5 3500X", vendor="AMD", arch="Zen 2", cores=6, threads=6, base=3.6, boost=4.1, l3=32, st=100, mt=95),
    dict(pat=r"RYZEN\s*5\s*3500", name="Ryzen 5 3500", vendor="AMD", arch="Zen 2", cores=6, threads=6, base=3.6, boost=4.1, l3=16, st=98, mt=90),
    dict(pat=r"RYZEN\s*5\s*3600XT", name="Ryzen 5 3600XT", vendor="AMD", arch="Zen 2", cores=6, threads=12, base=3.8, boost=4.5, l3=32, st=108, mt=126),
    dict(pat=r"RYZEN\s*5\s*3600X", name="Ryzen 5 3600X", vendor="AMD", arch="Zen 2", cores=6, threads=12, base=3.8, boost=4.4, l3=32, st=106, mt=124),
    dict(pat=r"RYZEN\s*5\s*3600", name="Ryzen 5 3600", vendor="AMD", arch="Zen 2", cores=6, threads=12, base=3.6, boost=4.2, l3=32, st=100, mt=118),
    dict(pat=r"RYZEN\s*7\s*3700X", name="Ryzen 7 3700X", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=3.6, boost=4.4, l3=32, st=104, mt=150),
    dict(pat=r"RYZEN\s*7\s*3800XT", name="Ryzen 7 3800XT", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=3.9, boost=4.7, l3=32, st=112, mt=160),
    dict(pat=r"RYZEN\s*7\s*3800X", name="Ryzen 7 3800X", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=3.9, boost=4.5, l3=32, st=110, mt=158),
    dict(pat=r"RYZEN\s*9\s*3900XT", name="Ryzen 9 3900XT", vendor="AMD", arch="Zen 2", cores=12, threads=24, base=3.8, boost=4.7, l3=64, st=110, mt=220),
    dict(pat=r"RYZEN\s*9\s*3900X", name="Ryzen 9 3900X", vendor="AMD", arch="Zen 2", cores=12, threads=24, base=3.8, boost=4.6, l3=64, st=108, mt=215),
    dict(pat=r"RYZEN\s*9\s*3950X", name="Ryzen 9 3950X", vendor="AMD", arch="Zen 2", cores=16, threads=32, base=3.5, boost=4.7, l3=64, st=112, mt=280),
    dict(pat=r"RYZEN\s*5\s*PRO\s*4650GE", name="Ryzen 5 PRO 4650GE", vendor="AMD", arch="Zen 2", cores=6, threads=12, base=3.3, boost=4.2, l3=8, st=96, mt=96),
    dict(pat=r"RYZEN\s*5\s*PRO\s*4650G", name="Ryzen 5 PRO 4650G", vendor="AMD", arch="Zen 2", cores=6, threads=12, base=3.7, boost=4.2, l3=8, st=100, mt=100),
    dict(pat=r"RYZEN\s*5\s*4600G", name="Ryzen 5 4600G", vendor="AMD", arch="Zen 2", cores=6, threads=12, base=3.7, boost=4.2, l3=8, st=100, mt=100),
    dict(pat=r"RYZEN\s*5\s*4500", name="Ryzen 5 4500", vendor="AMD", arch="Zen 2", cores=6, threads=12, base=3.6, boost=4.1, l3=8, st=96, mt=95),
    dict(pat=r"RYZEN\s*7\s*PRO\s*4750GE", name="Ryzen 7 PRO 4750GE", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=3.1, boost=4.3, l3=8, st=100, mt=130),
    dict(pat=r"RYZEN\s*7\s*PRO\s*4750G", name="Ryzen 7 PRO 4750G", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=3.6, boost=4.4, l3=8, st=104, mt=135),
    dict(pat=r"RYZEN\s*7\s*4700G", name="Ryzen 7 4700G", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=3.6, boost=4.4, l3=8, st=104, mt=135),
    dict(pat=r"RYZEN\s*3\s*4100", name="Ryzen 3 4100", vendor="AMD", arch="Zen 2", cores=4, threads=8, base=3.8, boost=4.0, l3=4, st=96, mt=74),
    dict(pat=r"RYZEN\s*5\s*4600H", name="Ryzen 5 4600H", vendor="AMD", arch="Zen 2", cores=6, threads=12, base=3.0, boost=4.0, l3=8, st=94, mt=95),
    dict(pat=r"RYZEN\s*7\s*4800H", name="Ryzen 7 4800H", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=2.9, boost=4.2, l3=8, st=100, mt=130),
    dict(pat=r"RYZEN\s*9\s*4900HS", name="Ryzen 9 4900HS", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=3.0, boost=4.3, l3=8, st=102, mt=135),
    dict(pat=r"RYZEN\s*9\s*4900H", name="Ryzen 9 4900H", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=3.3, boost=4.4, l3=8, st=104, mt=138),
    dict(pat=r"RYZEN\s*5\s*4500U", name="Ryzen 5 4500U", vendor="AMD", arch="Zen 2", cores=6, threads=6, base=2.3, boost=4.0, l3=8, st=88, mt=78),
    dict(pat=r"RYZEN\s*7\s*4700U", name="Ryzen 7 4700U", vendor="AMD", arch="Zen 2", cores=8, threads=8, base=2.0, boost=4.1, l3=8, st=90, mt=92),
    dict(pat=r"RYZEN\s*7\s*4800U", name="Ryzen 7 4800U", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=1.8, boost=4.2, l3=8, st=92, mt=110),
    dict(pat=r"THREADRIPPER\s*3960X", name="Ryzen Threadripper 3960X", vendor="AMD", arch="Zen 2", cores=24, threads=48, base=3.8, boost=4.5, l3=128, st=106, mt=400),
    dict(pat=r"THREADRIPPER\s*3970X", name="Ryzen Threadripper 3970X", vendor="AMD", arch="Zen 2", cores=32, threads=64, base=3.7, boost=4.5, l3=128, st=108, mt=520),
    dict(pat=r"THREADRIPPER\s*3990X", name="Ryzen Threadripper 3990X", vendor="AMD", arch="Zen 2", cores=64, threads=128, base=2.9, boost=4.3, l3=256, st=110, mt=900),
    # AMD Ryzen 5000 (Zen 3)
    dict(pat=r"RYZEN\s*3\s*5300G", name="Ryzen 3 5300G", vendor="AMD", arch="Zen 3", cores=4, threads=8, base=4.0, boost=4.2, l3=8, st=110, mt=88),
    dict(pat=r"RYZEN\s*5\s*5500", name="Ryzen 5 5500", vendor="AMD", arch="Zen 3", cores=6, threads=12, base=3.6, boost=4.2, l3=16, st=104, mt=112),
    dict(pat=r"RYZEN\s*5\s*5600X3D", name="Ryzen 5 5600X3D", vendor="AMD", arch="Zen 3", cores=6, threads=12, base=3.3, boost=4.4, l3=96, st=112, mt=122),
    dict(pat=r"RYZEN\s*5\s*5600X", name="Ryzen 5 5600X", vendor="AMD", arch="Zen 3", cores=6, threads=12, base=3.7, boost=4.6, l3=32, st=118, mt=126),
    dict(pat=r"RYZEN\s*5\s*5600GT", name="Ryzen 5 5600GT", vendor="AMD", arch="Zen 3", cores=6, threads=12, base=3.6, boost=4.6, l3=16, st=112, mt=120),
    dict(pat=r"RYZEN\s*5\s*5600G", name="Ryzen 5 5600G", vendor="AMD", arch="Zen 3", cores=6, threads=12, base=3.9, boost=4.4, l3=16, st=110, mt=118),
    dict(pat=r"RYZEN\s*5\s*5600", name="Ryzen 5 5600", vendor="AMD", arch="Zen 3", cores=6, threads=12, base=3.5, boost=4.4, l3=32, st=112, mt=120),
    dict(pat=r"RYZEN\s*7\s*5700X3D", name="Ryzen 7 5700X3D", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.0, boost=4.1, l3=96, st=110, mt=155),
    dict(pat=r"RYZEN\s*7\s*5700X", name="Ryzen 7 5700X", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.4, boost=4.6, l3=32, st=118, mt=160),
    dict(pat=r"RYZEN\s*7\s*5700G", name="Ryzen 7 5700G", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.8, boost=4.6, l3=16, st=114, mt=150),
    dict(pat=r"RYZEN\s*7\s*5700", name="Ryzen 7 5700", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.7, boost=4.6, l3=16, st=116, mt=150),
    dict(pat=r"RYZEN\s*7\s*5800X3D", name="Ryzen 7 5800X3D", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.4, boost=4.5, l3=96, st=116, mt=160),
    dict(pat=r"RYZEN\s*7\s*5800X", name="Ryzen 7 5800X", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.8, boost=4.7, l3=32, st=122, mt=168),
    dict(pat=r"RYZEN\s*7\s*5800", name="Ryzen 7 5800", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.4, boost=4.6, l3=32, st=118, mt=160),
    dict(pat=r"RYZEN\s*9\s*5900XT", name="Ryzen 9 5900XT", vendor="AMD", arch="Zen 3", cores=16, threads=32, base=3.3, boost=4.8, l3=64, st=124, mt=290),
    dict(pat=r"RYZEN\s*9\s*5900X", name="Ryzen 9 5900X", vendor="AMD", arch="Zen 3", cores=12, threads=24, base=3.7, boost=4.8, l3=64, st=124, mt=230),
    dict(pat=r"RYZEN\s*9\s*5950X", name="Ryzen 9 5950X", vendor="AMD", arch="Zen 3", cores=16, threads=32, base=3.4, boost=4.9, l3=64, st=128, mt=290),
    dict(pat=r"RYZEN\s*5\s*5500U", name="Ryzen 5 5500U", vendor="AMD", arch="Zen 2", cores=6, threads=12, base=2.1, boost=4.0, l3=8, st=92, mt=88),
    dict(pat=r"RYZEN\s*7\s*5700U", name="Ryzen 7 5700U", vendor="AMD", arch="Zen 2", cores=8, threads=16, base=1.8, boost=4.3, l3=8, st=96, mt=120),
    dict(pat=r"RYZEN\s*5\s*5600H", name="Ryzen 5 5600H", vendor="AMD", arch="Zen 3", cores=6, threads=12, base=3.3, boost=4.2, l3=16, st=108, mt=115),
    dict(pat=r"RYZEN\s*7\s*5800H", name="Ryzen 7 5800H", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.2, boost=4.4, l3=16, st=112, mt=150),
    dict(pat=r"RYZEN\s*9\s*5900HX", name="Ryzen 9 5900HX", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.3, boost=4.6, l3=16, st=116, mt=165),
    dict(pat=r"RYZEN\s*9\s*5980HX", name="Ryzen 9 5980HX", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=3.3, boost=4.8, l3=16, st=118, mt=170),
    dict(pat=r"RYZEN\s*7\s*5800HS", name="Ryzen 7 5800HS", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=2.8, boost=4.4, l3=16, st=110, mt=145),
    dict(pat=r"RYZEN\s*7\s*5825U", name="Ryzen 7 5825U", vendor="AMD", arch="Zen 3", cores=8, threads=16, base=2.0, boost=4.5, l3=16, st=100, mt=125),
    dict(pat=r"RYZEN\s*5\s*5625U", name="Ryzen 5 5625U", vendor="AMD", arch="Zen 3", cores=6, threads=12, base=2.3, boost=4.3, l3=16, st=96, mt=95),
    dict(pat=r"RYZEN\s*7\s*6800H", name="Ryzen 7 6800H", vendor="AMD", arch="Zen 3+", cores=8, threads=16, base=3.2, boost=4.7, l3=16, st=128, mt=175),
    dict(pat=r"RYZEN\s*7\s*6800HS", name="Ryzen 7 6800HS", vendor="AMD", arch="Zen 3+", cores=8, threads=16, base=3.2, boost=4.7, l3=16, st=128, mt=175),
    dict(pat=r"RYZEN\s*9\s*6900HX", name="Ryzen 9 6900HX", vendor="AMD", arch="Zen 3+", cores=8, threads=16, base=3.3, boost=4.9, l3=16, st=132, mt=185),
    dict(pat=r"RYZEN\s*9\s*6900HS", name="Ryzen 9 6900HS", vendor="AMD", arch="Zen 3+", cores=8, threads=16, base=3.3, boost=4.9, l3=16, st=132, mt=185),
    dict(pat=r"RYZEN\s*5\s*6600H", name="Ryzen 5 6600H", vendor="AMD", arch="Zen 3+", cores=6, threads=12, base=3.3, boost=4.5, l3=16, st=124, mt=140),
    dict(pat=r"RYZEN\s*7\s*7735HS", name="Ryzen 7 7735HS", vendor="AMD", arch="Zen 3+", cores=8, threads=16, base=3.2, boost=4.75, l3=16, st=130, mt=175),
    dict(pat=r"RYZEN\s*7\s*7735H", name="Ryzen 7 7735H", vendor="AMD", arch="Zen 3+", cores=8, threads=16, base=3.2, boost=4.75, l3=16, st=130, mt=175),
    # AMD Ryzen 7000 / 8000 / 9000 (Zen 4 / Zen 5)
    dict(pat=r"RYZEN\s*5\s*7500F", name="Ryzen 5 7500F", vendor="AMD", arch="Zen 4", cores=6, threads=12, base=3.7, boost=5.0, l3=32, st=145, mt=150),
    dict(pat=r"RYZEN\s*5\s*7600X", name="Ryzen 5 7600X", vendor="AMD", arch="Zen 4", cores=6, threads=12, base=4.7, boost=5.3, l3=32, st=155, mt=162),
    dict(pat=r"RYZEN\s*5\s*7600", name="Ryzen 5 7600", vendor="AMD", arch="Zen 4", cores=6, threads=12, base=3.8, boost=5.1, l3=32, st=148, mt=155),
    dict(pat=r"RYZEN\s*7\s*7700X", name="Ryzen 7 7700X", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=4.5, boost=5.4, l3=32, st=160, mt=210),
    dict(pat=r"RYZEN\s*7\s*7700", name="Ryzen 7 7700", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=3.8, boost=5.3, l3=32, st=155, mt=200),
    dict(pat=r"RYZEN\s*7\s*7800X3D", name="Ryzen 7 7800X3D", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=4.2, boost=5.0, l3=96, st=150, mt=195),
    dict(pat=r"RYZEN\s*9\s*7900X3D", name="Ryzen 9 7900X3D", vendor="AMD", arch="Zen 4", cores=12, threads=24, base=4.4, boost=5.6, l3=128, st=160, mt=280),
    dict(pat=r"RYZEN\s*9\s*7900X", name="Ryzen 9 7900X", vendor="AMD", arch="Zen 4", cores=12, threads=24, base=4.7, boost=5.6, l3=64, st=165, mt=290),
    dict(pat=r"RYZEN\s*9\s*7900", name="Ryzen 9 7900", vendor="AMD", arch="Zen 4", cores=12, threads=24, base=3.7, boost=5.4, l3=64, st=158, mt=270),
    dict(pat=r"RYZEN\s*9\s*7950X3D", name="Ryzen 9 7950X3D", vendor="AMD", arch="Zen 4", cores=16, threads=32, base=4.2, boost=5.7, l3=128, st=165, mt=370),
    dict(pat=r"RYZEN\s*9\s*7950X", name="Ryzen 9 7950X", vendor="AMD", arch="Zen 4", cores=16, threads=32, base=4.5, boost=5.7, l3=64, st=170, mt=380),
    dict(pat=r"RYZEN\s*5\s*8500G", name="Ryzen 5 8500G", vendor="AMD", arch="Zen 4", cores=6, threads=12, base=3.5, boost=5.0, l3=16, st=140, mt=140),
    dict(pat=r"RYZEN\s*5\s*8600G", name="Ryzen 5 8600G", vendor="AMD", arch="Zen 4", cores=6, threads=12, base=4.3, boost=5.0, l3=16, st=148, mt=150),
    dict(pat=r"RYZEN\s*7\s*8700G", name="Ryzen 7 8700G", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=4.2, boost=5.1, l3=16, st=152, mt=195),
    dict(pat=r"RYZEN\s*7\s*8700F", name="Ryzen 7 8700F", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=4.1, boost=5.0, l3=16, st=150, mt=190),
    dict(pat=r"RYZEN\s*5\s*8400F", name="Ryzen 5 8400F", vendor="AMD", arch="Zen 4", cores=6, threads=12, base=4.2, boost=4.7, l3=16, st=140, mt=145),
    dict(pat=r"RYZEN\s*5\s*9600X3D", name="Ryzen 5 9600X3D", vendor="AMD", arch="Zen 5", cores=6, threads=12, base=3.8, boost=5.2, l3=96, st=165, mt=175),
    dict(pat=r"RYZEN\s*5\s*9600X", name="Ryzen 5 9600X", vendor="AMD", arch="Zen 5", cores=6, threads=12, base=3.9, boost=5.4, l3=32, st=168, mt=175),
    dict(pat=r"RYZEN\s*5\s*9600", name="Ryzen 5 9600", vendor="AMD", arch="Zen 5", cores=6, threads=12, base=3.8, boost=5.2, l3=32, st=165, mt=170),
    dict(pat=r"RYZEN\s*7\s*9700X", name="Ryzen 7 9700X", vendor="AMD", arch="Zen 5", cores=8, threads=16, base=3.8, boost=5.5, l3=32, st=172, mt=220),
    dict(pat=r"RYZEN\s*7\s*9700F", name="Ryzen 7 9700F", vendor="AMD", arch="Zen 5", cores=8, threads=16, base=3.8, boost=5.4, l3=32, st=170, mt=215),
    dict(pat=r"RYZEN\s*7\s*9800X3D", name="Ryzen 7 9800X3D", vendor="AMD", arch="Zen 5", cores=8, threads=16, base=4.7, boost=5.2, l3=96, st=175, mt=230),
    dict(pat=r"RYZEN\s*9\s*9900X3D", name="Ryzen 9 9900X3D", vendor="AMD", arch="Zen 5", cores=12, threads=24, base=4.4, boost=5.5, l3=128, st=172, mt=305),
    dict(pat=r"RYZEN\s*9\s*9900X", name="Ryzen 9 9900X", vendor="AMD", arch="Zen 5", cores=12, threads=24, base=4.4, boost=5.6, l3=64, st=175, mt=310),
    dict(pat=r"RYZEN\s*9\s*9950X3D", name="Ryzen 9 9950X3D", vendor="AMD", arch="Zen 5", cores=16, threads=32, base=4.3, boost=5.7, l3=128, st=178, mt=395),
    dict(pat=r"RYZEN\s*9\s*9950X", name="Ryzen 9 9950X", vendor="AMD", arch="Zen 5", cores=16, threads=32, base=4.3, boost=5.7, l3=64, st=180, mt=400),
    dict(pat=r"RYZEN\s*9\s*7940HS", name="Ryzen 9 7940HS", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=4.0, boost=5.2, l3=16, st=152, mt=205),
    dict(pat=r"RYZEN\s*7\s*7840HS", name="Ryzen 7 7840HS", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=3.8, boost=5.1, l3=16, st=150, mt=200),
    dict(pat=r"RYZEN\s*7\s*7840U", name="Ryzen 7 7840U", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=3.3, boost=5.1, l3=16, st=148, mt=190),
    dict(pat=r"RYZEN\s*5\s*7640HS", name="Ryzen 5 7640HS", vendor="AMD", arch="Zen 4", cores=6, threads=12, base=4.3, boost=5.0, l3=16, st=146, mt=150),
    dict(pat=r"RYZEN\s*9\s*7945HX3D", name="Ryzen 9 7945HX3D", vendor="AMD", arch="Zen 4", cores=16, threads=32, base=2.3, boost=5.4, l3=128, st=152, mt=360),
    dict(pat=r"RYZEN\s*9\s*7945HX", name="Ryzen 9 7945HX", vendor="AMD", arch="Zen 4", cores=16, threads=32, base=2.5, boost=5.4, l3=64, st=155, mt=350),
    dict(pat=r"RYZEN\s*7\s*7745HX", name="Ryzen 7 7745HX", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=3.6, boost=5.1, l3=32, st=150, mt=190),
    dict(pat=r"RYZEN\s*9\s*8945HS", name="Ryzen 9 8945HS", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=4.0, boost=5.2, l3=16, st=154, mt=210),
    dict(pat=r"RYZEN\s*7\s*8845HS", name="Ryzen 7 8845HS", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=3.8, boost=5.1, l3=16, st=152, mt=205),
    dict(pat=r"RYZEN\s*7\s*8840HS", name="Ryzen 7 8840HS", vendor="AMD", arch="Zen 4", cores=8, threads=16, base=3.3, boost=5.1, l3=16, st=150, mt=195),
    dict(pat=r"RYZEN\s*5\s*8645HS", name="Ryzen 5 8645HS", vendor="AMD", arch="Zen 4", cores=6, threads=12, base=4.3, boost=5.0, l3=16, st=148, mt=155),
    dict(pat=r"RYZEN\s*AI\s*9\s*HX\s*370", name="Ryzen AI 9 HX 370", vendor="AMD", arch="Zen 5", cores=12, threads=24, base=2.0, boost=5.1, l3=24, st=165, mt=260),
    dict(pat=r"RYZEN\s*AI\s*9\s*365", name="Ryzen AI 9 365", vendor="AMD", arch="Zen 5", cores=10, threads=20, base=2.0, boost=5.0, l3=24, st=160, mt=220),
    dict(pat=r"RYZEN\s*AI\s*7\s*350", name="Ryzen AI 7 350", vendor="AMD", arch="Zen 5", cores=8, threads=16, base=2.0, boost=5.0, l3=16, st=155, mt=180),
    dict(pat=r"RYZEN\s*AI\s*5\s*340", name="Ryzen AI 5 340", vendor="AMD", arch="Zen 5", cores=6, threads=12, base=2.0, boost=4.8, l3=16, st=150, mt=140),
    dict(pat=r"THREADRIPPER\s*7960X", name="Ryzen Threadripper 7960X", vendor="AMD", arch="Zen 4", cores=24, threads=48, base=4.2, boost=5.3, l3=128, st=160, mt=500),
    dict(pat=r"THREADRIPPER\s*7970X", name="Ryzen Threadripper 7970X", vendor="AMD", arch="Zen 4", cores=32, threads=64, base=4.0, boost=5.3, l3=128, st=162, mt=650),
    dict(pat=r"THREADRIPPER\s*7980X", name="Ryzen Threadripper 7980X", vendor="AMD", arch="Zen 4", cores=64, threads=128, base=3.2, boost=5.1, l3=256, st=165, mt=1100),
    dict(pat=r"THREADRIPPER\s*9960X", name="Ryzen Threadripper 9960X", vendor="AMD", arch="Zen 5", cores=24, threads=48, base=4.2, boost=5.4, l3=128, st=175, mt=560),
    dict(pat=r"THREADRIPPER\s*9970X", name="Ryzen Threadripper 9970X", vendor="AMD", arch="Zen 5", cores=32, threads=64, base=4.0, boost=5.4, l3=128, st=178, mt=720),
    dict(pat=r"THREADRIPPER\s*9980X", name="Ryzen Threadripper 9980X", vendor="AMD", arch="Zen 5", cores=64, threads=128, base=3.2, boost=5.4, l3=256, st=180, mt=1200),
    # AMD FX / Athlon
    dict(pat=r"FX-6300", name="FX-6300", vendor="AMD", arch="Piledriver", cores=6, threads=6, base=3.5, boost=4.1, l3=8, st=45, mt=55),
    dict(pat=r"FX-6350", name="FX-6350", vendor="AMD", arch="Piledriver", cores=6, threads=6, base=3.9, boost=4.2, l3=8, st=48, mt=58),
    dict(pat=r"FX-8320", name="FX-8320", vendor="AMD", arch="Piledriver", cores=8, threads=8, base=3.5, boost=4.0, l3=8, st=50, mt=68),
    dict(pat=r"FX-8350", name="FX-8350", vendor="AMD", arch="Piledriver", cores=8, threads=8, base=4.0, boost=4.2, l3=8, st=52, mt=72),
    dict(pat=r"FX-8370", name="FX-8370", vendor="AMD", arch="Piledriver", cores=8, threads=8, base=4.0, boost=4.3, l3=8, st=54, mt=75),
    dict(pat=r"FX-9590", name="FX-9590", vendor="AMD", arch="Piledriver", cores=8, threads=8, base=4.7, boost=5.0, l3=8, st=56, mt=80),
    dict(pat=r"ATHLON\s*200GE", name="Athlon 200GE", vendor="AMD", arch="Zen", cores=2, threads=4, base=3.2, boost=3.2, l3=4, st=55, mt=35),
    dict(pat=r"ATHLON\s*240GE", name="Athlon 240GE", vendor="AMD", arch="Zen", cores=2, threads=4, base=3.5, boost=3.5, l3=4, st=58, mt=36),
    dict(pat=r"ATHLON\s*3000G", name="Athlon 3000G", vendor="AMD", arch="Zen", cores=2, threads=4, base=3.5, boost=3.5, l3=4, st=60, mt=38),
    dict(pat=r"ATHLON\s*X4\s*860K", name="Athlon X4 860K", vendor="AMD", arch="Steamroller", cores=4, threads=4, base=3.7, boost=4.0, l3=4, st=48, mt=42),
    dict(pat=r"A10-9700", name="A10-9700", vendor="AMD", arch="Excavator", cores=4, threads=4, base=3.5, boost=3.8, l3=2, st=46, mt=40),
    dict(pat=r"A8-9600", name="A8-9600", vendor="AMD", arch="Excavator", cores=4, threads=4, base=3.1, boost=3.4, l3=2, st=42, mt=36),
    # Intel Core 2nd-14th gen + Ultra
    dict(pat=r"I3-2100", name="Core i3-2100", vendor="Intel", arch="Sandy Bridge", cores=2, threads=4, base=3.1, boost=3.1, l3=3, st=58, mt=34),
    dict(pat=r"I5-2500K", name="Core i5-2500K", vendor="Intel", arch="Sandy Bridge", cores=4, threads=4, base=3.3, boost=3.7, l3=6, st=62, mt=48),
    dict(pat=r"I7-2600K", name="Core i7-2600K", vendor="Intel", arch="Sandy Bridge", cores=4, threads=8, base=3.4, boost=3.8, l3=8, st=66, mt=62),
    dict(pat=r"I7-2700K", name="Core i7-2700K", vendor="Intel", arch="Sandy Bridge", cores=4, threads=8, base=3.5, boost=3.9, l3=8, st=68, mt=64),
    dict(pat=r"I5-3470", name="Core i5-3470", vendor="Intel", arch="Ivy Bridge", cores=4, threads=4, base=3.2, boost=3.6, l3=6, st=66, mt=50),
    dict(pat=r"I7-3770K", name="Core i7-3770K", vendor="Intel", arch="Ivy Bridge", cores=4, threads=8, base=3.5, boost=3.9, l3=8, st=70, mt=66),
    dict(pat=r"I5-4460", name="Core i5-4460", vendor="Intel", arch="Haswell", cores=4, threads=4, base=3.2, boost=3.4, l3=6, st=68, mt=52),
    dict(pat=r"I5-4590", name="Core i5-4590", vendor="Intel", arch="Haswell", cores=4, threads=4, base=3.3, boost=3.7, l3=6, st=70, mt=54),
    dict(pat=r"I7-4770K", name="Core i7-4770K", vendor="Intel", arch="Haswell", cores=4, threads=8, base=3.5, boost=3.9, l3=8, st=76, mt=72),
    dict(pat=r"I7-4790K", name="Core i7-4790K", vendor="Intel", arch="Haswell", cores=4, threads=8, base=4.0, boost=4.4, l3=8, st=82, mt=78),
    dict(pat=r"I5-6500", name="Core i5-6500", vendor="Intel", arch="Skylake", cores=4, threads=4, base=3.2, boost=3.6, l3=6, st=76, mt=58),
    dict(pat=r"I5-6600K", name="Core i5-6600K", vendor="Intel", arch="Skylake", cores=4, threads=4, base=3.5, boost=3.9, l3=6, st=80, mt=62),
    dict(pat=r"I7-6700K", name="Core i7-6700K", vendor="Intel", arch="Skylake", cores=4, threads=8, base=4.0, boost=4.2, l3=8, st=84, mt=80),
    dict(pat=r"I5-7500", name="Core i5-7500", vendor="Intel", arch="Kaby Lake", cores=4, threads=4, base=3.4, boost=3.8, l3=6, st=80, mt=62),
    dict(pat=r"I5-7600K", name="Core i5-7600K", vendor="Intel", arch="Kaby Lake", cores=4, threads=4, base=3.8, boost=4.2, l3=6, st=86, mt=66),
    dict(pat=r"I7-7700K", name="Core i7-7700K", vendor="Intel", arch="Kaby Lake", cores=4, threads=8, base=4.2, boost=4.5, l3=8, st=90, mt=86),
    dict(pat=r"I3-8100", name="Core i3-8100", vendor="Intel", arch="Coffee Lake", cores=4, threads=4, base=3.6, boost=3.6, l3=6, st=86, mt=66),
    dict(pat=r"I5-8400", name="Core i5-8400", vendor="Intel", arch="Coffee Lake", cores=6, threads=6, base=2.8, boost=4.0, l3=9, st=92, mt=100),
    dict(pat=r"I5-8500", name="Core i5-8500", vendor="Intel", arch="Coffee Lake", cores=6, threads=6, base=3.0, boost=4.1, l3=9, st=94, mt=102),
    dict(pat=r"I5-8600K", name="Core i5-8600K", vendor="Intel", arch="Coffee Lake", cores=6, threads=6, base=3.6, boost=4.3, l3=9, st=98, mt=108),
    dict(pat=r"I7-8700K", name="Core i7-8700K", vendor="Intel", arch="Coffee Lake", cores=6, threads=12, base=3.7, boost=4.7, l3=12, st=100, mt=125),
    dict(pat=r"I7-8700", name="Core i7-8700", vendor="Intel", arch="Coffee Lake", cores=6, threads=12, base=3.2, boost=4.6, l3=12, st=98, mt=122),
    dict(pat=r"I5-9400F", name="Core i5-9400F", vendor="Intel", arch="Coffee Lake", cores=6, threads=6, base=2.9, boost=4.1, l3=9, st=94, mt=102),
    dict(pat=r"I5-9600K", name="Core i5-9600K", vendor="Intel", arch="Coffee Lake", cores=6, threads=6, base=3.7, boost=4.6, l3=9, st=102, mt=112),
    dict(pat=r"I7-9700K", name="Core i7-9700K", vendor="Intel", arch="Coffee Lake", cores=8, threads=8, base=3.6, boost=4.9, l3=12, st=106, mt=135),
    dict(pat=r"I9-9900KS", name="Core i9-9900KS", vendor="Intel", arch="Coffee Lake", cores=8, threads=16, base=4.0, boost=5.0, l3=16, st=114, mt=168),
    dict(pat=r"I9-9900K", name="Core i9-9900K", vendor="Intel", arch="Coffee Lake", cores=8, threads=16, base=3.6, boost=5.0, l3=16, st=112, mt=165),
    dict(pat=r"I3-10100", name="Core i3-10100", vendor="Intel", arch="Comet Lake", cores=4, threads=8, base=3.6, boost=4.3, l3=6, st=100, mt=82),
    dict(pat=r"I5-10400F", name="Core i5-10400F", vendor="Intel", arch="Comet Lake", cores=6, threads=12, base=2.9, boost=4.3, l3=12, st=100, mt=115),
    dict(pat=r"I5-10400", name="Core i5-10400", vendor="Intel", arch="Comet Lake", cores=6, threads=12, base=2.9, boost=4.3, l3=12, st=100, mt=115),
    dict(pat=r"I5-10600K", name="Core i5-10600K", vendor="Intel", arch="Comet Lake", cores=6, threads=12, base=4.1, boost=4.8, l3=12, st=110, mt=128),
    dict(pat=r"I7-10700K", name="Core i7-10700K", vendor="Intel", arch="Comet Lake", cores=8, threads=16, base=3.8, boost=5.1, l3=16, st=115, mt=170),
    dict(pat=r"I7-10700", name="Core i7-10700", vendor="Intel", arch="Comet Lake", cores=8, threads=16, base=2.9, boost=4.8, l3=16, st=110, mt=160),
    dict(pat=r"I9-10850K", name="Core i9-10850K", vendor="Intel", arch="Comet Lake", cores=10, threads=20, base=3.6, boost=5.2, l3=20, st=116, mt=195),
    dict(pat=r"I9-10900K", name="Core i9-10900K", vendor="Intel", arch="Comet Lake", cores=10, threads=20, base=3.7, boost=5.3, l3=20, st=118, mt=205),
    dict(pat=r"I5-11400F", name="Core i5-11400F", vendor="Intel", arch="Rocket Lake", cores=6, threads=12, base=2.6, boost=4.4, l3=12, st=108, mt=125),
    dict(pat=r"I5-11400", name="Core i5-11400", vendor="Intel", arch="Rocket Lake", cores=6, threads=12, base=2.6, boost=4.4, l3=12, st=108, mt=125),
    dict(pat=r"I5-11600K", name="Core i5-11600K", vendor="Intel", arch="Rocket Lake", cores=6, threads=12, base=3.9, boost=4.9, l3=12, st=118, mt=135),
    dict(pat=r"I7-11700K", name="Core i7-11700K", vendor="Intel", arch="Rocket Lake", cores=8, threads=16, base=3.6, boost=5.0, l3=16, st=120, mt=175),
    dict(pat=r"I9-11900K", name="Core i9-11900K", vendor="Intel", arch="Rocket Lake", cores=8, threads=16, base=3.5, boost=5.3, l3=16, st=125, mt=180),
    dict(pat=r"I3-12100F", name="Core i3-12100F", vendor="Intel", arch="Alder Lake", cores=4, threads=8, base=3.3, boost=4.3, l3=12, st=120, mt=100),
    dict(pat=r"I3-12100", name="Core i3-12100", vendor="Intel", arch="Alder Lake", cores=4, threads=8, base=3.3, boost=4.3, l3=12, st=120, mt=100),
    dict(pat=r"I5-12400F", name="Core i5-12400F", vendor="Intel", arch="Alder Lake", cores=6, threads=12, base=2.5, boost=4.4, l3=18, st=128, mt=140),
    dict(pat=r"I5-12400", name="Core i5-12400", vendor="Intel", arch="Alder Lake", cores=6, threads=12, base=2.5, boost=4.4, l3=18, st=128, mt=140),
    dict(pat=r"I5-12500", name="Core i5-12500", vendor="Intel", arch="Alder Lake", cores=6, threads=12, base=3.0, boost=4.6, l3=18, st=132, mt=148),
    dict(pat=r"I5-12600KF", name="Core i5-12600KF", vendor="Intel", arch="Alder Lake", cores=10, threads=16, base=3.7, boost=4.9, l3=20, st=138, mt=185),
    dict(pat=r"I5-12600K", name="Core i5-12600K", vendor="Intel", arch="Alder Lake", cores=10, threads=16, base=3.7, boost=4.9, l3=20, st=138, mt=185),
    dict(pat=r"I7-12700KF", name="Core i7-12700KF", vendor="Intel", arch="Alder Lake", cores=12, threads=20, base=3.6, boost=5.0, l3=25, st=142, mt=230),
    dict(pat=r"I7-12700K", name="Core i7-12700K", vendor="Intel", arch="Alder Lake", cores=12, threads=20, base=3.6, boost=5.0, l3=25, st=142, mt=230),
    dict(pat=r"I7-12700", name="Core i7-12700", vendor="Intel", arch="Alder Lake", cores=12, threads=20, base=2.1, boost=4.9, l3=25, st=140, mt=220),
    dict(pat=r"I9-12900KS", name="Core i9-12900KS", vendor="Intel", arch="Alder Lake", cores=16, threads=24, base=3.4, boost=5.5, l3=30, st=150, mt=285),
    dict(pat=r"I9-12900K", name="Core i9-12900K", vendor="Intel", arch="Alder Lake", cores=16, threads=24, base=3.2, boost=5.2, l3=30, st=148, mt=280),
    dict(pat=r"I5-13400F", name="Core i5-13400F", vendor="Intel", arch="Raptor Lake", cores=10, threads=16, base=2.5, boost=4.6, l3=20, st=138, mt=185),
    dict(pat=r"I5-13400", name="Core i5-13400", vendor="Intel", arch="Raptor Lake", cores=10, threads=16, base=2.5, boost=4.6, l3=20, st=138, mt=185),
    dict(pat=r"I5-13500", name="Core i5-13500", vendor="Intel", arch="Raptor Lake", cores=14, threads=20, base=2.5, boost=4.8, l3=24, st=142, mt=215),
    dict(pat=r"I5-13600KF", name="Core i5-13600KF", vendor="Intel", arch="Raptor Lake", cores=14, threads=20, base=3.5, boost=5.1, l3=24, st=150, mt=250),
    dict(pat=r"I5-13600K", name="Core i5-13600K", vendor="Intel", arch="Raptor Lake", cores=14, threads=20, base=3.5, boost=5.1, l3=24, st=150, mt=250),
    dict(pat=r"I7-13700KF", name="Core i7-13700KF", vendor="Intel", arch="Raptor Lake", cores=16, threads=24, base=3.4, boost=5.4, l3=30, st=155, mt=310),
    dict(pat=r"I7-13700K", name="Core i7-13700K", vendor="Intel", arch="Raptor Lake", cores=16, threads=24, base=3.4, boost=5.4, l3=30, st=155, mt=310),
    dict(pat=r"I7-13700", name="Core i7-13700", vendor="Intel", arch="Raptor Lake", cores=16, threads=24, base=2.1, boost=5.2, l3=30, st=152, mt=300),
    dict(pat=r"I9-13900KS", name="Core i9-13900KS", vendor="Intel", arch="Raptor Lake", cores=24, threads=32, base=3.2, boost=6.0, l3=36, st=165, mt=430),
    dict(pat=r"I9-13900KF", name="Core i9-13900KF", vendor="Intel", arch="Raptor Lake", cores=24, threads=32, base=3.0, boost=5.8, l3=36, st=162, mt=420),
    dict(pat=r"I9-13900K", name="Core i9-13900K", vendor="Intel", arch="Raptor Lake", cores=24, threads=32, base=3.0, boost=5.8, l3=36, st=162, mt=420),
    dict(pat=r"I5-14400F", name="Core i5-14400F", vendor="Intel", arch="Raptor Lake", cores=10, threads=16, base=2.5, boost=4.7, l3=20, st=140, mt=190),
    dict(pat=r"I5-14400", name="Core i5-14400", vendor="Intel", arch="Raptor Lake", cores=10, threads=16, base=2.5, boost=4.7, l3=20, st=140, mt=190),
    dict(pat=r"I5-14500", name="Core i5-14500", vendor="Intel", arch="Raptor Lake", cores=14, threads=20, base=2.6, boost=5.0, l3=24, st=145, mt=220),
    dict(pat=r"I5-14600KF", name="Core i5-14600KF", vendor="Intel", arch="Raptor Lake", cores=14, threads=20, base=3.5, boost=5.3, l3=24, st=152, mt=255),
    dict(pat=r"I5-14600K", name="Core i5-14600K", vendor="Intel", arch="Raptor Lake", cores=14, threads=20, base=3.5, boost=5.3, l3=24, st=152, mt=255),
    dict(pat=r"I7-14700KF", name="Core i7-14700KF", vendor="Intel", arch="Raptor Lake", cores=20, threads=28, base=3.4, boost=5.6, l3=33, st=158, mt=360),
    dict(pat=r"I7-14700K", name="Core i7-14700K", vendor="Intel", arch="Raptor Lake", cores=20, threads=28, base=3.4, boost=5.6, l3=33, st=158, mt=360),
    dict(pat=r"I7-14700", name="Core i7-14700", vendor="Intel", arch="Raptor Lake", cores=20, threads=28, base=2.1, boost=5.4, l3=33, st=155, mt=345),
    dict(pat=r"I9-14900KF", name="Core i9-14900KF", vendor="Intel", arch="Raptor Lake", cores=24, threads=32, base=3.2, boost=6.0, l3=36, st=168, mt=440),
    dict(pat=r"I9-14900K", name="Core i9-14900K", vendor="Intel", arch="Raptor Lake", cores=24, threads=32, base=3.2, boost=6.0, l3=36, st=168, mt=440),
    dict(pat=r"CORE\s*ULTRA\s*5\s*225", name="Core Ultra 5 225", vendor="Intel", arch="Arrow Lake", cores=10, threads=10, base=3.3, boost=4.9, l3=20, st=152, mt=170),
    dict(pat=r"CORE\s*ULTRA\s*5\s*245KF", name="Core Ultra 5 245KF", vendor="Intel", arch="Arrow Lake", cores=14, threads=14, base=4.2, boost=5.2, l3=24, st=160, mt=250),
    dict(pat=r"CORE\s*ULTRA\s*5\s*245K", name="Core Ultra 5 245K", vendor="Intel", arch="Arrow Lake", cores=14, threads=14, base=4.2, boost=5.2, l3=24, st=160, mt=250),
    dict(pat=r"CORE\s*ULTRA\s*7\s*265KF", name="Core Ultra 7 265KF", vendor="Intel", arch="Arrow Lake", cores=20, threads=20, base=3.9, boost=5.5, l3=30, st=165, mt=330),
    dict(pat=r"CORE\s*ULTRA\s*7\s*265K", name="Core Ultra 7 265K", vendor="Intel", arch="Arrow Lake", cores=20, threads=20, base=3.9, boost=5.5, l3=30, st=165, mt=330),
    dict(pat=r"CORE\s*ULTRA\s*9\s*285K", name="Core Ultra 9 285K", vendor="Intel", arch="Arrow Lake", cores=24, threads=24, base=3.7, boost=5.7, l3=36, st=170, mt=380),
    dict(pat=r"CORE\s*ULTRA\s*5\s*125H", name="Core Ultra 5 125H", vendor="Intel", arch="Meteor Lake", cores=14, threads=18, base=3.6, boost=4.5, l3=18, st=135, mt=180),
    dict(pat=r"CORE\s*ULTRA\s*7\s*155H", name="Core Ultra 7 155H", vendor="Intel", arch="Meteor Lake", cores=16, threads=22, base=3.8, boost=4.8, l3=24, st=140, mt=210),
    dict(pat=r"CORE\s*ULTRA\s*9\s*185H", name="Core Ultra 9 185H", vendor="Intel", arch="Meteor Lake", cores=16, threads=22, base=3.8, boost=5.1, l3=24, st=145, mt=220),
    dict(pat=r"CORE\s*ULTRA\s*7\s*258V", name="Core Ultra 7 258V", vendor="Intel", arch="Lunar Lake", cores=8, threads=8, base=2.2, boost=4.8, l3=12, st=140, mt=130),
    dict(pat=r"CORE\s*ULTRA\s*9\s*288V", name="Core Ultra 9 288V", vendor="Intel", arch="Lunar Lake", cores=8, threads=8, base=3.3, boost=5.1, l3=12, st=145, mt=135),
    dict(pat=r"I5-1135G7", name="Core i5-1135G7", vendor="Intel", arch="Tiger Lake", cores=4, threads=8, base=2.4, boost=4.2, l3=8, st=100, mt=85),
    dict(pat=r"I7-1165G7", name="Core i7-1165G7", vendor="Intel", arch="Tiger Lake", cores=4, threads=8, base=2.8, boost=4.7, l3=12, st=105, mt=95),
    dict(pat=r"I7-11800H", name="Core i7-11800H", vendor="Intel", arch="Tiger Lake", cores=8, threads=16, base=2.3, boost=4.6, l3=24, st=115, mt=150),
    dict(pat=r"I5-1235U", name="Core i5-1235U", vendor="Intel", arch="Alder Lake", cores=10, threads=12, base=1.3, boost=4.4, l3=12, st=115, mt=95),
    dict(pat=r"I7-1255U", name="Core i7-1255U", vendor="Intel", arch="Alder Lake", cores=10, threads=12, base=1.7, boost=4.7, l3=12, st=120, mt=105),
    dict(pat=r"I7-12700H", name="Core i7-12700H", vendor="Intel", arch="Alder Lake", cores=14, threads=20, base=2.3, boost=4.7, l3=24, st=140, mt=220),
    dict(pat=r"I9-12900H", name="Core i9-12900H", vendor="Intel", arch="Alder Lake", cores=14, threads=20, base=2.5, boost=5.0, l3=24, st=145, mt=230),
    dict(pat=r"I5-13500H", name="Core i5-13500H", vendor="Intel", arch="Raptor Lake", cores=12, threads=16, base=2.6, boost=4.7, l3=18, st=140, mt=190),
    dict(pat=r"I7-13700H", name="Core i7-13700H", vendor="Intel", arch="Raptor Lake", cores=14, threads=20, base=2.4, boost=5.0, l3=24, st=148, mt=230),
    dict(pat=r"I9-13900HX", name="Core i9-13900HX", vendor="Intel", arch="Raptor Lake", cores=24, threads=32, base=2.2, boost=5.4, l3=36, st=160, mt=380),
    dict(pat=r"I7-13620H", name="Core i7-13620H", vendor="Intel", arch="Raptor Lake", cores=10, threads=16, base=2.4, boost=4.9, l3=24, st=142, mt=195),
    dict(pat=r"I5-12450H", name="Core i5-12450H", vendor="Intel", arch="Alder Lake", cores=8, threads=12, base=2.0, boost=4.4, l3=12, st=128, mt=150),
    dict(pat=r"I5-1035G1", name="Core i5-1035G1", vendor="Intel", arch="Ice Lake", cores=4, threads=8, base=1.0, boost=3.6, l3=6, st=90, mt=70),
    dict(pat=r"I7-1065G7", name="Core i7-1065G7", vendor="Intel", arch="Ice Lake", cores=4, threads=8, base=1.3, boost=3.9, l3=8, st=95, mt=80),
    dict(pat=r"PENTIUM\s*G4560", name="Pentium G4560", vendor="Intel", arch="Kaby Lake", cores=2, threads=4, base=3.5, boost=3.5, l3=3, st=70, mt=42),
    dict(pat=r"CELERON\s*N4020", name="Celeron N4020", vendor="Intel", arch="Gemini Lake", cores=2, threads=2, base=1.1, boost=2.8, l3=4, st=30, mt=18),
    dict(pat=r"N100", name="Intel N100", vendor="Intel", arch="Alder Lake-N", cores=4, threads=4, base=0.8, boost=3.4, l3=6, st=70, mt=55),
    dict(pat=r"N305", name="Intel N305", vendor="Intel", arch="Alder Lake-N", cores=8, threads=8, base=1.8, boost=3.8, l3=6, st=75, mt=90),
]

# ---------------------------------------------------------------------------
# Graphics settings model (from crates/pengvin-game/src/graphics_settings.rs):
# preset values for Series S / Series X / PS5 / PS5 Pro and per-level GPU cost.
# ---------------------------------------------------------------------------
PRESETS = ["series_s", "series_x", "ps5", "ps5_pro"]
PRESET_NAMES = {"series_s": "Series S", "series_x": "Series X", "ps5": "PS5", "ps5_pro": "PS5 Pro"}
# Cost of the UN-OVERRIDDEN console preset keys (volumetrics, water, mirror, tree, ssro, pools).
# The 13 GRAPHICS_KEYS are scored separately by tier_values so nothing is double-counted.
PRESET_COST = {"series_s": 1.0, "series_x": 1.06, "ps5": 1.10, "ps5_pro": 1.18}
PRESET_CPU_COST = {"series_s": 1.0, "series_x": 1.04, "ps5": 1.06, "ps5_pro": 1.10}

# The 13 graphics keys the config overrides (the same keys the launcher's Graphics page edits).
GRAPHICS_KEYS = [
    "ambient_lighting_quality", "sun_shadow_quality", "global_illumination_quality", "hair_quality",
    "lighting_quality", "local_shadow_quality", "particle_quality", "reflection_quality", "tessellation",
    "decal_quality", "decoration_resolution_shift", "texture_quality", "bvh_quality",
]

# Preset values for the 13 keys: [Series S, Series X, PS5, PS5 Pro]
PRESET_VALUES = {
    "ambient_lighting_quality": ["medium", "medium", "medium", "medium"],
    "sun_shadow_quality": ["medium", "medium", "medium", "low"],
    "global_illumination_quality": ["medium", "medium", "medium", "high"],
    "hair_quality": ["medium", "high", "high", "high"],
    "lighting_quality": ["medium", "medium", "medium", "medium"],
    "local_shadow_quality": ["low", "high", "high", "low"],
    "particle_quality": ["medium", "medium", "medium", "medium"],
    "reflection_quality": ["low", "low", "low", "low"],
    "tessellation": ["low", "high", "high", "high"],
    "decal_quality": ["high", "high", "high", "high"],
    "decoration_resolution_shift": [1, 0, 0, 0],
    "texture_quality": ["medium", "high", "high", "high"],
    "bvh_quality": ["low", "high", "high", "ultra"],
}

# GPU cost multipliers per level (relative to the reference profile's levels).
# texture_quality & decal_quality are VRAM-limited, nearly free in ALU once resident.
LEVEL_COST = {
    "ambient_lighting_quality": {"low": 0.94, "medium": 1.0, "high": 1.07, "ultra": 1.14},
    "sun_shadow_quality": {"low": 0.96, "medium": 1.0, "high": 1.08, "ultra": 1.16},
    "global_illumination_quality": {"low": 0.91, "medium": 1.0, "high": 1.10, "ultra": 1.22},
    "hair_quality": {"low": 0.97, "medium": 1.0, "high": 1.04, "ultra": 1.09},
    "lighting_quality": {"low": 0.94, "medium": 1.0, "high": 1.07, "ultra": 1.15},
    "local_shadow_quality": {"low": 0.96, "medium": 1.0, "high": 1.06, "ultra": 1.12},
    "particle_quality": {"low": 0.97, "medium": 1.0, "high": 1.04, "ultra": 1.09},
    "reflection_quality": {"low": 0.95, "medium": 1.0, "high": 1.08, "ultra": 1.16},
    "tessellation": {"low": 0.97, "medium": 1.0, "high": 1.05, "ultra": 1.11},
    "decal_quality": {"low": 0.995, "medium": 1.0, "high": 1.005, "ultra": 1.015},
    "decoration_resolution_shift": {0: 1.0, 1: 0.96, 2: 0.92, 3: 0.88},
    "texture_quality": {"low": 0.995, "medium": 1.0, "high": 1.005, "ultra": 1.015},
    "bvh_quality": {"low": 1.0, "medium": 1.06, "high": 1.13, "ultra": 1.22},
}

# The reference profile: the user's current config (Series S + these 13 overrides).
REFERENCE_TIER = {
    "ambient_lighting_quality": "medium", "sun_shadow_quality": "low", "global_illumination_quality": "medium",
    "hair_quality": "medium", "lighting_quality": "medium", "local_shadow_quality": "low",
    "particle_quality": "low", "reflection_quality": "medium", "tessellation": "low",
    "decal_quality": "medium", "decoration_resolution_shift": 0, "texture_quality": "medium", "bvh_quality": "low",
}

TIERS = {
    "low": {k: ("low" if k != "decoration_resolution_shift" else 0) for k in GRAPHICS_KEYS},
    "balanced": dict(REFERENCE_TIER),
    "medium": {k: ("medium" if k != "decoration_resolution_shift" else 0) for k in GRAPHICS_KEYS},
    "high": {k: ("high" if k != "decoration_resolution_shift" else 0) for k in GRAPHICS_KEYS},
    "ultra": {k: ("ultra" if k != "decoration_resolution_shift" else 0) for k in GRAPHICS_KEYS},
}
TIER_NAMES = {"low": "Low", "balanced": "Balanced (reference)", "medium": "Medium", "high": "High", "ultra": "Ultra"}
TIER_QUALITY = {"low": 0, "balanced": 10, "medium": 16, "high": 24, "ultra": 32}

UPSCALE_PIXELS = {"performance": 0.25, "balanced": 0.346, "quality": 0.444, "native": 1.0}
UPSCALE_QUALITY = {"performance": 0, "balanced": 10, "quality": 18, "native": 24}
FG_MULT = {0: 1.0, 2: 1.92}  # Real active FG ratio ~1.997x minus ~4% FG GPU/CPU overhead
FG_QUALITY = {0: 0, 2: 2}    # Modest bonus only when base FPS is healthy (penalized when base FPS < 40)


def _tier_cost(tier: dict) -> float:
    prod = 1.0
    for key in GRAPHICS_KEYS:
        prod *= LEVEL_COST[key][tier[key]]
    return prod


REF_TIER_COST = _tier_cost(REFERENCE_TIER)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _read(path: str, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return default


def _read_int(path: str, default: int = 0) -> int:
    try:
        return int(Path(path).read_text().strip())
    except (OSError, ValueError):
        return default


def _run(cmd: list[str], timeout: float = 8.0) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _norm_gpu_name(raw: str) -> tuple[str, str]:
    """Returns (normalized name, RADV codename)."""
    codename = ""
    m = re.search(r"\(RADV\s+([^)]+)\)", raw, re.I)
    if m:
        codename = m.group(1).strip().upper()
    name = re.sub(r"\(RADV[^)]*\)", "", raw, flags=re.I)
    name = re.sub(r"\(RADIX[^)]*\)|\(AMD[^)]*\)", "", name, flags=re.I)
    name = name.upper()
    name = re.sub(r"\bAMD\b|\bATI\b|\bRADEON\b|\bGRAPHICS\b|\(TM\)|\(R\)", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name, codename


def match_gpu(raw_name: str, vram_gb: float = 0.0, pci_id: str = "") -> dict | None:
    name, codename = _norm_gpu_name(raw_name)
    hay = (name + " " + codename).strip()
    if not hay:
        return None
    candidates: list[dict] = []
    for entry in AMD_GPUS:
        if re.search(entry["pat"], hay):
            candidates.append(entry)
    if not candidates:
        return None
    if len(candidates) > 1 and vram_gb > 0:
        # Disambiguate VRAM variants (e.g. RX 9060 XT 8GB vs 16GB, RX 580 4GB vs 8GB).
        def dist(e: dict) -> float:
            ev = e["vram"] if e["vram"] > 0 else vram_gb
            return abs(ev - vram_gb)
        candidates.sort(key=dist)
    else:
        candidates.sort(key=lambda e: len(e["pat"]), reverse=True)
    return candidates[0]


def _norm_cpu_name(raw: str) -> str:
    s = raw.upper()
    s = re.sub(r"\(R\)|\(TM\)|\(C\)", " ", s)
    s = re.sub(r"\b\d+(ST|ND|RD|TH)\s+GEN\b", " ", s)
    s = re.sub(r"\bINTEL\b|\bAMD\b|\bCORE\b|\bPROCESSOR\b|\bCPU\b", " ", s)
    s = re.sub(r"\bWITH\s+RADEON\s+GRAPHICS\b|\bRADEON\s+GRAPHICS\b", " ", s)
    s = re.sub(r"@\s*[0-9.]+\s*GHZ", " ", s)
    s = re.sub(r"\bRAVEN\s+RIDGE\b|\bPICASSO\b|\bRENOIR\b|\bCEZANNE\b|\bVERMEER\b|\bRAPHAEL\b|\bGRANITE\s+RIDGE\b|\bPHOENIX\b|\bSTRIX\s+POINT\b|\bREMBRANDT\b|\bLUCIENNE\b|\bMATISSE\b|\bSUMMIT\s+RIDGE\b|\bPINNACLE\s+RIDGE\b|\bBARCELO\b|\bMILLAN\b", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def match_cpu(raw_name: str) -> dict | None:
    norm = _norm_cpu_name(raw_name)
    if not norm:
        return None
    best = None
    for entry in CPUS:
        if re.search(entry["pat"], norm):
            if best is None or len(entry["pat"]) > len(best["pat"]):
                best = entry
    return best


# ---------------------------------------------------------------------------
# Benchmarks
# ---------------------------------------------------------------------------
def _bench_loop(n: int) -> int:
    x = 123456789
    acc = 0
    for _ in range(n):
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF
        acc ^= (x >> 7) & 0xFFFF
    return acc


def bench_cpu_st(n: int = 3_000_000, runs: int = 2) -> float:
    best = 1e9
    for _ in range(runs):
        t0 = time.perf_counter()
        _bench_loop(n)
        best = min(best, time.perf_counter() - t0)
    return n / best / 1e6


def bench_cpu_mt(threads: int, n: int = 3_000_000, runs: int = 2) -> float:
    import multiprocessing as mp

    threads = max(1, threads)
    best = 1e9
    ctx = mp.get_context("fork") if "fork" in mp.get_all_start_methods() else mp.get_context()
    for _ in range(runs):
        t0 = time.perf_counter()
        with ctx.Pool(threads) as pool:
            pool.map(_bench_loop, [n] * threads)
        best = min(best, time.perf_counter() - t0)
    return threads * n / best / 1e6


def bench_memory(size_mb: int = 128, iters: int = 4) -> float:
    src = bytearray(size_mb * 1024 * 1024)
    dst = bytearray(size_mb * 1024 * 1024)
    src[0] = 1
    best = 1e9
    for _ in range(iters):
        t0 = time.perf_counter()
        dst[:] = src
        best = min(best, time.perf_counter() - t0)
    return 2 * size_mb * 1024 * 1024 / best / 1e9


# ---------------------------------------------------------------------------
# Hardware scanners
# ---------------------------------------------------------------------------
def _cpu_arch(vendor: str, family: int, model: int) -> str:
    if vendor == "AMD":
        if family == 0x17:
            if model in (0x01, 0x11, 0x18):
                return "Zen 1" if model != 0x18 else "Zen+"
            if model in (0x08, 0x18):
                return "Zen+"
            return "Zen 2"
        if family == 0x19:
            if model in (0x00, 0x01, 0x21, 0x50, 0x51):
                return "Zen 3"
            return "Zen 4"
        if family == 0x1A:
            return "Zen 5"
        if family == 0x15:
            return "Excavator/Bulldozer"
        if family == 0x16:
            return "Jaguar"
        return f"family {family:#x}"
    if vendor == "Intel":
        if family == 6:
            if model in (0x2A, 0x2D, 0x3A, 0x3D):
                return "Sandy Bridge"
            if model in (0x3A, 0x3E):
                return "Ivy Bridge"
            if model in (0x3C, 0x3F, 0x45, 0x46):
                return "Haswell"
            if model in (0x3D, 0x47, 0x4F, 0x56):
                return "Broadwell"
            if model in (0x4E, 0x5E):
                return "Skylake"
            if model in (0x8E, 0x9E):
                return "Kaby/Coffee Lake"
            if model in (0xA5, 0xA6):
                return "Comet Lake"
            if model in (0x8C, 0x8D):
                return "Ice/Tiger Lake"
            if model in (0x7D, 0x7E):
                return "Ice Lake"
            if model in (0x97, 0x9A, 0xB7, 0xBA):
                return "Alder/Raptor Lake"
            if model in (0xAA, 0xAC):
                return "Meteor Lake"
            if model in (0xC5, 0xC6):
                return "Arrow Lake"
            if model in (0xBD, 0xBF):
                return "Lunar Lake"
            return "Core"
        return f"family {family:#x}"
    return "unknown"


def scan_cpu(progress=None) -> dict:
    def say(msg: str) -> None:
        if progress:
            progress(msg)

    say("CPU: чтение /proc/cpuinfo и /sys…")
    info = _read("/proc/cpuinfo")
    model_name = ""
    vendor_id = ""
    family = model = stepping = 0
    flags: list[str] = []
    for line in info.splitlines():
        if line.startswith("model name") and not model_name:
            model_name = line.split(":", 1)[1].strip()
        elif line.startswith("vendor_id") and not vendor_id:
            vendor_id = line.split(":", 1)[1].strip()
        elif line.startswith("cpu family") and not family:
            try:
                family = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("model") and not line.startswith("model name") and not model:
            try:
                model = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("stepping") and not stepping:
            try:
                stepping = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("flags") and not flags:
            flags = line.split(":", 1)[1].split()

    vendor = "AMD" if "AMD" in vendor_id or "AMD" in model_name.upper() else ("Intel" if "INTEL" in vendor_id.upper() or "INTEL" in model_name.upper() else vendor_id or "unknown")

    online = _read("/sys/devices/system/cpu/online", "0")
    threads = 0
    if "-" in online:
        try:
            a, b = online.split("-", 1)
            threads = int(b) - int(a) + 1
        except ValueError:
            threads = 0
    if threads == 0:
        threads = os.cpu_count() or 1

    # Topology: physical cores, packages, SMT.
    cores_set = set()
    packages = set()
    for cpu_dir in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*")):
        core_id = _read_int(f"{cpu_dir}/topology/core_id", -1)
        pkg_id = _read_int(f"{cpu_dir}/topology/physical_package_id", 0)
        if core_id >= 0:
            cores_set.add((pkg_id, core_id))
            packages.add(pkg_id)
    cores = len(cores_set) if cores_set else max(1, threads // 2)
    smt = threads > cores

    # Caches from cpu0.
    l1d_kb = l1i_kb = l2_kb = l3_kb = 0
    l3_domains = 0
    l3_total_kb = 0
    cache_dir = "/sys/devices/system/cpu/cpu0/cache"
    for idx in sorted(glob.glob(f"{cache_dir}/index*")):
        level = _read_int(f"{idx}/level", 0)
        ctype = _read(f"{idx}/type", "")
        size = _read(f"{idx}/size", "")
        m = re.match(r"(\d+)([KMG]?)", size)
        kb = 0
        if m:
            kb = int(m.group(1)) * {"": 1, "K": 1, "M": 1024, "G": 1024 * 1024}.get(m.group(2), 1)
        if level == 1 and ctype == "Data":
            l1d_kb = kb
        elif level == 1 and ctype == "Instruction":
            l1i_kb = kb
        elif level == 2:
            l2_kb = kb
        elif level == 3:
            l3_kb = kb
    # L3 domains (CCX/CCD): distinct shared_cpu_list on index3 across all CPUs.
    seen_l3: set[str] = set()
    for idx in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cache/index3"):
        shared = _read(f"{idx}/shared_cpu_list", "")
        if shared:
            seen_l3.add(shared)
    l3_domains = len(seen_l3) if seen_l3 else (1 if l3_kb else 0)
    l3_total_kb = l3_kb * max(1, l3_domains) if l3_kb else 0

    max_mhz = _read_int("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq", 0) // 1000
    base_mhz = _read_int("/sys/devices/system/cpu/cpu0/cpufreq/base_frequency", 0) // 1000
    governor = _read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "")
    boost_on = _read("/sys/devices/system/cpu/cpu0/cpufreq/boost", "1") != "0"

    db = match_cpu(model_name)
    arch = db["arch"] if db else _cpu_arch(vendor, family, model)
    boost_ghz = (max_mhz / 1000.0) if max_mhz else (db["boost"] if db else 0.0)
    base_ghz = (base_mhz / 1000.0) if base_mhz else (db["base"] if db else 0.0)
    l3_mb = (l3_total_kb / 1024.0) if l3_total_kb else (db["l3"] if db else 0.0)
    l2_mb = (l2_kb * cores / 1024.0) if l2_kb else 0.0

    # Heuristic fallback when the CPU is not in the database.
    estimated = db is None
    if db:
        st, mt = float(db["st"]), float(db["mt"])
    else:
        ipc = {
            "Zen 5": 1.24, "Zen 4": 1.13, "Zen 3": 1.0, "Zen 2": 0.88,
            "Zen+": 0.80, "Zen 1": 0.76, "Zen": 0.74,
        }.get(arch, 0.85)
        if vendor == "Intel":
            ipc = (
                1.08 if any(k in arch for k in ("Arrow", "Lunar"))
                else 1.04 if any(k in arch for k in ("Alder", "Raptor", "Meteor"))
                else 0.90
            )
        # Reference CPU (score=100): Ryzen 5 PRO 4650G (6C/12T, Zen 2 IPC=0.88, 4.2 GHz, 8 MiB L3).
        l3_ref = max(4.0, l3_mb if l3_mb > 0 else 8.0)
        l3_scale = min(1.28, max(0.86, (l3_ref / 8.0) ** 0.14))
        eff_boost = boost_ghz if boost_ghz > 0 else 3.8
        st = max(25.0, (eff_boost / 4.2) * (ipc / 0.88) * l3_scale * 100.0)
        core_scale = min(1.85, (max(1, cores) / 6.0) ** 0.55)
        smt_scale = 1.08 if smt else 1.0
        mt = max(25.0, st * core_scale * smt_scale)

    return {
        "name": model_name or f"{vendor} CPU",
        "vendor": vendor,
        "arch": arch,
        "cores": cores,
        "threads": threads,
        "packages": len(packages) if packages else 1,
        "base_ghz": round(base_ghz, 2),
        "boost_ghz": round(boost_ghz, 2),
        "max_mhz": max_mhz,
        "l1d_kb": l1d_kb,
        "l1i_kb": l1i_kb,
        "l2_kb": l2_kb,
        "l2_mb": round(l2_mb, 2),
        "l3_kb": l3_kb,
        "l3_mb": round(l3_mb, 2),
        "l3_domains": l3_domains,
        "smt": smt,
        "family": family,
        "model": model,
        "stepping": stepping,
        "flags": flags,
        "avx2": "avx2" in flags,
        "avx512": any(f.startswith("avx512") for f in flags),
        "governor": governor,
        "boost_enabled": boost_on,
        "db_name": db["name"] if db else None,
        "estimated": estimated,
        "score_st": round(st, 1),
        "score_mt": round(mt, 1),
        "score_game": round(0.6 * mt + 0.4 * st, 1),
        "oc": False,
        "oc_pct": 0.0,
    }


def _pcie_bottleneck(pci_dev: Path) -> tuple[str, int]:
    """Walks up the PCIe bridge chain and returns the slowest (speed, width) link."""
    best_speed = ""
    best_width = 0
    best_rate = 1e18
    p = pci_dev
    for _ in range(6):
        p = p.parent
        speed = _read(f"{p}/current_link_speed", "")
        width = _read_int(f"{p}/current_link_width", 0)
        m = re.match(r"([0-9.]+)\s*GT/s", speed)
        if m and width:
            rate = float(m.group(1)) * width
            if rate < best_rate:
                best_rate, best_speed, best_width = rate, speed, width
        if not p.name.startswith("0000:"):
            break
    if not best_speed:
        speed = _read(f"{pci_dev}/current_link_speed", "")
        width = _read_int(f"{pci_dev}/current_link_width", 0)
        return speed, width
    return best_speed, best_width


def _scan_gpu_sysfs() -> list[dict]:
    gpus: list[dict] = []
    for dev in sorted(glob.glob("/sys/class/drm/card[0-9]*/device")):
        if not re.match(r"^card\d+$", Path(dev).parent.name):
            continue
        vendor = _read(f"{dev}/vendor", "")
        if vendor != "0x1002":
            continue
        device = _read(f"{dev}/device", "")
        card = Path(dev).parent.name
        vram_total = _read_int(f"{dev}/mem_info_vram_total", 0)
        vram_used = _read_int(f"{dev}/mem_info_vram_used", 0)
        max_sclk = 0
        for line in _read(f"{dev}/pp_dpm_sclk", "").splitlines():
            m = re.search(r"(\d+)\s*Mhz", line, re.I)
            if m:
                max_sclk = max(max_sclk, int(m.group(1)))
        max_mclk = 0
        for line in _read(f"{dev}/pp_dpm_mclk", "").splitlines():
            m = re.search(r"(\d+)\s*Mhz", line, re.I)
            if m:
                max_mclk = max(max_mclk, int(m.group(1)))
        hwmon = glob.glob(f"{dev}/hwmon/hwmon*")
        temp_c = None
        power_w = None
        if hwmon:
            for t in glob.glob(f"{hwmon[0]}/temp*_input"):
                try:
                    temp_c = int(Path(t).read_text().strip()) / 1000.0
                    break
                except (OSError, ValueError):
                    pass
            try:
                power_w = int(Path(f"{hwmon[0]}/power1_average").read_text().strip()) / 1e6
            except (OSError, ValueError):
                pass
        gpus.append({
            "card": card,
            "pci_id": f"{vendor.replace('0x', '')}:{device.replace('0x', '')}",
            "vendor_id": vendor,
            "device_id": device,
            "vram_gb": round(vram_total / (1024 ** 3), 1) if vram_total else 0.0,
            "vram_used_gb": round(vram_used / (1024 ** 3), 2) if vram_used else 0.0,
            "max_sclk_mhz": max_sclk,
            "max_mclk_mhz": max_mclk,
            "temp_c": temp_c,
            "power_w": power_w,
            "link_speed": _pcie_bottleneck(Path(dev).resolve())[0],
            "link_width": _pcie_bottleneck(Path(dev).resolve())[1],
            "max_link_speed": _read(f"{dev}/max_link_speed", ""),
            "max_link_width": _read_int(f"{dev}/max_link_width", 0),
            "driver": _read(f"{dev}/uevent", "").split("DRIVER=")[-1].splitlines()[0] if "DRIVER=" in _read(f"{dev}/uevent", "") else "",
        })
    return gpus


def _vulkan_devices() -> list[dict]:
    out = _run(["vulkaninfo", "--summary"], timeout=10.0)
    devices: list[dict] = []
    cur: dict | None = None
    for line in out.splitlines():
        s = line.strip()
        if re.match(r"^GPU\d+:", s):
            cur = {}
            devices.append(cur)
            continue
        if cur is None or "=" not in s:
            continue
        key, val = [x.strip() for x in s.split("=", 1)]
        if key == "deviceName":
            cur["name"] = val
        elif key == "driverName":
            cur["driver"] = val
        elif key == "driverInfo":
            cur["driver_info"] = val
        elif key == "deviceType":
            cur["type"] = val
        elif key == "apiVersion":
            cur["api"] = val
    return [d for d in devices if d.get("name")]


def _lspci_gpus() -> list[dict]:
    out = _run(["lspci", "-nn"], timeout=6.0)
    res: list[dict] = []
    for line in out.splitlines():
        if not re.search(r"VGA compatible|3D controller|Display controller", line, re.I):
            continue
        m = re.search(r"\[([0-9a-f]{4}):([0-9a-f]{4})\]", line)
        bdf = line.split(" ", 1)[0]
        name = line.split(": ", 1)[1] if ": " in line else line
        name = re.sub(r"\s*\[[0-9a-f]{4}:[0-9a-f]{4}\].*$", "", name)
        res.append({"bdf": bdf, "name": name.strip(), "pci_id": f"{m.group(1)}:{m.group(2)}" if m else ""})
    return res


def _pcie_link(bdf: str) -> tuple[str, int, int]:
    """Returns (label, gen, width) from lspci -vv LnkSta."""
    if not bdf:
        return "", 0, 0
    out = _run(["lspci", "-vv", "-s", bdf], timeout=6.0)
    m = re.search(r"LnkSta:\s*Speed\s*([0-9.]+)\s*GT/s[^,]*,\s*Width\s*x(\d+)", out)
    if not m:
        return "", 0, 0
    speed = float(m.group(1))
    width = int(m.group(2))
    gen = {2.5: 1, 5.0: 2, 8.0: 3, 16.0: 4, 32.0: 5}.get(speed, 0)
    return (f"PCIe {gen}.0 x{width}" if gen else f"{speed:g} GT/s x{width}"), gen, width


def scan_gpu(progress=None) -> dict:
    def say(msg: str) -> None:
        if progress:
            progress(msg)

    say("GPU: чтение sysfs, lspci и vulkaninfo…")
    sysfs = _scan_gpu_sysfs()
    vulkan = _vulkan_devices()
    lspci = _lspci_gpus()

    # Pair Vulkan devices to sysfs cards by device type (discrete vs integrated),
    # then by index within each type. vulkaninfo lists integrated devices first.
    radv = [v for v in vulkan if v.get("driver", "").lower() == "radv"]
    vk_disc = [v for v in radv if "DISCRETE" in v.get("type", "").upper()]
    vk_int = [v for v in radv if "INTEGRATED" in v.get("type", "").upper()]
    vk_other = [v for v in radv if v not in vk_disc and v not in vk_int]
    entries: list[dict] = []
    for s in sysfs:
        is_disc = s["vram_gb"] > 1.0
        pool = vk_disc if is_disc else vk_int
        vk = pool.pop(0) if pool else (vk_other.pop(0) if vk_other else None)
        entries.append({"sysfs": s, "vulkan": vk})

    gpus: list[dict] = []
    for e in entries:
        s = e["sysfs"]
        v = e["vulkan"] or {}
        raw_name = v.get("name", "")
        if not raw_name:
            # Fall back to lspci name by PCI id.
            for l in lspci:
                if l["pci_id"] == s["pci_id"]:
                    raw_name = l["name"]
                    break
        vram_gb = s["vram_gb"]
        db = match_gpu(raw_name, vram_gb, s["pci_id"])
        estimated = db is None
        if db is None:
            # Heuristic from VRAM + codename.
            _, codename = _norm_gpu_name(raw_name)
            arch = "RDNA2" if "NAVI2" in codename else ("RDNA3" if "NAVI3" in codename else ("RDNA4" if "NAVI4" in codename else ("RDNA1" if "NAVI1" in codename else "Vega/GCN")))
            score = {8.0: 100.0, 12.0: 135.0, 16.0: 170.0, 24.0: 240.0, 4.0: 45.0, 6.0: 70.0, 2.0: 25.0}.get(vram_gb, 60.0)
            db = dict(name=raw_name or f"AMD GPU ({s['pci_id']})", arch=arch, vram=vram_gb, bus=128, mem=14.0, cu=0, boost=0, score=score, rt=arch in ("RDNA2", "RDNA3", "RDNA4"), fsr4="lite" if arch in ("RDNA2", "RDNA3", "RDNA4") else "none")
        # Overclock detection: amdgpu max_sclk is the driver ceiling (~+7-12% above stock boost),
        # so only treat >12% as a manual overclock and apply conservative scaling above that.
        boost = db["boost"] or 0
        max_sclk = s["max_sclk_mhz"]
        oc = False
        oc_pct = 0.0
        oc_factor = 1.0
        if boost and max_sclk:
            oc_pct = (max_sclk / boost - 1.0) * 100.0
            if oc_pct > 12.0:
                oc = True
                excess = (max_sclk / (boost * 1.10)) - 1.0
                oc_factor = min(1.10, 1.0 + max(0.0, excess) * 0.45)
        score = db["score"] * oc_factor
        bandwidth = db["bus"] / 8.0 * db["mem"] if db["bus"] and db["mem"] else 0.0
        pcie_label, pcie_gen, pcie_width = _pcie_link(next((l["bdf"] for l in lspci if l["pci_id"] == s["pci_id"]), ""))
        if not pcie_label:
            m = re.match(r"([0-9.]+)\s*GT/s", s.get("link_speed", ""))
            if m:
                speed = float(m.group(1))
                width = s.get("link_width", 0)
                gen = {2.5: 1, 5.0: 2, 8.0: 3, 16.0: 4, 32.0: 5}.get(speed, 0)
                pcie_label = f"PCIe {gen}.0 x{width}" if gen else f"{speed:g} GT/s x{width}"
                pcie_gen, pcie_width = gen, width
        gpus.append({
            "name": db["name"],
            "raw_name": raw_name,
            "codename": _norm_gpu_name(raw_name)[1],
            "pci_id": s["pci_id"],
            "card": s["card"],
            "vulkan_driver": f"{v.get('driver', '')} {v.get('driver_info', '')}".strip(),
            "arch": db["arch"],
            "vram_gb": vram_gb,
            "vram_used_gb": s["vram_used_gb"],
            "bus_bits": db["bus"],
            "mem_gbps": db["mem"],
            "bandwidth_gbs": round(bandwidth, 1),
            "cu": db["cu"],
            "boost_mhz": boost,
            "max_sclk_mhz": max_sclk,
            "max_mclk_mhz": s["max_mclk_mhz"],
            "score": round(score, 1),
            "score_stock": db["score"],
            "rt": db["rt"],
            "fsr4": db["fsr4"],
            "oc": oc,
            "oc_pct": round(oc_pct, 1),
            "pcie": pcie_label,
            "pcie_gen": pcie_gen,
            "pcie_width": pcie_width,
            "db_name": db["name"],
            "estimated": estimated,
            "igpu": vram_gb <= 1.0,
        })

    # Primary GPU: discrete with the most VRAM, else the first.
    if not gpus:
        return {"name": "AMD GPU (не найдено)", "arch": "unknown", "vram_gb": 0.0, "score": 50.0, "rt": False, "fsr4": "none", "estimated": True, "igpu": False, "oc": False, "oc_pct": 0.0, "bandwidth_gbs": 0.0, "boost_mhz": 0, "max_sclk_mhz": 0, "pcie": "", "pcie_gen": 0, "pcie_width": 0, "pci_id": "", "raw_name": "", "codename": "", "vulkan_driver": "", "cu": 0, "bus_bits": 0, "mem_gbps": 0.0, "vram_used_gb": 0.0, "max_mclk_mhz": 0, "score_stock": 50.0, "db_name": None}
    gpus.sort(key=lambda g: (g["igpu"], -g["vram_gb"], -g["score"]))
    primary = dict(gpus[0])
    primary["all"] = gpus
    return primary


def scan_ram(progress=None) -> dict:
    def say(msg: str) -> None:
        if progress:
            progress(msg)

    say("RAM: чтение /proc/meminfo и оценка платформы…")
    mem: dict[str, int] = {}
    for line in _read("/proc/meminfo").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            try:
                mem[parts[0].rstrip(":")] = int(parts[1])
            except ValueError:
                pass
    total_gb = mem.get("MemTotal", 0) / (1024 ** 2)
    avail_gb = mem.get("MemAvailable", 0) / (1024 ** 2)
    swap_gb = mem.get("SwapTotal", 0) / (1024 ** 2)

    # Platform estimate for RAM type/speed (SMBIOS needs root; dmidecode may be absent).
    board = (_read("/sys/class/dmi/id/board_name") + " " + _read("/sys/class/dmi/id/product_name")).upper()
    cpu = scan_cpu()
    vendor = cpu["vendor"]
    arch = cpu["arch"]
    ram_type = "DDR4"
    speed = 3200
    channels = 2
    source = "platform estimate"
    if vendor == "AMD":
        if arch in ("Zen 4", "Zen 5") and "AM4" not in board:
            ram_type, speed = "DDR5", 6000
        elif arch in ("Zen 1", "Zen+", "Zen", "Zen 2", "Zen 3"):
            ram_type, speed = "DDR4", 3200
        elif arch in ("Excavator/Bulldozer",):
            ram_type, speed = "DDR3", 1866
    elif vendor == "Intel":
        if arch in ("Alder/Raptor Lake", "Arrow Lake", "Meteor Lake", "Lunar Lake"):
            ram_type, speed = ("DDR5", 5600) if "DDR4" not in board else ("DDR4", 3200)
        elif arch in ("Skylake", "Kaby/Coffee Lake", "Comet Lake", "Ice/Tiger Lake", "Ice Lake", "Rocket Lake"):
            ram_type, speed = "DDR4", 3200
        elif arch in ("Haswell", "Broadwell", "Sandy Bridge", "Ivy Bridge"):
            ram_type, speed = "DDR3", 1600
    if total_gb <= 9:
        channels = 1
    bandwidth = speed * 8 * channels / 1000.0  # GB/s (MT/s * 8 bytes * channels / 1000)
    # Try dmidecode for real module data (root only).
    dm = _run(["dmidecode", "-t", "memory"], timeout=4.0)
    if dm and "Memory Device" in dm:
        speeds = [int(x) for x in re.findall(r"Configured Memory Speed:\s*(\d+)\s*MT/s", dm)]
        types = re.findall(r"Type:\s*(DDR[345]|LPDDR[45])", dm)
        sizes = [int(x) for x in re.findall(r"Size:\s*(\d+)\s*GB", dm)]
        if types:
            ram_type = types[0]
        if speeds:
            speed = max(speeds)
        if sizes:
            channels = max(1, len(sizes))
            bandwidth = speed * 8 * channels / 1000.0
            source = "dmidecode"
    return {
        "total_gb": round(total_gb, 1),
        "available_gb": round(avail_gb, 1),
        "swap_gb": round(swap_gb, 1),
        "type": ram_type,
        "speed_mts": speed,
        "channels": channels,
        "bandwidth_gbs": round(bandwidth, 1),
        "measured_gbs": 0.0,
        "source": source,
        "board": board.strip(),
    }


def _edid_refresh(edid: bytes) -> float:
    """Refresh rate from the first detailed timing descriptor of an EDID blob."""
    if len(edid) < 128 or edid[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return 0.0
    d = edid[54:72]
    if len(d) < 18:
        return 0.0
    pixel_clock = (d[0] | (d[1] << 8)) * 10.0  # kHz
    if pixel_clock <= 0:
        return 0.0
    h_active = d[2] | ((d[4] & 0xF0) << 4)
    h_blank = d[3] | ((d[4] & 0x0F) << 8)
    v_active = d[5] | ((d[7] & 0xF0) << 4)
    v_blank = d[6] | ((d[7] & 0x0F) << 8)
    h_total = h_active + h_blank
    v_total = v_active + v_blank
    if h_total <= 0 or v_total <= 0:
        return 0.0
    return pixel_clock * 1000.0 / (h_total * v_total)


def scan_display(progress=None) -> dict:
    def say(msg: str) -> None:
        if progress:
            progress(msg)

    say("Дисплей: xrandr / EDID…")
    out = _run(["xrandr", "--current"], timeout=5.0)
    best: dict | None = None
    if out:
        cur_out = None
        for line in out.splitlines():
            m = re.match(r"^(\S+)\s+connected\s+(.*)$", line)
            if m:
                cur_out = m.group(1)
                continue
            m = re.match(r"^\s+(\d+)x(\d+)\s+([0-9.]+)(\*?)\+?", line)
            if m and cur_out:
                w, h, hz, star = int(m.group(1)), int(m.group(2)), float(m.group(3)), m.group(4) == "*"
                cand = {"output": cur_out, "width": w, "height": h, "refresh_hz": hz, "current": star}
                if best is None or (star and not best["current"]) or (star == best["current"] and w * h > best["width"] * best["height"]):
                    best = cand
    if best is None:
        # Fallback: sysfs modes + EDID.
        for conn in sorted(glob.glob("/sys/class/drm/card*-*")):
            if _read(f"{conn}/status") != "connected":
                continue
            modes = _read(f"{conn}/modes").splitlines()
            if not modes:
                continue
            m = re.match(r"(\d+)x(\d+)", modes[0])
            if not m:
                continue
            w, h = int(m.group(1)), int(m.group(2))
            hz = 60.0
            try:
                edid = Path(f"{conn}/edid").read_bytes()
                r = _edid_refresh(edid)
                if r > 0:
                    hz = r
            except OSError:
                pass
            best = {"output": Path(conn).name, "width": w, "height": h, "refresh_hz": round(hz, 2), "current": True}
            break
    if best is None:
        best = {"output": "", "width": 1920, "height": 1080, "refresh_hz": 60.0, "current": True}
    best["refresh_hz"] = round(best["refresh_hz"], 2)
    return best


def scan_os(progress=None) -> dict:
    def say(msg: str) -> None:
        if progress:
            progress(msg)

    say("ОС: чтение /etc/os-release и окружения…")
    os_name = "Linux"
    for line in _read("/etc/os-release").splitlines():
        if line.startswith("PRETTY_NAME="):
            os_name = line.split("=", 1)[1].strip().strip('"')
            break
    mesa = ""
    vk = _vulkan_devices()
    for v in vk:
        info = v.get("driver_info", "")
        m = re.search(r"Mesa\s+([0-9.]+)", info)
        if m:
            mesa = m.group(1)
            break
    return {
        "name": os_name,
        "kernel": platform.release(),
        "session": os.environ.get("XDG_SESSION_TYPE", ""),
        "desktop": os.environ.get("XDG_CURRENT_DESKTOP", ""),
        "mesa": mesa,
        "gamemode": bool(_run(["which", "gamemoderun"], timeout=3.0).strip()),
        "mangohud": bool(_run(["which", "mangohud"], timeout=3.0).strip()),
    }


def scan_storage(progress=None) -> list[dict]:
    res: list[dict] = []
    for blk in sorted(glob.glob("/sys/block/*")):
        name = Path(blk).name
        if name.startswith(("loop", "ram", "zram", "sr", "dm-", "md")):
            continue
        size = _read_int(f"{blk}/size", 0) * 512 / (1024 ** 3)
        if size < 1:
            continue
        res.append({
            "name": name,
            "model": _read(f"{blk}/device/model", name),
            "size_gb": round(size, 1),
            "rotational": _read(f"{blk}/queue/rotational", "0") == "1",
        })
    return res


def scan_hardware(progress=None, bench: bool = True) -> dict:
    """Full hardware scan. `progress` is called with a status string."""
    t0 = time.time()
    steps = 6 if bench else 4

    def step(i: int, msg: str) -> None:
        if progress:
            progress(f"[{i}/{steps}] {msg}")

    step(1, "Процессор…")
    cpu = scan_cpu(lambda m: step(1, m))
    step(2, "Видеокарта…")
    gpu = scan_gpu(lambda m: step(2, m))
    step(3, "Память…")
    ram = scan_ram(lambda m: step(3, m))
    step(4, "Дисплей и ОС…")
    display = scan_display(lambda m: step(4, m))
    os_info = scan_os(lambda m: step(4, m))
    storage = scan_storage()

    bench_res = {"st_mops": 0.0, "mt_mops": 0.0, "mem_gbs": 0.0, "threads": cpu["threads"], "duration_s": 0.0}
    if bench:
        bt0 = time.time()
        step(5, "Бенчмарк CPU (1 поток)…")
        st = bench_cpu_st()
        step(5, "Бенчмарк CPU (все потоки)…")
        mt = bench_cpu_mt(cpu["threads"])
        step(6, "Бенчмарк памяти…")
        mem_bw = bench_memory()
        bench_res = {"st_mops": round(st, 2), "mt_mops": round(mt, 2), "mem_gbs": round(mem_bw, 1), "threads": cpu["threads"], "duration_s": round(time.time() - bt0, 1)}
        ram["measured_gbs"] = round(mem_bw, 1)

    # Calibrate CPU scores with the measured benchmark.
    # Pure-Python bench varies across CPython versions, so keep it clamped and lightly weighted (20%)
    # when the CPU is already known from the database.
    if bench and bench_res["st_mops"] > 0:
        st_rel = bench_res["st_mops"] / REF_BENCH_ST * 100.0
        mt_rel = bench_res["mt_mops"] / REF_BENCH_MT * 100.0
        if not cpu.get("estimated"):
            st_rel = min(cpu["score_st"] * 1.35, max(cpu["score_st"] * 0.65, st_rel))
            mt_rel = min(cpu["score_mt"] * 1.35, max(cpu["score_mt"] * 0.65, mt_rel))
            w_bench = 0.20
        else:
            w_bench = 0.45
        cpu["score_st"] = round((1.0 - w_bench) * cpu["score_st"] + w_bench * st_rel, 1)
        cpu["score_mt"] = round((1.0 - w_bench) * cpu["score_mt"] + w_bench * mt_rel, 1)
        cpu["score_game"] = round(0.55 * cpu["score_st"] + 0.45 * cpu["score_mt"], 1)
        cpu["bench_st_rel"] = round(st_rel, 1)
        cpu["bench_mt_rel"] = round(mt_rel, 1)

    # CPU overclock detection: max clock vs database boost (>5% ignores normal PB/rounding).
    db_boost = cpu["boost_ghz"]
    if cpu["db_name"]:
        for e in CPUS:
            if e["name"] == cpu["db_name"]:
                db_boost = e["boost"]
                break
    cpu["db_boost_ghz"] = db_boost
    if db_boost and cpu["max_mhz"]:
        oc_pct = (cpu["max_mhz"] / 1000.0 / db_boost - 1.0) * 100.0
        cpu["oc_pct"] = round(oc_pct, 1)
        cpu["oc"] = oc_pct > 5.0
        if cpu["oc"]:
            oc_mult = min(1.08, (cpu["max_mhz"] / 1000.0 / (db_boost * 1.03)) ** 0.45)
            cpu["score_st"] = round(cpu["score_st"] * max(1.0, oc_mult), 1)
            cpu["score_mt"] = round(cpu["score_mt"] * max(1.0, oc_mult), 1)
            cpu["score_game"] = round(0.55 * cpu["score_st"] + 0.45 * cpu["score_mt"], 1)

    # RAM bandwidth: blend platform estimate with measured copy bandwidth.
    if bench and ram["measured_gbs"] > 0:
        measured_est = ram["measured_gbs"] / REF_BENCH_MEM * REF_RAM_GBS
        ram["bandwidth_gbs"] = round(max(ram["bandwidth_gbs"], min(measured_est, ram["bandwidth_gbs"] * 1.5)), 1)

    return {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "duration_s": round(time.time() - t0, 1),
        "cpu": cpu,
        "gpu": gpu,
        "ram": ram,
        "display": display,
        "os": os_info,
        "storage": storage,
        "bench": bench_res,
        "score": {"cpu": cpu["score_game"], "gpu": gpu["score"], "ram_gbs": ram["bandwidth_gbs"]},
    }


def load_scan() -> dict | None:
    try:
        return json.loads(SCAN_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_scan(scan: dict) -> None:
    SCAN_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SCAN_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(scan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, SCAN_PATH)


# ---------------------------------------------------------------------------
# Recommendation engine
# ---------------------------------------------------------------------------
def _predict_parts(hw: dict, cand: dict) -> tuple[float, float, float, float]:
    """Returns (final_fps, base_fps, gpu_fps, cpu_fps) using a smooth GPU/CPU bottleneck model.

    Anchored to ~1,880 s of real ultra CSV logs on RX 6600 (8 GB) + Ryzen 5 PRO 4650G (6C/12T)
    at 1920x1080, FSR4 Performance (960x528), Series S + REFERENCE_TIER, RT lighting ON, FG 2x:
      - gpu_fps = 44.0 (high-W GPU-limited scenes)
      - cpu_fps = 35.5 (heavy CPU/streaming scenes)
      - combined base_fps = ((1/44)^4 + (1/35.5)^4)^(-1/4) ≈ 32.7 FPS (real median 32.0-32.9)
      - FG 2x output = 32.7 * 1.92 ≈ 62.8 FPS (real median 63.8-64.9)
    """
    gpu = hw["gpu"]
    cpu = hw["cpu"]
    ram = hw["ram"]

    gpu_score = max(gpu.get("score", 50.0), 1.0)
    cpu_score = max(cpu.get("score_game", 100.0), 1.0)
    ram_bw = max(ram.get("bandwidth_gbs", REF_RAM_GBS), 16.0)

    # --- GPU-limited FPS ---
    gpu_mult = (gpu_score / REF_GPU_SCORE) ** 0.90
    out_w, out_h = cand["output"]
    out_scale = (out_w * out_h) / (1920.0 * 1080.0)
    # Split GPU time into pixel-scalable (~60%) vs fixed geometry/shadow/RT/FSR overhead (~40%)
    # relative to the reference 960x528 (0.25x of 1080p) render.
    px_rel = out_scale * (UPSCALE_PIXELS[cand["upscaler_quality"]] / UPSCALE_PIXELS["performance"])
    gpu_res_cost = 0.40 + 0.60 * (px_rel ** 0.72)

    # RT costs relative to the reference (RT lighting ON, reflections OFF, shadows OFF).
    gpu_rt_cost = 1.0
    if not cand["rt_lighting"]:
        gpu_rt_cost /= 1.20
    if cand["rt_reflections"]:
        gpu_rt_cost *= 1.24
    if cand["rt_shadows"]:
        gpu_rt_cost *= 1.16

    # RDNA 3/4 run RT slightly more efficiently per raster score than RDNA 2.
    arch = gpu.get("arch", "")
    if cand["rt_lighting"] or cand["rt_reflections"] or cand["rt_shadows"]:
        if arch == "RDNA4":
            gpu_rt_cost *= 0.88
        elif arch in ("RDNA3", "RDNA3.5"):
            gpu_rt_cost *= 0.94

    tier_vals = cand.get("tier_values") or TIERS[cand["tier"]]
    tier_gpu_cost = (_tier_cost(tier_vals) / REF_TIER_COST) ** 0.60
    preset_gpu_cost = PRESET_COST[cand["preset"]]
    tex_gpu_cost = {"quarter": 0.97, "half": 1.0, "full": 1.03}.get(cand["texture_detail"], 1.0)
    small_gpu_cost = 1.02 if cand["small_objects"] == "default" else 1.0
    # Tight VRAM pressure on <=8 GB cards with heavy settings causes extra paging/GPU stalls.
    vram = gpu.get("vram_gb", 0.0) or 0.0
    if gpu.get("igpu") or vram <= 0:
        vram = max(2.0, min(8.0, ram.get("total_gb", 16.0) / 4.0))
    vram_penalty = 1.0
    if vram < 9.5:
        if cand["preset"] != "series_s":
            vram_penalty *= 1.06
        if cand["texture_detail"] == "half" and (cand["rt_lighting"] or cand["rt_reflections"] or cand["rt_shadows"]):
            vram_penalty *= 1.05
        if cand["texture_detail"] == "full":
            vram_penalty *= 1.18
    elif vram < 13.0 and cand["texture_detail"] == "full" and cand["preset"] in ("ps5", "ps5_pro"):
        vram_penalty *= 1.07

    gpu_fps = (
        REF_GPU_BASE_FPS
        * gpu_mult
        / (gpu_res_cost * gpu_rt_cost * tier_gpu_cost * preset_gpu_cost * tex_gpu_cost * small_gpu_cost * vram_penalty)
    )

    # --- CPU-limited FPS ---
    cpu_mult = (cpu_score / REF_CPU_SCORE) ** 0.95
    # Reference 8 GB card runs at Tight VRAM (7.2-7.8 GiB, frequent paging). Cards with >=12 GB
    # avoid that streaming/CPU wait overhead.
    no_tight_bonus = 1.18 if vram >= 12.0 else (1.08 if vram >= 10.0 else 1.0)
    # RAM bandwidth mostly matters when CPU-bound or on iGPUs sharing system memory.
    ram_exp = 0.45 if gpu.get("igpu") else 0.16
    ram_mult = min(1.12, max(0.75, ram_bw / REF_RAM_GBS)) ** ram_exp
    cpu_preset_cost = PRESET_CPU_COST[cand["preset"]]
    cpu_small_cost = 1.08 if cand["small_objects"] == "default" else 1.0
    cpu_rt_cost = 1.0
    if not cand["rt_lighting"]:
        cpu_rt_cost /= 1.06
    if cand["rt_reflections"]:
        cpu_rt_cost *= 1.05
    if cand["rt_shadows"]:
        cpu_rt_cost *= 1.04
    bvh_cpu = {"low": 1.0, "medium": 1.03, "high": 1.07, "ultra": 1.12}.get(tier_vals.get("bvh_quality", "low"), 1.0)
    # Tight PCIe links (e.g. PCIe 3.0 x8) add small streaming overhead under VRAM pressure.
    pcie_cost = 1.04 if (gpu.get("pcie_gen", 4) <= 3 and gpu.get("pcie_width", 16) <= 8 and vram_penalty > 1.0) else 1.0

    cpu_fps = (
        REF_CPU_BASE_FPS
        * cpu_mult
        * no_tight_bonus
        * ram_mult
        / (cpu_preset_cost * cpu_small_cost * cpu_rt_cost * bvh_cpu * pcie_cost)
    )

    # Smooth bottleneck (p-norm k=4): equals min(gpu, cpu) when one dominates, ~16% below when balanced.
    base_fps = ((gpu_fps ** -4.0) + (cpu_fps ** -4.0)) ** -0.25
    # FG overhead is baked into FG_MULT (1.92x net instead of 2.00x).
    final_fps = base_fps * FG_MULT[cand["fg_frames"]]
    return final_fps, base_fps, gpu_fps, cpu_fps


def _predict_fps(hw: dict, cand: dict) -> float:
    return _predict_parts(hw, cand)[0]


def _quality_score(cand: dict, base_fps: float | None = None) -> float:
    q = 0.0
    # Un-overridden preset extras (volumetrics, water, mirrors, trees, ssro) — smaller weight than before.
    q += {"series_s": 0, "series_x": 5, "ps5": 8, "ps5_pro": 13}[cand["preset"]]
    q += 18 if cand["rt_lighting"] else 0
    q += 10 if cand["rt_reflections"] else 0
    q += 7 if cand["rt_shadows"] else 0
    q += UPSCALE_QUALITY[cand["upscaler_quality"]]
    q += 3 if cand["fsr4_model"] == "auto" else 0
    q += {"quarter": 0, "half": 5, "full": 10}.get(cand["texture_detail"], 0)
    q += TIER_QUALITY[cand["tier"]]
    q += 3 if cand["small_objects"] == "default" else 0
    # Penalize FG when base FPS is too low (input lag + artifacts); slight bonus only at >=40 base FPS.
    if cand["fg_frames"]:
        if base_fps is not None and base_fps < 30.0:
            q -= 18
        elif base_fps is not None and base_fps < 40.0:
            q -= 6
        else:
            q += FG_QUALITY[cand["fg_frames"]]
    return q


def _candidates(hw: dict) -> list[dict]:
    gpu = hw["gpu"]
    cpu = hw["cpu"]
    ram = hw["ram"]
    display = hw["display"]
    vram = gpu.get("vram_gb", 0.0) or 0.0
    if gpu.get("igpu") or vram <= 0:
        vram = max(2.0, min(8.0, ram.get("total_gb", 16.0) / 4.0))
    gpu_score = gpu.get("score", 50.0)
    cpu_score = cpu.get("score_game", 100.0)
    rt_capable = bool(gpu.get("rt", False))
    fsr4 = gpu.get("fsr4", "none")
    arch = gpu.get("arch", "")

    # Output resolution: native, or 1080p for weak GPUs on high-res screens.
    out_w, out_h = display.get("width", 1920), display.get("height", 1080)
    if gpu_score < 70 and out_w * out_h > 1920 * 1080:
        out_w, out_h = 1920, 1080

    # Presets allowed by real VRAM measurements (Series S already hits 7.2-7.8 GiB on 8 GB cards).
    if vram < 10:
        presets = ["series_s"]
    elif vram < 14:
        presets = ["series_s", "series_x", "ps5"]
    else:
        presets = ["series_s", "series_x", "ps5", "ps5_pro"]
    if gpu_score < 70:
        presets = ["series_s"]

    # Upscaler: FSR4 on RDNA2+, FSR3 otherwise.
    upscaler = "fsr4" if fsr4 in ("native", "lite") else "fsr3"
    upscaler_qualities = ["performance", "balanced", "quality"]
    if gpu_score >= 135:
        upscaler_qualities.append("native")
    fsr4_models = ["lite", "auto"] if fsr4 == "native" else ["lite"]

    # Texture detail by VRAM (real ultra logs show 7.2-7.8 GiB even at quarter on 8 GB + RT).
    if vram < 6:
        texture_details = ["quarter"]
    elif vram < 10:
        texture_details = ["quarter", "half"]
    elif vram < 14:
        texture_details = ["half"]
    else:
        texture_details = ["half", "full"]

    # Frame generation: FSR FG on RDNA2+.
    fg_options = [0, 2] if arch in ("RDNA2", "RDNA3", "RDNA3.5", "RDNA4") else [0]

    # Small objects: default only on strong CPUs.
    small_options = ["fewer", "default"] if cpu_score >= 120 else ["fewer"]

    # RT options: keep RT lighting always ON on RT-capable GPUs (without it interiors leak sky light
    # and blow out windows/counters with blue/white overexposure defects).
    rt_light_options = [True] if rt_capable else [False]
    rt_refl_options = [False, True] if rt_capable and gpu_score >= 120 else [False]
    rt_shadow_options = [False, True] if rt_capable and gpu_score >= 150 else [False]

    tiers = ["low", "balanced", "medium", "high", "ultra"]

    cands: list[dict] = []
    for preset in presets:
        for tier in tiers:
            for up_q in upscaler_qualities:
                for fg in fg_options:
                    for rt_l in rt_light_options:
                        for rt_r in rt_refl_options:
                            for rt_s in rt_shadow_options:
                                # Keep RT combinations coherent: reflections/shadows require RT lighting.
                                if not rt_l and (rt_r or rt_s):
                                    continue
                                for tex in texture_details:
                                    # On 8 GB cards avoid combining half textures + RT (hits Tight/paging).
                                    if vram < 10 and tex == "half" and (rt_l or rt_r or rt_s):
                                        continue
                                    for small in small_options:
                                        for model in fsr4_models:
                                            cands.append({
                                                "preset": preset, "tier": tier, "upscaler": upscaler,
                                                "upscaler_quality": up_q, "fg_frames": fg,
                                                "rt_lighting": rt_l, "rt_reflections": rt_r, "rt_shadows": rt_s,
                                                "texture_detail": tex, "small_objects": small,
                                                "fsr4_model": model, "output": (out_w, out_h),
                                            })
    return cands


def _apply_vram_caps(cand: dict, vram: float) -> dict:
    """Caps texture/bvh quality by VRAM while keeping textures sharp and lighting defect-free."""
    tier = dict(TIERS[cand["tier"]])
    # Never drop core lighting/GI/reflections to "low": causes interior light leaks & blown-out windows.
    for key in ("ambient_lighting_quality", "global_illumination_quality", "lighting_quality", "reflection_quality"):
        if tier[key] == "low":
            tier[key] = "medium"
    if vram < 4:
        tier["texture_quality"] = "low"
        tier["bvh_quality"] = "low"
    elif vram < 10:
        # On 8 GB cards keep textures at medium (low looks muddy and saves <1% FPS).
        tier["texture_quality"] = "medium"
        tier["decal_quality"] = "medium" if tier["decal_quality"] == "low" else tier["decal_quality"]
        if tier["bvh_quality"] in ("high", "ultra"):
            tier["bvh_quality"] = "low" if (cand["rt_lighting"] or cand["rt_reflections"] or cand["rt_shadows"]) else "medium"
    elif vram < 14:
        if tier["texture_quality"] == "low":
            tier["texture_quality"] = "medium"
        if tier["texture_quality"] == "ultra":
            tier["texture_quality"] = "high"
        if tier["bvh_quality"] == "ultra":
            tier["bvh_quality"] = "high"
    else:
        # >=14 GB VRAM: never drop textures/decals to muddy "low" (saves <1% FPS).
        if tier["texture_quality"] in ("low", "medium"):
            tier["texture_quality"] = "high"
        if tier["decal_quality"] == "low":
            tier["decal_quality"] = "medium"
    if not cand["rt_lighting"] and not cand["rt_reflections"] and not cand["rt_shadows"]:
        tier["bvh_quality"] = "low"
    out = dict(cand)
    out["tier_values"] = tier
    return out


def _profile_name(c: dict) -> str:
    return (
        f"{PRESET_NAMES[c['preset']]} · {TIER_NAMES[c['tier']]} · "
        f"{c['upscaler'].upper()} {c['upscaler_quality']} · "
        f"{'FG 2x' if c['fg_frames'] else 'FG off'} · "
        f"{'RT свет' if c['rt_lighting'] else 'без RT'}"
        + (" · RT отражения" if c["rt_reflections"] else "")
        + (" · RT тени" if c["rt_shadows"] else "")
    )


def recommend(hw: dict, target_fps: float, headroom: float = HEADROOM) -> dict:
    """Picks the highest-quality settings that reach target_fps * (1 + headroom)."""
    target_fps = max(15.0, min(360.0, float(target_fps)))
    effective = target_fps * (1.0 + headroom)
    display = hw["display"]
    refresh = display.get("refresh_hz", 0.0) or 0.0
    notes: list[str] = []
    if refresh > 0 and target_fps > refresh + 1:
        notes.append(f"Монитор {refresh:.0f} Гц: цель {target_fps:.0f} FPS выше частоты обновления — настройки подобраны под {target_fps:.0f} FPS (+{headroom * 100:.0f}% = {effective:.0f} FPS), чтобы был запас по 1% low и пейсингу FG.")
    gpu = hw["gpu"]
    cpu = hw["cpu"]
    vram = gpu.get("vram_gb", 0.0) or 0.0
    if gpu.get("igpu") or vram <= 0:
        vram = max(2.0, min(8.0, hw["ram"].get("total_gb", 16.0) / 4.0))

    cands = [_apply_vram_caps(c, vram) for c in _candidates(hw)]
    scored = []
    best = None
    best_q = -1e9
    fallback = None
    fallback_fps = -1.0
    for c in cands:
        fps, base_fps, gpu_fps, cpu_fps = _predict_parts(hw, c)
        q = _quality_score(c, base_fps)
        scored.append((c, fps, base_fps, gpu_fps, cpu_fps, q))
        if fps >= effective:
            if q > best_q or (q == best_q and fps > best[1]):
                best, best_q = (c, fps, base_fps, gpu_fps, cpu_fps, q), q
        if fallback is None or fps > fallback_fps:
            fallback, fallback_fps = (c, fps, base_fps, gpu_fps, cpu_fps, q), fps
    if best is None:
        best = fallback
        notes.append(f"Цель {effective:.0f} FPS недостижима на этом железе даже на минимальных настройках: прогноз {best[1]:.0f} FPS (база {best[2]:.0f} FPS).")
    cand, fps, base_fps, gpu_fps, cpu_fps, _ = best
    tier_values = cand["tier_values"]
    preset = cand["preset"]
    rt_any = cand["rt_lighting"] or cand["rt_reflections"] or cand["rt_shadows"]

    if gpu_fps > cpu_fps * 1.15:
        notes.append(f"Узкое место — CPU ({cpu['name']}): лимит CPU ~{cpu_fps:.0f} FPS против GPU ~{gpu_fps:.0f} FPS (база ~{base_fps:.0f} FPS, тяжёлые сцены ~{base_fps * 0.78:.0f} FPS).")
    elif cpu_fps > gpu_fps * 1.15:
        notes.append(f"Узкое место — GPU ({gpu['name']}): лимит GPU ~{gpu_fps:.0f} FPS против CPU ~{cpu_fps:.0f} FPS (база ~{base_fps:.0f} FPS, тяжёлые сцены ~{base_fps * 0.78:.0f} FPS).")
    else:
        notes.append(f"Баланс GPU/CPU: GPU ~{gpu_fps:.0f} FPS, CPU ~{cpu_fps:.0f} FPS (база ~{base_fps:.0f} FPS, тяжёлые сцены ~{base_fps * 0.78:.0f} FPS).")
    if cand["fg_frames"] and base_fps < 40.0:
        notes.append(f"Внимание: базовый FPS ~{base_fps:.0f} (< 40) — при FG 2x возможен заметный инпут-лаг и артефакты. Для меньшего лага снизь цель или выключи RT.")

    settings: list[dict] = []

    def add(section: str, key: str, value, reason: str) -> None:
        settings.append({"section": section, "key": key, "value": value, "reason": reason})

    # [graphics]
    add("graphics", "preset", preset, f"Пресет консоли {PRESET_NAMES[preset]} под {gpu['name']} ({gpu['arch']}, {vram:.0f} ГБ VRAM)")
    for key in GRAPHICS_KEYS:
        val = tier_values[key]
        add("graphics", key, val, f"Уровень {val} (tier {TIER_NAMES[cand['tier']]})")
    add("graphics", "rt_directional_shadows", "high" if cand["rt_shadows"] else "low", "RT-тени солнца" if cand["rt_shadows"] else "RT-тени солнца выключены")
    add("graphics", "rt_local_shadows", "high" if cand["rt_shadows"] else "low", "RT-тени источников" if cand["rt_shadows"] else "RT-тени источников выключены")
    add("graphics", "rt_lod_light_shadows", bool(cand["rt_shadows"]), "RT-тени дальних источников" if cand["rt_shadows"] else "RT-тени дальних источников выключены")

    # [display]
    add("display", "output", f"{cand['output'][0]}x{cand['output'][1]}", "Разрешение вывода")
    add("display", "fullscreen", True, "Полный экран")
    add("display", "vsync", False, "VSync выключен (меньше задержка, кадры держит пейсер)")
    add("display", "frame_interval", 0.0, "Без ограничения интервала")
    add("display", "frame_start", "present_timed", "Тайминг старта кадра (совместим с frame_latency = 2)")
    add("display", "frame_latency", 2, "Буфер 2 кадра для ровного темпа")
    add("display", "refresh_slots", False, "Слоты обновления выключены")
    add("display", "upscaler", cand["upscaler"], "FSR 4 (RDNA 2+)" if cand["upscaler"] == "fsr4" else "FSR 3.1 (для RDNA 1 / Vega / GCN)")
    add("display", "upscaler_quality", cand["upscaler_quality"], f"Качество апскейлера {cand['upscaler_quality']}")
    add("display", "fsr4_model", cand["fsr4_model"], "Lite — быстрее на RDNA 2/3" if cand["fsr4_model"] == "lite" else "Standard — качественнее на RDNA 4")
    add("display", "fsr_sharpness", 0.25, "Резкость FSR")
    add("display", "frame_generation", "fsr" if cand["fg_frames"] else "off", "FSR Frame Generation 2x" if cand["fg_frames"] else "Frame Generation выключен")
    add("display", "frame_generation_frames", 2, "2 кадра на отрисованный (2x)")
    add("display", "frame_generation_guard", False, "Без авто-паузы FG при низком базовом FPS")
    add("display", "fsr_paced", True, "Пейсинг FG включён")
    tex_reason = {
        "quarter": "Quarter экономит VRAM на 8 ГБ (иначе Tight/paging с RT)",
        "half": "Half — баланс чёткости и VRAM",
        "full": "Full — полные текстуры (VRAM ≥ 14 ГБ)",
    }.get(cand["texture_detail"], cand["texture_detail"])
    add("display", "texture_detail", cand["texture_detail"], tex_reason)
    add("display", "load_ray_tracing", rt_any, "RT включён" if rt_any else "RT выключен")
    add("display", "ray_tracing", "custom" if rt_any else "off", "Custom: выбранные RT-эффекты" if rt_any else "RT выключен")
    add("display", "ray_traced_lighting", cand["rt_lighting"], "RT-освещение" if cand["rt_lighting"] else "RT-освещение выключено")
    add("display", "ray_traced_reflections", cand["rt_reflections"], "RT-отражения" if cand["rt_reflections"] else "RT-отражения выключены")
    add("display", "ray_traced_shadows", cand["rt_shadows"], "RT-тени" if cand["rt_shadows"] else "RT-тени выключены")
    add("display", "radiance_cache", False, "Radiance cache выключен")
    add("display", "small_objects", cand["small_objects"], "Мелкие объекты: " + cand["small_objects"])
    add("display", "vignette", False, "Виньетка выключена")
    add("display", "depth_of_field", False, "Глубина резкости выключена")
    add("display", "colour_filter", False, "Цветовой фильтр выключен")
    add("display", "heat_haze", False, "Heat haze выключен")
    add("display", "fast_shaders", False, "Обычные шейдеры")

    # [title]
    console = "series-s" if (vram < 10 or gpu["score"] < 90) else "series-x"
    add("title", "console", console, "Память и пулы под " + ("Series S (экономия VRAM)" if console == "series-s" else "Series X"))
    add("title", "fast_simulation", True, "Быстрая симуляция")
    add("title", "fast_lighting", False, "Обычное освещение")
    affinity = "split" if cpu.get("l3_domains", 1) >= 2 else "auto"
    add("title", "affinity", affinity, "Split по CCX" if affinity == "split" else "Auto (один L3-домен)")

    # [run]
    shader_cache = "4G" if vram < 6 else ("6G" if vram < 10 else ("8G" if vram < 14 else "12G"))
    add("run", "precompile", "all", "Предкомпиляция всех шейдеров")
    add("run", "shader_cache", shader_cache, f"Кэш шейдеров {shader_cache} под {vram:.0f} ГБ VRAM")
    add("run", "warm_objects", True, "Прогрев объектов")
    ram_gb = hw["ram"].get("total_gb", 16.0)
    keep_free = "1024M" if ram_gb < 24 else ("1536M" if ram_gb < 48 else "2048M")
    add("run", "keep_free", keep_free, f"Свободная память {keep_free} под {ram_gb:.0f} ГБ RAM")

    # [experiments] — match PengVIn's own RDNA 2 single-active-compute-queue rule.
    threads = cpu.get("threads", 12)
    if gpu.get("arch") == "RDNA2" and not gpu.get("igpu"):
        rec_threads = 6 if threads <= 12 else 8
        rec_async = False
        rec_reason = f"RDNA 2: {rec_threads} потоков без async compute (безопаснее для очередей RADV)"
    else:
        rec_threads = 5 if threads <= 12 else (6 if threads <= 16 else 8)
        rec_async = True
        rec_reason = f"Воркеры записи под {threads} потоков"
    add("experiments", "recording_threads", rec_threads, rec_reason)
    add("experiments", "recording_async_compute", rec_async, "Выключено на RDNA 2 (дефолт порта)" if not rec_async else "Асинхронный compute для записи")

    # [driver.env]
    radv = "sam"
    add("driver.env", "RADV_PERFTEST", radv, "ReBAR/SAM (localbos уже включён в патченном RADV)")

    # [graphics] damage effects & pure PC (zero gamepad) base defaults
    add("graphics", "damage_models_enabled", True, "Модели повреждений от попаданий по персонажам и объектам")
    add("input", "keyboard_mouse", True, "Управление клавиатурой и мышью (ПК-раскладка)")
    add("input", "keyboard_to_title", False, "Клавиши идут через RICO, не как геймпад")
    add("input", "phone_walk", True, "Ходьба/езда в приложениях телефона")
    add("input", "adaptive_triggers", False, "Отключены адаптивные триггеры геймпада")
    add("input", "trigger_strength", 0.0, "Отключено сопротивление триггеров")
    add("input", "rumble_strength", 0.0, "Отключена вибрация геймпада")
    add("input", "steam_haptics", False, "Отключён HD-отклик геймпада")
    add("input", "haptics_strength", 0.0, "Отключён хаптик геймпада")
    add("input", "light_bar_brightness", 0.0, "Отключена подсветка геймпада")
    add("input", "background_gamepad", False, "Игнорировать геймпад в фоне")
    add("input", "mouse_capture", False, "Обычный режим курсора для ПК")
    add("audio", "controller_speaker", False, "Отключён динамик геймпада")

    profile = _profile_name(cand)

    # Alternatives for the UI: max quality within 70% of the effective target, the pick, max FPS.
    alts: list[dict] = []
    q_cands = [x for x in scored if x[1] >= effective * 0.7]
    if q_cands:
        c2, f2, b2, *_ = max(q_cands, key=lambda x: (x[5], x[1]))
        alts.append({"name": "Максимум качества", "predicted_fps": round(f2, 1), "quality": round(max(0.0, _quality_score(c2, b2)), 1), "profile": _profile_name(c2)})
    alts.append({"name": "Выбор", "predicted_fps": round(fps, 1), "quality": round(max(0.0, _quality_score(cand, base_fps)), 1), "profile": profile})
    c3, f3, b3, *_ = max(scored, key=lambda x: (x[1], x[5]))
    alts.append({"name": "Максимум FPS", "predicted_fps": round(f3, 1), "quality": round(max(0.0, _quality_score(c3, b3)), 1), "profile": _profile_name(c3)})
    if gpu.get("oc"):
        notes.append(f"GPU разогнана выше потолка драйвера: {gpu['max_sclk_mhz']} МГц против {gpu['boost_mhz']} МГц (+{gpu['oc_pct']:.0f}%), в прогнозе учтено.")
    if cpu.get("oc"):
        notes.append(f"CPU разогнан: {cpu['max_mhz'] / 1000:.2f} ГГц против {cpu.get('db_boost_ghz', cpu['boost_ghz']):.2f} ГГц (+{cpu['oc_pct']:.0f}%), в прогнозе учтено.")
    if gpu.get("estimated"):
        notes.append("GPU не найдена в базе — оценка по VRAM/кодовому имени, прогноз приблизительный.")
    if cpu.get("estimated"):
        notes.append("CPU не найден в базе — оценка по ядрам/частоте/кэшу и бенчмарку.")
    if gpu.get("pcie") and gpu.get("pcie_gen") and gpu["pcie_gen"] <= 3 and gpu.get("pcie_width", 16) <= 8:
        notes.append(f"Карта работает на {gpu['pcie']} — пропускная способность шины ограничена.")

    return {
        "target_fps": target_fps,
        "headroom_pct": round(headroom * 100),
        "effective_target": round(effective, 1),
        "predicted_fps": round(fps, 1),
        "predicted_base_fps": round(base_fps, 1),
        "predicted_gpu_fps": round(gpu_fps, 1),
        "predicted_cpu_fps": round(cpu_fps, 1),
        "profile": profile,
        "candidate": {k: v for k, v in cand.items() if k != "tier_values"},
        "settings": settings,
        "notes": notes,
        "alternatives": alts,
    }


# ---------------------------------------------------------------------------
# Applying to config.toml (same TOML updater as the launcher)
# ---------------------------------------------------------------------------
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
    import tomllib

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


def apply_to_config(settings: list[dict], path: Path = CONFIG_PATH) -> int:
    updates = {(s["section"], s["key"]): s["value"] for s in settings}
    update_toml_keys(path, updates)
    return len(updates)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _print_scan(scan: dict) -> None:
    cpu, gpu, ram, disp, osi = scan["cpu"], scan["gpu"], scan["ram"], scan["display"], scan["os"]
    print(f"CPU: {cpu['name']} | {cpu['arch']} | {cpu['cores']}C/{cpu['threads']}T | {cpu['base_ghz']:.2f}-{cpu['boost_ghz']:.2f} GHz | L3 {cpu['l3_mb']:.1f} MB ({cpu['l3_domains']} дом.) | L2 {cpu['l2_mb']:.1f} MB | score ST {cpu['score_st']} MT {cpu['score_mt']} game {cpu['score_game']}" + (" | OC" if cpu.get("oc") else ""))
    print(f"GPU: {gpu['name']} | {gpu['arch']} | {gpu['vram_gb']:.1f} GB | {gpu['bandwidth_gbs']:.0f} GB/s | {gpu['cu']} CU | boost {gpu['boost_mhz']} / max {gpu['max_sclk_mhz']} MHz | score {gpu['score']}" + (" | OC" if gpu.get("oc") else "") + (f" | {gpu['pcie']}" if gpu.get("pcie") else ""))
    print(f"RAM: {ram['total_gb']:.1f} GB {ram['type']}-{ram['speed_mts']} x{ram['channels']} | ~{ram['bandwidth_gbs']:.1f} GB/s (измерено {ram['measured_gbs']:.1f}) | {ram['source']}")
    print(f"Display: {disp['output']} {disp['width']}x{disp['height']} @ {disp['refresh_hz']:.2f} Hz")
    print(f"OS: {osi['name']} | kernel {osi['kernel']} | {osi['session']}/{osi['desktop']} | Mesa {osi['mesa']}")
    b = scan["bench"]
    print(f"Bench: ST {b['st_mops']} Mops/s, MT {b['mt_mops']} Mops/s ({b['threads']} потоков), MEM {b['mem_gbs']} GB/s, {b['duration_s']} c")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Adaptive hardware scanner and settings recommender for Red Tux Slop")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_scan = sub.add_parser("scan", help="scan hardware")
    p_scan.add_argument("--no-bench", action="store_true")
    p_scan.add_argument("--json", action="store_true")
    p_rec = sub.add_parser("recommend", help="recommend settings for a target FPS")
    p_rec.add_argument("--fps", type=float, default=90.0)
    p_rec.add_argument("--json", action="store_true")
    p_rec.add_argument("--rescan", action="store_true")
    p_apply = sub.add_parser("apply", help="apply recommended settings to config.toml")
    p_apply.add_argument("--fps", type=float, default=90.0)
    p_apply.add_argument("--config", default=str(CONFIG_PATH))
    p_apply.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "scan":
        scan = scan_hardware(progress=lambda m: print(m, file=sys.stderr), bench=not args.no_bench)
        save_scan(scan)
        if args.json:
            print(json.dumps(scan, indent=2, ensure_ascii=False))
        else:
            _print_scan(scan)
        return 0

    if args.cmd in ("recommend", "apply"):
        scan = None if getattr(args, "rescan", False) else load_scan()
        if scan is None:
            scan = scan_hardware(progress=lambda m: print(m, file=sys.stderr), bench=True)
            save_scan(scan)
        rec = recommend(scan, args.fps)
        if args.cmd == "recommend":
            if args.json:
                print(json.dumps(rec, indent=2, ensure_ascii=False))
            else:
                print(f"Цель: {rec['target_fps']:.0f} FPS (+{rec['headroom_pct']}% запас = {rec['effective_target']:.0f} FPS)")
                print(f"Прогноз: {rec['predicted_fps']:.0f} FPS (база {rec['predicted_base_fps']:.0f} FPS)")
                print(f"Профиль: {rec['profile']}")
                for n in rec["notes"]:
                    print(f"  ! {n}")
                print("Настройки:")
                for s in rec["settings"]:
                    print(f"  [{s['section']}] {s['key']} = {format_toml_value(s['value'])}  — {s['reason']}")
            return 0
        if args.dry_run:
            print(json.dumps(rec, indent=2, ensure_ascii=False))
            return 0
        n = apply_to_config(rec["settings"], Path(args.config))
        print(f"Применено {n} настроек в {args.config}: {rec['profile']} (прогноз {rec['predicted_fps']:.0f} FPS)")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
