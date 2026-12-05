"""Проверка программы через интерфейс на модели: открыть файл, схема, режим, КЗ, потери, утяжеление, динамика.

Окна и пункты меню вызываются так же, как при работе пользователя. Сообщения об ошибках и исключения собираются
в отчёт report.json, снимки окон в папку out. Запуск из папки Main project:
    python -m energo_calc.examples.ui_check модель.ecs.json папка_отчёта
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

MESSAGES: list[str] = []


def _patch_messages() -> None:
    """Окна сообщений не останавливают проверку: текст пишется в отчёт, на вопрос ответ «Да»."""
    def say(kind):
        def f(_parent, title, text, *a, **k):
            MESSAGES.append(f"{kind}: {title}: {text}")
            return QMessageBox.Yes
        return f
    for kind in ("information", "warning", "critical", "question"):
        setattr(QMessageBox, kind, staticmethod(say(kind)))
    sys.excepthook = lambda t, e, tb: MESSAGES.append("исключение: " + "".join(traceback.format_exception(t, e, tb)))


def _c(z: complex) -> list[float]:
    return [round(z.real, 6), round(z.imag, 6)]


class Check:
    def __init__(self, model: Path, out: Path):
        from energo_calc.ui.shell import App, MainWindow
        self.qa = QApplication.instance() or QApplication([])
        self.out = out
        out.mkdir(parents=True, exist_ok=True)
        self.app = App(Path(tempfile.mkdtemp()) / "check.db")
        self.win = MainWindow(self.app)
        self.win.load_blocks()  # как при обычном запуске: блоки регистрируют окна и пункты меню
        self.win.resize(1600, 1000)
        self.win.show()
        self.model = model
        self.report: dict = {"model": model.name, "block_errors": self.win.block_errors, "steps": {}}

    def shot(self, name: str) -> None:
        self.qa.processEvents()
        self.win.grab().save(str(self.out / f"{name}.png"))

    def step(self, name: str, fn) -> None:
        before = len(MESSAGES)
        try:
            data = fn() or {}
            ok = True
        except Exception:  # ошибка шага не прерывает остальные
            data, ok = {"error": traceback.format_exc()}, False
        self.qa.processEvents()
        data["messages"] = MESSAGES[before:]
        data["ok"] = ok and not any(m.startswith(("исключение", "critical")) for m in data["messages"])
        self.report["steps"][name] = data
        self.shot(name)

    # --- шаги ---
    def open_model(self):
        assert self.win.file_open(str(self.model)), "файл не открылся"
        net = self.app.network
        self.app.show_window("scheme")
        self.app.run("scheme.show_all")
        classes = sorted({b.u_nom for b in net.buses}, reverse=True)
        return {"buses": len(net.buses), "branches": len(net.branches), "generators": len(net.generators),
                "loads": len(net.loads), "classes_kv": classes}

    def power_flow(self):
        self.app.run("calc.pf")
        w = self.app.subwindow("results").widget()
        pf = w.pf
        assert pf is not None and pf.converged, "режим не сошёлся"
        self.pf = pf
        return {"iterations": pf.iterations, "losses": _c(pf.losses),
                "buses": {b: [round(r.u, 6), round(r.angle, 6)] for b, r in pf.buses.items()},
                "branches": {i: [_c(f[0]), _c(f[1])] for i, f in pf.branch_flows.items()}}

    def short_circuit(self):
        net = self.app.network
        w = self.app.show_window("short_circuit").widget()
        w.run_all()
        out = {"all": [[w.all_table.item(r, c).text() for c in range(w.all_table.columnCount())]
                       for r in range(w.all_table.rowCount())]}
        by_class = {}
        for b in net.buses:  # первый узел каждого класса: все виды КЗ через выпадающие списки окна
            by_class.setdefault(b.u_nom, b.id)
        faults = {}
        for u, bid in by_class.items():
            w.bus.setCurrentIndex(w.bus.findData(bid))
            for i in range(w.kind.count()):
                w.kind.setCurrentIndex(i)
                w.run()
                faults[f"{u} кВ узел {bid} {w.kind.currentText()}"] = {
                    w.summary.item(r, 0).text(): w.summary.item(r, 1).text() for r in range(w.summary.rowCount())}
        out["faults"] = faults
        return out

    def losses(self):
        w = self.app.show_window("losses").widget()
        w.calculate()
        assert w.result is not None, "потери не рассчитаны"
        return {"info": w.info.text(), "total": getattr(w.result, "total", None)}

    def weighting(self):
        from PySide6.QtWidgets import QTableWidgetItem
        net = self.app.network
        load = max(net.loads, key=lambda ld: ld.p)
        w = self.app.show_window("weighting").widget()
        t = w.actions_tbl
        t.setRowCount(1)
        for c, v in enumerate([load.bus, "", 0.05 * load.p, 0.02 * load.p, 0, 0, 0, 0]):
            t.setItem(0, c, QTableWidgetItem(str(v)))
        res = w.run(confirm=False)
        assert res is not None, "утяжеление не выполнено"
        return {"bus": load.bus, "steps": res.steps, "k": res.k, "stop": res.stop_reason}

    def dynamics(self):
        w = self.app.show_window("dynamics").widget()
        if w.events.rowCount() == 0:
            w.fill_default()
        w.run()
        assert w.result is not None, w.log.toPlainText()
        return {"log": w.log.toPlainText()[:3000]}

    def run(self) -> dict:
        self.step("01_схема", self.open_model)
        self.step("02_режим", self.power_flow)
        self.step("03_кз", self.short_circuit)
        self.step("04_потери", self.losses)
        self.step("05_динамика", self.dynamics)
        self.step("06_утяжеление", self.weighting)  # последним: меняет исходные данные
        self.report["ok"] = not self.win.block_errors and all(s["ok"] for s in self.report["steps"].values())
        (self.out / "report.json").write_text(json.dumps(self.report, ensure_ascii=False, indent=1,
                                                         default=str), encoding="utf-8")
        self.app.modified = False
        return self.report


def main(argv: list[str]) -> int:
    _patch_messages()
    model = Path(argv[0])
    out = Path(argv[1]) if len(argv) > 1 else Path("ui_check") / model.name.split(".")[0]
    rep = Check(model, out).run()
    for name, s in rep["steps"].items():
        print(("ok    " if s["ok"] else "ОШИБКА") + f" {name}", *s["messages"], s.get("error", ""), sep="\n  ")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
