# energo_calc: памятка для Claude

Цель памятки: тратить меньше токенов. Сначала найди место через grep, потом читай только найденный диапазон строк. Описание папок и пакетов в `README.md`, контракт блоков интерфейса в `energo_calc/ui/README.md`.

## Порядок работы с git
- Основной экземпляр проекта на ПК Мади в этой папке. GitHub `Quasopin/CMM` только копия, репозиторий публичный.
- Правки делаются на ПК. По окончании задачи коммит и `git push` в `Quasopin/CMM`, ветка `main`.
- Не коммитить секреты, автосохранения, кэш, архивы и PDF из `1. ИД/`: список в `.gitignore`.
- Снимок перед большой чисткой: тег и ветка `snapshot-2026-12-04`.

## Что не читать
- `__pycache__/`, `.pytest_cache/`, картинки `screenshots/`, демо-сети `energo_calc/examples/demo_1000.ecs.json` и `demo_2000.ecs.json`.
- `ui_mockup/spec/` большие файлы спецификации: искать grep по номеру раздела.
- PDF из `../1. ИД/` целиком не читать, только нужную страницу.
- `V11/` отдельная программа САПР схем ПС, своя памятка `V11/CLAUDE.md`. Без просьбы не трогать.
- Большие модули `ui/tables/logic.py`, `ui/commands/menu_cmds.py`, `ui/schema/items.py`, `ui/schema/scene.py` не читать целиком: `grep -n "def имя"` и 40–80 строк вокруг.

## Карта модулей energo_calc
Слой обращается только к слоям ниже: `ui` → `statics`, `dynamics`, `shortcircuit`, `losses`, `db` → `core`.
- `core/` — `model.py` `Network` и элементы, `results.py`, `io_json.py` формат `.ecs.json`, `calc_settings.py`, `io_energycs.py` заглушка обмена с EnergyCS.
- `statics/` — `newton.py` режим, `weighting.py` утяжеление, `feeders.py` и `feeder_daily.py` фидеры.
- `dynamics/` — `simulate` и `ybus.py` матрица Y и `Factor` на LU.
- `shortcircuit/` — КЗ `ScModel`; `losses/` — потери ЭЭ и приказ 326; `db/` — SQLite, справочники `catalog_data.py`, `dynamics_data.py`, `ugo_data.py`; `catalog_xlsx.py` справочник одной книгой Excel, лист на вид элемента; `catalog_web.py` пополнение из ГОСТ и каталогов с источником у записи.
- `ui/` — блоки подключаются через `register(app)`:
  - `shell` главное окно, вкладки, меню `menus.py`, `context.py` класс `App`;
  - `schema` редактор схемы: `scene.py`, `items.py`, `labels.py`, `symbols.py`, `ops.py` отмена и вставка, `editor.py` окно и клавиши `HOTKEYS`, `coloring.py` и `colors.py` раскраска;
  - `tables` таблицы исходных данных: `logic.py` столбцы без Qt, `grid.py` Excel-поведение и импорт xlsx, `forms.py`, `panel.py` параметры элемента;
  - `results` окна результатов режима и динамики; `shortcircuit` окно КЗ; `losses` окно потерь; `navigator` дерево модели; `export` DXF, SVG, PDF;
  - `tools` утяжеление, справочник, заметки, фидеры, параметры расчёта; `commands` остальные пункты меню, загружается последним;
  - `theme.py` светлая и тёмная тема, `compact.py` плотные таблицы.
- `examples/` — `mustang.py` эталон ПК «МУСТАНГ», `demo.py` демо-сети.

## Проверка
- Программа: `python -m energo_calc.ui.shell` из папки `Main project`. Не запускать после каждой правки, одна общая проверка в конце.
- Тесты: `python -m pytest energo_calc/tests`. При правке только графики и интерфейса хватает `test_schema.py`, `test_navigator_export.py`, `test_ui_shell.py`; полный набор при правке расчётов.
- Оформление: строка до 120 знаков.

## Принятые правила
- Расчёты не меняют `Network`. Единицы кВ, МВт, Мвар, Ом, мкСм, с. Новые параметры в `extra`, формат файла не меняется.
- После правки модели `app.mark_modified()`, после расчёта `app.set_results(...)`.
- Интерфейс: без скобок в подписях, цвета называются словами.
- Логику, функции и данные не удалять и не ломать. Правки ограничивать тем, что просили.
