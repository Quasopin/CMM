"""Экспорт таблиц результатов в CSV и отчёт HTML, который открывается в Word и браузере."""

import csv
import html
from pathlib import Path

from .tables import Table


def fmt(v, digits: int = 3) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        text = f"{v:.{digits}f}"
        text = text.rstrip("0").rstrip(".") if "." in text else text  # 115,000 как 115, 8760 без точки не режется
        return "0" if text in ("-0", "") else text.replace(".", ",")
    return str(v)


def table_to_csv(table: Table, path: str | Path) -> None:
    """CSV с разделителем точка с запятой и BOM, чтобы Excel открывал кириллицу и запятые."""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(table.columns)
        for row in table.rows:
            w.writerow([fmt(v) for v in row])


def report_html(title: str, tables: list[Table], protocol: str = "") -> str:
    parts = ["<!DOCTYPE html><html><head><meta charset='utf-8'>",
             f"<title>{html.escape(title)}</title>",
             "<style>body{font-family:Arial;font-size:10pt}table{border-collapse:collapse;margin-bottom:16px}"
             "th,td{border:1px solid gray;padding:2px 6px}th{background:lightgray}td{text-align:right}"
             "td.t{text-align:left}</style></head><body>",
             f"<h1>{html.escape(title)}</h1>"]
    if protocol:
        parts.append(f"<h2>Протокол</h2><pre>{html.escape(protocol)}</pre>")
    for t in tables:
        parts.append(f"<h2>{html.escape(t.title)}</h2><table><tr>")
        parts += [f"<th>{html.escape(c)}</th>" for c in t.columns]
        parts.append("</tr>")
        for row in t.rows:
            parts.append("<tr>" + "".join(
                f"<td class='t'>{html.escape(fmt(v))}</td>" if isinstance(v, str) else f"<td>{html.escape(fmt(v))}</td>"
                for v in row) + "</tr>")
        parts.append("</table>")
    parts.append("</body></html>")
    return "".join(parts)


def save_report(path: str | Path, title: str, tables: list[Table], protocol: str = "") -> None:
    Path(path).write_text(report_html(title, tables, protocol), encoding="utf-8")


def series_to_csv(t: list[float], series: dict[str, list[float]], path: str | Path) -> None:
    keys = sorted(series)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["t, с"] + keys)
        for i, ti in enumerate(t):
            w.writerow([fmt(ti, 4)] + [fmt(series[k][i], 5) for k in keys])
