# energo_calc, ЭнергоРасчёт

Расчёт установившегося режима, токов КЗ, динамики и потерь электроэнергии в одной программе на одной модели сети, без переноса данных между расчётами. Интерфейс по образцу EnergyCS: схема, таблицы исходных данных как в Excel, заметки к проекту и объектам, справочник оборудования.

## Запуск
- `Запуск energo_calc.bat` или `Запуск energo_calc.vbs`: без окна консоли, ошибки старта в `%USERPROFILE%\.energo_calc\energo_calc.log`. С консолью: `Запуск energo_calc.bat /console`.
- Из папки `Main project`: `python -m energo_calc.ui.shell [файл.ecs.json]`.
- Пакеты: PySide6, scipy, numpy, openpyxl, matplotlib. ezdxf нужен только для экспорта схемы в DXF, SVG и PDF работают без него.

## Папки
| Папка | Что внутри |
|---|---|
| `energo_calc/` | программа, описание пакетов ниже |
| `energo_calc/examples/` | пример ПК «МУСТАНГ» и демо-сети на 10, 1000 и 2000 узлов, описание в `examples/README.md` |
| `energo_calc/tests/` | тесты unittest и pytest |
| `sandbox_stress_test/` | стресс-тест расчёта режима на растущей сети, итог в `report.md` |
| `ui_mockup/` | макет интерфейса `index.html`, спецификация окон `spec/` и список функций `functions.md` |
| `screenshots/` | снимки окон программы |
| `V11/` | отдельная программа: САПР схем ПС и сетей, своя памятка `V11/CLAUDE.md` |

## Пакеты energo_calc
Слой обращается только к слоям ниже: `ui` → `statics`, `dynamics`, `shortcircuit`, `losses`, `db` → `core`.

- `core` — модель и файлы:
  - `model.py` `Network`, `Bus`, `Branch`, `Generator`, `Load`; одни данные для статики и динамики, параметры машин и нагрузок в тех же объектах;
  - `results.py` `PowerFlowResult`, `DynamicResult`, `Event`;
  - `io_json.py` формат `.ecs.json` с полями `format`, `version`, `network`; неизвестные поля игнорируются, файл новой версии отклоняется;
  - `calc_settings.py` параметры расчётов в `Network.extra["calc"]`;
  - `io_energycs.py` обмен с EnergyCS, пока только интерфейс до получения образцов файлов.
- `statics` — `newton.py` `solve_power_flow` методом Ньютона–Рафсона на `scipy.sparse`; `weighting.py` утяжеление; `feeders.py` и `feeder_daily.py` фидеры, режим по отпуску в фидер, Umin-Umax по суточным графикам.
- `dynamics` — `simulate`: электромеханические переходные процессы, классическая модель и модель с E'' и АРВ; `ybus.py` матрица проводимостей и разложение LU.
- `shortcircuit` — токи КЗ методом симметричных составляющих по ГОСТ Р 52735 и IEC 60909.
- `losses` — потери электроэнергии за период, балансы по районам и фидерам, технологические потери по приказу 326.
- `db` — `Database` на SQLite в `~/.energo_calc/energo.db`: заметки к проекту и объектам, важные отметки, справочник оборудования `catalog_data.py`, данные динамики `dynamics_data.py`, УГО `ugo_data.py`. Пересчёт записи справочника в параметры модели: `line_rxb`, `trafo_rxgb`, `gen_fields`.
- `ui` — интерфейс на PySide6, блоки и их контракт описаны в `energo_calc/ui/README.md`.

## Контракты
1. Расчёты не меняют `Network`.
2. Единицы: кВ, МВт, Мвар, Ом, мкСм, с; параметры машин в о.е. на `s_nom`.
3. Ключи рядов динамики: `gen:<id>:delta`, `gen:<id>:omega`, `bus:<id>:u`.
4. Новые параметры моделей кладутся в `extra`, формат файла при этом не меняется.

## Проверка
Из папки `Main project`: `python -m pytest energo_calc/tests`. Тестам с окнами нужен `QT_QPA_PLATFORM=offscreen`, они ставят его сами.
