# energo_calc

Статика и динамика энергосистемы в одной программе, без переноса данных между расчётами.

## Слои
Слой обращается только к слоям ниже: `ui` → `statics`, `dynamics`, `db` → `core`.

- `core/model.py` — `Network`, `Bus`, `Branch`, `Generator`, `Load`. Одни данные для статики и динамики: динамические параметры машин и нагрузок лежат в тех же объектах.
- `core/results.py` — `PowerFlowResult`, `DynamicResult`, `Event`.
- `core/io_json.py` — свой формат `.ecs.json`, поля `format`, `version`, `network`. Неизвестные поля при чтении игнорируются, новая версия файла отклоняется.
- `core/io_energycs.py` — импорт и экспорт EnergyCS, заглушка до получения образцов файлов.
- `statics` — `solve_power_flow`: `Network` → `PowerFlowResult`.
- `dynamics` — `simulate`: `Network` + `PowerFlowResult` + `list[Event]` → `DynamicResult`.
- `db` — `Database` на SQLite: заметки к проекту `project` и объектам `bus:3`, `branch:7`, отметка важных моментов, справочник проводов, трансформаторов и генераторов с типовыми данными `db/catalog_data.py`; модель ссылается на запись через `catalog_ref`, пересчёт в параметры модели: `line_rxb`, `trafo_rxgb`, `gen_fields`.

## Контракты
1. Расчёты не меняют `Network`.
2. Единицы: кВ, МВт, Мвар, Ом, мкСм, с; параметры машин в о.е. на `s_nom`.
3. Ключи рядов динамики: `gen:<id>:delta`, `gen:<id>:omega`, `bus:<id>:u`.
4. Новые параметры моделей кладутся в `extra`, формат файла при этом не меняется.

## Проверка
`python -m unittest energo_calc.tests.test_io_json energo_calc.tests.test_db` из папки `Main project`.
