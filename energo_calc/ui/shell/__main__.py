"""Запуск оболочки: python -m energo_calc.ui.shell или pythonw без окна консоли.

Без консоли вывод и ошибки старта пишутся в лог ~/.energo_calc/energo_calc.log,
а при сбое старта показывается окно с сообщением.
"""

import sys
import traceback
from datetime import datetime
from pathlib import Path

LOG = Path.home() / ".energo_calc" / "energo_calc.log"
LOG_MAX = 1_000_000  # байт, больший лог начинается заново


def _open_log():
    LOG.parent.mkdir(exist_ok=True)
    mode = "w" if LOG.exists() and LOG.stat().st_size > LOG_MAX else "a"
    f = open(LOG, mode, encoding="utf-8", buffering=1)
    f.write(f"\n=== запуск {datetime.now():%Y-%m-%d %H:%M:%S}\n")
    return f


def _show_error(text: str) -> None:
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication(sys.argv)  # noqa: F841
        QMessageBox.critical(None, "ЭнергоРасчёт", f"Программа не запустилась.\n\n{text}\n\nПодробности в файле\n{LOG}")
    except Exception:
        pass


def run() -> int:
    no_console = sys.stdout is None or sys.stderr is None or Path(sys.executable).stem.lower() == "pythonw"
    if no_console:
        try:
            log = _open_log()
            sys.stdout = sys.stderr = log

            def hook(kind, value, tb):  # ошибки в обработчиках Qt тоже в лог, программа работает дальше
                log.write(f"{datetime.now():%H:%M:%S} ")
                traceback.print_exception(kind, value, tb, file=log)
            sys.excepthook = hook
        except OSError:
            pass
    try:
        from .window import main
        return main()
    except Exception as e:
        traceback.print_exc()
        if no_console:
            _show_error(f"{type(e).__name__}: {e}")
        return 1


sys.exit(run())
