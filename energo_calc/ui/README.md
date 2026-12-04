# energo_calc.ui: контракт блоков интерфейса

Запуск: `python -m energo_calc.ui.shell [файл.ecs.json]` из папки `Main project`. Нужен PySide6.

## Блоки
`shell` оболочка, `schema` схема, `tables` таблицы исходных данных, `results` результаты режима и динамики, `shortcircuit` КЗ, `losses` потери ЭЭ, `navigator` дерево модели, `export` экспорт схемы, `tools` утяжеление, справочник, заметки, фидеры и параметры расчёта, `commands` остальные пункты меню. Общие модули: `theme.py` темы, `compact.py` плотные таблицы.

## Как подключается блок
Блок лежит в своей папке `energo_calc/ui/<блок>/`. Оболочка при старте импортирует каждый подпакет `energo_calc.ui.*`, кроме `shell`, и вызывает его функцию:

```python
def register(app):  # app: energo_calc.ui.shell.App
    app.register_window("nodes", "Исходные данные по узлам", NodesTable, action_id="data.nodes")
    app.set_handler("svc.notes", lambda: open_notes(app))
```

Ошибка в блоке не роняет программу: блок пропускается, имя видно в строке состояния. Чужие папки и `shell` не правят; не хватает чего-то в оболочке, просить владельца shell.

## Что даёт app
| Имя | Что это |
|---|---|
| `app.network` | текущая `core.model.Network`, одна для статики и динамики |
| `app.path` | `Path` файла модели или `None` |
| `app.database` | `db.Database`, файл `~/.energo_calc/energo.db` |
| `app.project_key` | ключ проекта для заметок: путь файла или имя несохранённой модели |
| `app.pf_result`, `app.dyn_result` | последние `PowerFlowResult` и `DynamicResult` или `None` |
| `app.events` | список `core.results.Event` для динамики |
| `app.selection` | выделенный объект строкой `bus:3`, `branch:7`, `gen:2`, `load:5` или пусто |
| `app.area` | `TabArea` вкладки окон, `app.window` главное окно, `app.settings` `QSettings` |

Методы:
- `app.mark_modified()` после любой правки `Network`: ставит звёздочку в заголовке, сбрасывает результаты.
- `app.set_results(pf=..., dyn=...)` после расчёта.
- `app.select("bus:3")` при выделении объекта в схеме или таблице.
- `app.register_window(key, title, factory, action_id=None)` окно-одиночка, `factory(app) -> QWidget`.
- `app.show_window(key)` открыть или поднять окно, вернёт вкладку `TabPage` с методом `widget()` или `None`.
- `app.add_subwindow(widget)` окно, которых может быть несколько.
- `app.set_handler(action_id, fn)` обработчик пункта меню, `fn()` без аргументов. Состояние переключателя читать через `app.action(id).isChecked()`.
- `app.add_action(menu_id, action_id, text, shortcut="", fn=None, checkable=False)` новый пункт в конец меню.
- `app.action(action_id)` сам `QAction`, например чтобы делать его серым.
- `app.status(text)` сообщение в строке состояния.

Все пункты меню имеют обработчики. Пункт без обработчика, например новый, показывает «в разработке».

Сигналы: `network_replaced` новая модель после создать, открыть, закрыть; `network_changed` после `mark_modified`; `results_changed`; `selection_changed(str)`. Окна обязаны перечитывать данные по `network_replaced`, так как объект `Network` меняется.

## Типы окон
У виджета окна свойство `window_kind`: `"scheme"` или `"table"`, например `self.setProperty("window_kind", "table")`. По нему меню Правка показывает набор для схемы или для таблицы, и клавиши Ctrl+A, Ctrl+T, Ctrl+V работают по-разному.

## Ключи окон для размещения
Размещение окон Alt+W расставляет окна по ключам: `scheme` схема, `node_form` и `branch_form` формы узла и ветви, `nodes`, `branches`, `equipment`, `areas`, `feeders` таблицы. Блок, отвечающий за окно, регистрирует его под этим ключом. По умолчанию при старте «Схема, справа параметры».

## Пункты меню
Полный список с клавишами в `shell/menus.py`. Меню: `file`, `edit`, `scheme`, `data`, `res`, `calc`, `feed`, `meas`, `svc`, `cat`, `win`, `help`.

Оболочка сама делает: `file.new`, `file.open`, `file.save`, `file.save_as`, `file.close`, `file.exit`, `win.layout`, `win.restore`, `help.about`, `calc.pf` простой расчёт режима, блок статики может заменить его своим `set_handler`.

Основные id для блоков:
- Данные: `data.general`, `data.objects`, `data.nodes`, `data.branches`, `data.switches`, `data.slack`, `data.sources`, `data.areas`, `data.taps`, `data.line_sections`, `data.weight_general`, `data.weight_actions`, `data.weight_control`.
- Схема: `scheme.add_node`, `scheme.add_branch`, `scheme.edit_mode`, `scheme.results`, `scheme.view`, `scheme.shown_params`, `scheme.show_all`.
- Правка: `edit.undo`, `edit.redo`, `edit.delete`, `edit.copy`, `edit.paste`, `edit.find`, `edit.find_next`, `edit.table_form`, `edit.select_all`, `edit.copy_to_file`, `edit.coloring`.
- Результаты: `res.objects`, `res.nodes`, `res.branches`, `res.node_branches`, `res.umin_umax`, `res.balance`, `res.losses`, `res.area_levels`, `res.area_flows`.
- Расчёт, своё меню: `calc.pf` F9, `calc.pf_settings`, `calc.dyn_events` Shift+F9, `calc.dyn_run` Ctrl+F5, `calc.dyn_plots` Ctrl+F6, `calc.dyn_settings`.
- Сервис: `svc.notes` Shift+Ctrl+N, `svc.important` Shift+Ctrl+M, `svc.journal`, `svc.check`, `svc.model_info`, `svc.options`.
- Справочник: `cat.contents` Alt+S, `cat.load_curves`, `cat.external`.
- Фидеры `feed.*`, замеры `meas.*`.

Конфликты клавиш прототипа разрешены: Восстановление порядка Shift+Alt+W, Копировать во внешний справочник Shift+Ctrl+E.

## Дерево модели, слои, раскраска, экспорт
- `navigator`: панель «Дерево модели» слева, пункт `win.navigator`. Группы: районы по `bus.extra["region"]`, классы напряжения, подсхемы по связности, фидеры из окна фидеров или `network.extra["feeders"]`, выключатели. Щелчок вызывает `app.select`, двойной щелчок открывает схему.
- `schema`: слои `scheme.layer_geometry`, `scheme.layer_labels`, `scheme.layer_results`; раскраска `scheme.color_voltage`, `scheme.color_loading` по Кз = I / `extra["i_dop"]`, `scheme.color_islands`, `scheme.color_switches`, `scheme.color_none`; `edit.coloring` Ctrl+F9 показывает их списком. Ветвь `kind="switch"` рисуется квадратом, инструмент «Выключатель». Расчёт цветов без Qt в `schema/coloring.py`.
- `export`: `file.export` сохраняет схему в DXF через ezdxf со слоями Геометрия, Подписи, Результаты, а также в SVG и PDF. Для DXF нужен пакет ezdxf, без него работают SVG и PDF.

## Таблицы исходных данных как в Excel
- Все таблицы, включая генераторы, нагрузки, двигатели и реакторы, открываются строками; Ctrl+T переключает карточку записи.
- Выделение блоком, Ctrl+C и Ctrl+V обмениваются с Excel текстом с табуляцией; строки за концом таблицы добавляются без диалога выбора узла. Одно значение вставляется во все выделенные ячейки.
- Enter вниз, Tab вправо, Del очищает ячейки, Ctrl+D заполняет вниз, Ctrl+Delete удаляет строки.
- Кнопки «Импорт из Excel» и «Экспорт в Excel» в панели таблицы, файл xlsx через openpyxl. Строки сопоставляются по столбцу Номер, столбцы по заголовкам. Логика без Qt в `tables/grid.py`.
