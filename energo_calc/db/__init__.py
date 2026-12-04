"""База SQLite: заметки к проекту и элементам, важные отметки, справочник оборудования.

Заметка ссылается на объект строкой: `project` для всего проекта, `bus:3`, `branch:7`, `gen:2`, `load:5`.
Справочник УГО: размеры условных обозначений по ГОСТ в мм, таблица ugo.
Справочник: ref вида `line:АС-120/19-110`, `trafo:ТДН-16000/110`, `gen:ТВФ-63-2`; params — JSON с полями модели.
Единицы справочника: Ом/км, мкСм/км, А, МВА, кВ, %, кВт, о.е. на s_nom, с.
Выгрузка и загрузка справочника одной книгой Excel: catalog_xlsx.py. Пополнение из ГОСТ и каталогов: catalog_web.py.
"""

import json
import math
import zlib
import sqlite3
from datetime import datetime
from pathlib import Path

from .catalog_data import TYPICAL_CATALOG
from .catalog_web import WEB_CATALOG
from .dynamics_data import DYNAMIC_CATALOG, GEN_DYNAMICS
from .ugo_data import UGO

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, project TEXT, object TEXT, text TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS catalog(ref TEXT PRIMARY KEY, kind TEXT, name TEXT, params TEXT);
CREATE TABLE IF NOT EXISTS ugo(key TEXT PRIMARY KEY, name TEXT, gost TEXT, mm TEXT, rule TEXT, found INTEGER);
"""
# Колонки, добавленные к notes после первой версии схемы; старые файлы дополняются при открытии
_NOTE_COLUMNS = {"important": "INTEGER NOT NULL DEFAULT 0", "tag": "TEXT NOT NULL DEFAULT ''", "updated": "TEXT"}
KINDS = ("line", "trafo", "gen", "exc", "gov", "load", "motor", "norm", "reactor", "bsk")
DYNAMICS_VERSION = 2  # версия дополнений справочника в PRAGMA user_version: 1 dynamics_data, 2 catalog_web
PROJECT = "project"  # объект заметки для проекта в целом


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str | Path, seed: bool = True):
        """Открывает или создаёт файл базы по SCHEMA. seed: при пустом справочнике заполнить типовыми данными."""
        self.path = Path(path)
        self.con = sqlite3.connect(self.path)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)
        have = {r["name"] for r in self.con.execute("PRAGMA table_info(notes)")}
        for col, decl in _NOTE_COLUMNS.items():
            if col not in have:
                self.con.execute(f"ALTER TABLE notes ADD COLUMN {col} {decl}")
        self.con.execute("CREATE INDEX IF NOT EXISTS notes_obj ON notes(project, object)")
        self.con.commit()
        if seed and not self.con.execute("SELECT 1 FROM catalog LIMIT 1").fetchone():
            self.seed_catalog()
        if seed:
            self.seed_dynamics()
        self.number_catalog()
        self.seed_ugo()

    # ---------- условные графические обозначения ----------
    def seed_ugo(self, overwrite: bool = False) -> int:
        """Размеры УГО по ГОСТ ЕСКД из ugo_data; без overwrite правки пользователя не затираются."""
        n = 0
        for key, u in UGO.items():
            verb = "INSERT OR REPLACE" if overwrite else "INSERT OR IGNORE"
            cur = self.con.execute(f"{verb} INTO ugo(key, name, gost, mm, rule, found) VALUES(?,?,?,?,?,?)",
                                   (key, u["name"], u["gost"], json.dumps(u["mm"]), u["rule"], int(u["found"])))
            n += cur.rowcount
        self.con.commit()
        return n

    def ugo(self, key: str | None = None) -> list[dict]:
        """Записи справочника УГО: все или одна по ключу trafo2, reactor, machine и т.д."""
        q, args = ("SELECT * FROM ugo WHERE key=?", (key,)) if key else ("SELECT * FROM ugo ORDER BY key", ())
        return [{"key": r["key"], "name": r["name"], "gost": r["gost"], "mm": json.loads(r["mm"]),
                 "rule": r["rule"], "found": bool(r["found"])} for r in self.con.execute(q, args)]

    def number_catalog(self) -> None:
        """Каждой записи справочника постоянный код изделия: вид элемента в тысячах и номер, 1001, 2001, 3001."""
        rows = self.con.execute("SELECT * FROM catalog ORDER BY kind, name").fetchall()
        used = {json.loads(r["params"]).get("code") for r in rows}
        changed = False
        for r in rows:
            params = json.loads(r["params"])
            if params.get("code"):
                continue
            base = CODE_GROUPS.get(r["kind"], 15) * 1000
            n = base + 1
            while n in used:
                n += 1
            params["code"] = n
            used.add(n)
            self.con.execute("UPDATE catalog SET params=? WHERE ref=?", (json.dumps(params, ensure_ascii=False),
                                                                        r["ref"]))
            changed = True
        if changed:
            self.con.commit()

    def close(self) -> None:
        self.con.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # --- заметки ---

    def add_note(self, project: str, obj: str, text: str, important: bool = False, tag: str = "") -> int:
        """Добавляет заметку, возвращает id."""
        cur = self.con.execute(
            "INSERT INTO notes(project, object, text, created, important, tag) VALUES(?,?,?,?,?,?)",
            (project, obj or PROJECT, text, _now(), int(important), tag),
        )
        self.con.commit()
        return cur.lastrowid

    def notes(self, project: str, obj: str | None = None, important_only: bool = False, text: str = "",
              tag: str | None = None) -> list[dict]:
        """Заметки проекта или одного объекта; фильтры по важности, тексту и метке. Важные идут первыми."""
        sql, args = "SELECT * FROM notes WHERE project=?", [project]
        if obj is not None:
            sql += " AND object=?"
            args.append(obj)
        if important_only:
            sql += " AND important=1"
        if text:
            sql += " AND text LIKE ?"
            args.append(f"%{text}%")
        if tag is not None:
            sql += " AND tag=?"
            args.append(tag)
        rows = self.con.execute(sql + " ORDER BY important DESC, id", args)
        return [{**dict(r), "important": bool(r["important"])} for r in rows]

    def note(self, note_id: int) -> dict | None:
        r = self.con.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()
        return {**dict(r), "important": bool(r["important"])} if r else None

    def update_note(self, note_id: int, text: str | None = None, tag: str | None = None,
                    obj: str | None = None) -> bool:
        """Меняет текст, метку или объект заметки. False, если заметки нет."""
        sets, args = [], []
        for col, val in (("text", text), ("tag", tag), ("object", obj)):
            if val is not None:
                sets.append(f"{col}=?")
                args.append(val)
        if not sets:
            return self.note(note_id) is not None
        cur = self.con.execute(f"UPDATE notes SET {', '.join(sets)}, updated=? WHERE id=?", (*args, _now(), note_id))
        self.con.commit()
        return cur.rowcount > 0

    def mark_important(self, note_id: int, important: bool = True) -> bool:
        """Отмечает заметку как важный момент или снимает отметку."""
        cur = self.con.execute("UPDATE notes SET important=?, updated=? WHERE id=?", (int(important), _now(), note_id))
        self.con.commit()
        return cur.rowcount > 0

    def important(self, project: str) -> list[dict]:
        """Все важные моменты проекта."""
        return self.notes(project, important_only=True)

    def delete_note(self, note_id: int) -> bool:
        cur = self.con.execute("DELETE FROM notes WHERE id=?", (note_id,))
        self.con.commit()
        return cur.rowcount > 0

    def rename_object(self, project: str, old: str, new: str) -> int:
        """Переносит заметки при перенумерации элемента, например bus:3 → bus:5. Возвращает число заметок."""
        cur = self.con.execute("UPDATE notes SET object=? WHERE project=? AND object=?", (new, project, old))
        self.con.commit()
        return cur.rowcount

    def objects_with_notes(self, project: str) -> dict[str, int]:
        """Объекты проекта с числом заметок, для значков на схеме."""
        rows = self.con.execute("SELECT object, COUNT(*) n FROM notes WHERE project=? GROUP BY object", (project,))
        return {r["object"]: r["n"] for r in rows}

    # --- справочник ---

    def catalog_put(self, ref: str, kind: str, name: str, params: dict) -> None:
        """Добавляет или обновляет запись справочника. kind: line, trafo, gen."""
        if kind not in KINDS:
            raise ValueError(f"kind должен быть одним из {KINDS}: {kind}")
        old = self.con.execute("SELECT params FROM catalog WHERE ref=?", (ref,)).fetchone()
        if old and not params.get("code") and json.loads(old["params"]).get("code"):
            params = {**params, "code": json.loads(old["params"])["code"]}  # связь объектов с записью не теряется
        self.con.execute(
            "INSERT OR REPLACE INTO catalog(ref, kind, name, params) VALUES(?,?,?,?)",
            (ref, kind, name, json.dumps(params, ensure_ascii=False)),
        )
        self.con.commit()
        if not params.get("code"):
            self.number_catalog()

    def catalog_get(self, ref: str) -> dict | None:
        """Запись по catalog_ref модели: код изделия числом или прежняя строковая ссылка."""
        if str(ref).strip().isdigit():
            return self.catalog_by_code(int(ref))
        r = self.con.execute("SELECT * FROM catalog WHERE ref=?", (ref,)).fetchone()
        return self._entry(r) if r else None

    def catalog_by_code(self, code: int) -> dict | None:
        """Связь объекта модели с записью справочника идёт по коду изделия."""
        for r in self.con.execute("SELECT * FROM catalog"):
            e = self._entry(r)
            if e["code"] == int(code):
                return e
        return None

    def catalog_find(self, kind: str, text: str = "") -> list[dict]:
        """Поиск в справочнике по виду и названию, без учёта регистра."""
        rows = self.con.execute("SELECT * FROM catalog WHERE kind=? ORDER BY name", (kind,))
        t = text.casefold()
        return [self._entry(r) for r in rows if t in r["name"].casefold()]

    def catalog_delete(self, ref: str) -> bool:
        cur = self.con.execute("DELETE FROM catalog WHERE ref=?", (ref,))
        self.con.commit()
        return cur.rowcount > 0

    def seed_catalog(self, overwrite: bool = False) -> int:
        """Заполняет справочник типовыми данными. Без overwrite правки пользователя не затираются."""
        n = 0
        for ref, kind, name, params in TYPICAL_CATALOG + DYNAMIC_CATALOG + WEB_CATALOG:
            params = {**GEN_DYNAMICS.get(ref, {}), **params}
            if overwrite or self.catalog_get(ref) is None:
                self.catalog_put(ref, kind, name, params)
                n += 1
        return n

    def seed_dynamics(self) -> int:
        """Один раз на базу дополняет справочник данными для динамики: новые записи и недостающие параметры
        генераторов. Значения пользователя не меняются, удалённые записи не возвращаются."""
        if self.con.execute("PRAGMA user_version").fetchone()[0] >= DYNAMICS_VERSION:
            return 0
        n = 0
        added = DYNAMIC_CATALOG if self.con.execute("PRAGMA user_version").fetchone()[0] < 1 else []
        for ref, kind, name, params in added + WEB_CATALOG:
            if self.catalog_get(ref) is None:
                self.catalog_put(ref, kind, name, params)
                n += 1
        for ref, extra in GEN_DYNAMICS.items():
            e = self.catalog_get(ref)
            if e and any(k not in e["params"] for k in extra):
                self.catalog_put(ref, e["kind"], e["name"], {**extra, **e["params"]})
                n += 1
        self.con.execute(f"PRAGMA user_version = {DYNAMICS_VERSION}")
        self.con.commit()
        return n

    @staticmethod
    def _entry(r) -> dict:
        params = json.loads(r["params"])
        return {"ref": r["ref"], "kind": r["kind"], "name": r["name"], "params": params,
                "code": product_code(r["ref"], r["kind"], params)}


CODE_GROUPS = {"line": 1, "trafo": 2, "gen": 3, "exc": 4, "gov": 5, "load": 6, "motor": 7, "norm": 8, "reactor": 9, "bsk": 10}


def product_code(ref: str, kind: str, params: dict) -> int:
    """Код изделия из params["code"]; запись без кода получает номер в number_catalog."""
    if params.get("code"):
        return int(params["code"])
    return (CODE_GROUPS.get(kind, 15) << 24) | (zlib.crc32(ref.encode("utf-8")) & 0xFFFFFF)


# --- пересчёт паспортных данных в параметры ветви и генератора модели ---


def line_rxb(params: dict, length_km: float, circuits: int = 1) -> dict:
    """Параметры ЛЭП для Branch: r, x в Ом, b в мкСм. Параллельные цепи учитываются."""
    return {
        "r": params["r0"] * length_km / circuits,
        "x": params["x0"] * length_km / circuits,
        "b": params["b0"] * length_km * circuits,
    }


def trafo_rxgb(params: dict) -> dict:
    """Двухобмоточный трансформатор, приведение к стороне ВН: r, x в Ом, g, b в мкСм, ratio = Uвн/Uнн."""
    s, u = params["s_nom"], params["u_hv"]
    r = params["pk"] * u**2 / s**2 / 1000
    z = params["uk"] * u**2 / (100 * s)
    return {
        "r": r,
        "x": math.sqrt(max(z**2 - r**2, 0.0)),
        "g": params["px"] / u**2 * 1000,
        "b": params["ix"] * s / (100 * u**2) * 1e6,
        "ratio": u / params["u_lv"],
    }


def gen_fields(params: dict) -> dict:
    """Поля Generator из записи справочника; прочие параметры машины уходят в extra."""
    main = {"s_nom": params["s_nom"], "xd1": params["xd1"], "h": params["h"]}
    extra = {k: v for k, v in params.items() if k not in main and k not in ("p_nom", "cos_phi", "u_nom", "type")}
    return {**main, "p": params["p_nom"], "extra": extra}


def trafo3_star(params: dict) -> dict:
    """Трёхобмоточный трансформатор или автотрансформатор схемой звезды, приведение к стороне ВН.

    Лучи hv, mv, lv: r, x в Ом и ratio. uk лучей из uk пар ВН-СН, ВН-НН, СН-НН на Sном; Pк по паре ВН-СН делится
    поровну на лучи ВН и СН, НН берёт столько же. Шунт намагничивания g, b ставится на луч ВН, его начало — шина ВН.
    Луч ВН идёт от шины ВН к звезде с ratio 1, лучи СН и НН — от звезды к шинам, ratio = Uвн/Uсн и Uвн/Uнн.
    Отрицательное x луча СН у автотрансформаторов сохраняется, как в справочниках.
    """
    s, u = params["s_nom"], params["u_hv"]
    hm, hl, ml = params["uk_hm"], params["uk_hl"], params["uk_ml"]
    uk = {"hv": (hm + hl - ml) / 2, "mv": (hm + ml - hl) / 2, "lv": (hl + ml - hm) / 2}
    r = params["pk"] * u**2 / (2 * s**2) / 1000
    out = {}
    for k, ratio in (("hv", 1.0), ("mv", u / params["u_mv"]), ("lv", u / params["u_lv"])):
        x = uk[k] * u**2 / (100 * s)
        out[k] = {"r": r, "x": x if abs(x) > 0.01 else 0.01, "ratio": ratio}
    out["hv"]["g"] = params["px"] / u**2 * 1000
    out["hv"]["b"] = params["ix"] * s / (100 * u**2) * 1e6
    return out
