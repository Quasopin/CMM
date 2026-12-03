"""Стресс-тест solve_power_flow на растущей сети. Ядро не меняется, только вызывается и профилируется.

Каждый размер считается в отдельном процессе с пределом времени, чтобы нехватка памяти или зависание
на большом N не роняли весь замер. Результат: results.csv и вывод в консоль.

Запуск: python run_stress.py [размеры через запятую] [предел, с]
"""

import cProfile
import csv
import ctypes
import json
import pstats
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIZES = [100, 250, 500, 1000, 1500, 2000, 3000, 4000, 5000]
TIMEOUT = 600


def peak_rss_mb() -> float:
    """Пиковый рабочий набор процесса, МБ, через GetProcessMemoryInfo (psutil не установлен)."""

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (f, ctypes.c_size_t) for f in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                           "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                           "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

    c = PMC()
    c.cb = ctypes.sizeof(PMC)
    k32 = ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.WinDLL("psapi")
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.PeakWorkingSetSize / 2**20


def worker(n: int, radial: bool = False) -> dict:
    sys.path.insert(0, str(HERE))
    from gen_network import make_network

    from energo_calc.statics import newton

    t0 = time.perf_counter()
    net = make_network(n, radial=radial)
    t_gen = time.perf_counter() - t0
    base_mb = peak_rss_mb()

    t0 = time.perf_counter()
    newton.build_ybus(net)  # отдельный замер сборки Y, результат сразу отбрасывается
    t_ybus = time.perf_counter() - t0

    prof = cProfile.Profile()
    t0 = time.perf_counter()
    prof.enable()
    res = newton.solve_power_flow(net)
    prof.disable()
    t_pf = time.perf_counter() - t0

    st = pstats.Stats(prof)
    own = {"solve_own": 0.0, "linalg_solve": 0.0, "build_ybus": 0.0, "net_bus": 0.0, "branch_adm": 0.0}
    for (file, _line, func), (_cc, _nc, tt, ct, _callers) in st.stats.items():
        if func == "solve_power_flow":
            own["solve_own"] = tt  # плотные матричные операции Якоби и Y@V идут как собственное время функции
        elif func in ("solve", "spsolve") and "linalg" in file:
            own["linalg_solve"] = ct
        elif func == "build_ybus":
            own["build_ybus"] += ct
        elif func == "bus" and "model" in file:
            own["net_bus"] += ct
        elif func == "branch_admittances":
            own["branch_adm"] += ct
    u = [s.u for s in res.buses.values()]
    return {"n": n, "branches": len(net.branches), "converged": res.converged, "iterations": res.iterations,
            "u_min_kv": round(min(u), 2), "t_gen": round(t_gen, 3), "t_ybus": round(t_ybus, 3),
            "t_pf": round(t_pf, 3), **{k: round(v, 3) for k, v in own.items()},
            "peak_mb": round(peak_rss_mb(), 0), "base_mb": round(base_mb, 0),
            "dense_y_mb": round(16 * n * n / 2**20, 1), "y_fill_pct": round(100 * (n + 2 * len(net.branches)) / n**2, 3)}


def main() -> None:
    sizes = [int(s) for s in sys.argv[1].split(",")] if len(sys.argv) > 1 else SIZES
    timeout = int(sys.argv[2]) if len(sys.argv) > 2 else TIMEOUT
    rows = []
    for n in sizes:
        t0 = time.perf_counter()
        try:
            p = subprocess.run([sys.executable, __file__, "--worker", str(n)], capture_output=True, text=True,
                               timeout=timeout, encoding="utf-8")
        except subprocess.TimeoutExpired:
            row = {"n": n, "error": f"превышен предел {timeout} с"}
        else:
            if p.returncode == 0:
                row = json.loads(p.stdout.strip().splitlines()[-1])
            else:
                row = {"n": n, "error": (p.stderr.strip().splitlines() or ["?"])[-1][:200]}
        row["wall"] = round(time.perf_counter() - t0, 1)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        if "error" in row:
            break  # дальше будет только хуже
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(HERE / "results.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, keys, delimiter=";")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--worker":
        sys.path.insert(0, str(HERE.parent))
        print(json.dumps(worker(int(sys.argv[2]), radial="radial" in sys.argv[3:]), ensure_ascii=False))
    else:
        main()
