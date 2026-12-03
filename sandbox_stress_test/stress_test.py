"""Стресс-тест текущего расчёта установившегося режима energo_calc.statics.newton.solve_power_flow.

Алгоритм не меняется, только вызывается. Схемы радиальные, 110 кВ: провод АС-240/32 из типового
справочника energo_calc.db (база в памяти), длины ЛЭП 5–20 км, нагрузки 2–6 МВт при cos φ 0,9,
PV-генератор на каждой 20-й ПС, балансирующий узел — головная ПС 115 кВ. Подробности в gen_network.py.

Каждый размер считается в отдельном процессе с пределом времени: падение по памяти или зависание
попадает в отчёт как FAILED. Итог: report.md (таблица) и stress_results.csv (подробные замеры).

Запуск: python stress_test.py [размеры через запятую] [предел на размер, с]
"""

import csv
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIZES = [7, 50, 200, 500, 1000, 2000]
TIMEOUT = 1800
SLOW = 10.0  # порог «проблемы» по времени, с


def run_size(n: int, timeout: int) -> dict:
    t0 = time.perf_counter()
    try:
        p = subprocess.run([sys.executable, str(HERE / "run_stress.py"), "--worker", str(n), "radial"],
                           capture_output=True, text=True, timeout=timeout, encoding="utf-8")
    except subprocess.TimeoutExpired:
        return {"n": n, "status": "FAILED", "error": f"превышен предел {timeout} с"}
    except Exception as e:  # noqa: BLE001 — любой сбой запуска идёт в отчёт
        return {"n": n, "status": "FAILED", "error": repr(e)[:200]}
    if p.returncode != 0:
        tail = (p.stderr.strip().splitlines() or [f"код выхода {p.returncode}"])[-1]
        return {"n": n, "status": "FAILED", "error": tail[:200], "wall": round(time.perf_counter() - t0, 1)}
    row = json.loads(p.stdout.strip().splitlines()[-1])
    row["status"] = "OK" if row["converged"] else "FAILED"
    return row


def note(r: dict) -> str:
    if "error" in r:
        return r["error"]
    parts = [f"ветвей {r['branches']}", f"Uмин {r['u_min_kv']} кВ", f"память пик {r['peak_mb']:.0f} МБ"]
    if r["t_pf"] > 0:
        parts.append(f"решение J·dx {100 * r['linalg_solve'] / r['t_pf']:.0f} %, плотные операции Якоби "
                     f"{100 * r['solve_own'] / r['t_pf']:.0f} % времени")
    if not r["converged"]:
        parts.append("не сошлось")
    elif r["t_pf"] > SLOW:
        parts.append(f"дольше {SLOW:.0f} с")
    return ", ".join(parts)


def main() -> None:
    sizes = [int(s) for s in sys.argv[1].split(",")] if len(sys.argv) > 1 else SIZES
    timeout = int(sys.argv[2]) if len(sys.argv) > 2 else TIMEOUT
    rows = []
    for n in sizes:
        r = run_size(n, timeout)
        rows.append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
    lines = ["| Узлов | Время (сек) | Итераций | Статус | Примечание |", "|---|---|---|---|---|"]
    for r in rows:
        t = f"{r['t_pf']:.3f}" if "t_pf" in r else "—"
        it = str(r["iterations"]) if "iterations" in r else "—"
        lines.append(f"| {r['n']} | {t} | {it} | {r['status']} | {note(r)} |")
    (HERE / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(HERE / "stress_results.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, keys, delimiter=";")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
