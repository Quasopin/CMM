"""Главное меню и панель инструментов как данные. Пункт: (id, текст, клавиша, флаги); "-" разделитель; ("sub", текст, [пункты]) подменю.

Флаги: "check" переключатель. Правка собирается из двух наборов по типу активного окна: схема или таблица.
"""

FILE = [
    ("file.new", "Создать...", "Ctrl+N", ""),
    ("file.open", "Открыть...", "Ctrl+O", ""),
    ("file.save", "Сохранить", "Ctrl+S", ""),
    ("file.save_as", "Сохранить как...", "", ""),
    ("file.close", "Закрыть", "", ""),
    "-",
    ("file.compare", "Сравнить с...", "Alt+X", ""),
    ("file.import", "Импорт", "", ""),
    ("file.export", "Экспорт", "", ""),
    ("file.restore", "Восстановить", "", ""),
    ("file.save_template", "Сохранить в качестве шаблона модели", "", ""),
    "-",
    ("file.print", "Печать...", "Ctrl+P", ""),
    ("file.stamp", "Параметры для штампа", "Ctrl+B", ""),
    "-",
    ("file.exit", "Выход", "Alt+F4", ""),
]

EDIT_SCHEME = [
    ("edit.undo", "Отменить", "Ctrl+Z", ""),
    ("edit.redo", "Повторить", "Ctrl+Y", ""),
    ("edit.delete", "Удалить", "Del", ""),
    ("edit.change", "Изменить", "Ctrl+E", ""),
    ("edit.copy", "Копировать", "Ctrl+C", ""),
    ("edit.paste", "Вставить", "Ctrl+V", ""),
    ("edit.duplicate", "Дублировать	Ctrl+D", "", ""),  # клавиша действует в окне схемы
    ("edit.select_all", "Выделить всё", "Ctrl+A", ""),
    ("edit.frame", "Выделить в рамку", "", ""),
    ("edit.paste_file", "Вставить из файла", "", ""),
    ("edit.add_text", "Добавить текст", "Ctrl+T", ""),
    "-",
    ("edit.rotate_cw", "Повернуть по часовой", "Ctrl+R", ""),  # и R в окне схемы
    ("edit.rotate_ccw", "Повернуть против часовой	Shift+R", "", ""),  # клавиша действует в окне схемы
    ("edit.flip_h", "Отразить по горизонтали	H", "", ""),  # клавиша действует в окне схемы
    ("edit.flip_v", "Отразить по вертикали	V", "", ""),  # клавиша действует в окне схемы
    "-",
    ("edit.copy_to_file", "Копировать в файл", "", ""),
    ("edit.to_cad", "Передать в NanoCAD", "", ""),
    "-",
    ("edit.find", "Найти", "Ctrl+F", ""),
    ("edit.find_next", "Найти ещё", "Ctrl+L", ""),
    ("edit.coloring", "Расцветка", "Ctrl+F9", ""),
    ("edit.tracing", "Калька", "Ctrl+K", "check"),
    ("edit.refresh", "Обновить", "Esc", ""),
]

EDIT_TABLE = [
    ("edit.undo", "Отменить", "Ctrl+Z", ""),
    ("edit.redo", "Повторить", "Ctrl+Y", ""),
    ("edit.delete", "Удалить", "Del", ""),
    ("edit.copy", "Копировать", "Ctrl+C", ""),
    ("edit.paste", "Вставить", "Ctrl+V", ""),
    ("edit.copy_to_file", "Копировать в файл", "", ""),
    ("edit.load_from_file", "Загрузить из файла", "", ""),
    ("edit.to_word", "Отправить в MS Word", "", ""),
    ("edit.to_excel", "Отправить в MS Excel", "", ""),
    ("edit.from_excel", "Принять из MS Excel", "", ""),
    ("edit.select_row", "Выделить строку", "Shift+Right", ""),
    ("edit.select_all", "Выделить всё", "Ctrl+A", ""),
    "-",
    ("edit.find", "Найти", "Ctrl+F", ""),
    ("edit.find_next", "Найти ещё", "Ctrl+L", ""),
    "-",
    ("edit.freeze", "Заморозить", "Ctrl+Right", ""),
    ("edit.unfreeze", "Разморозить", "Ctrl+Left", ""),
    ("edit.table_form", "Таблица", "Ctrl+T", "check"),
]

SCHEME = [
    ("scheme.add_node", "Добавить узел", "Ctrl+Space", ""),
    ("scheme.show_sub", "Показать подсхему «Главная»", "Alt+C", ""),
    ("scheme.show_all", "Показать всю схему", "Alt+Z", ""),
    ("scheme.edit_mode", "Редактирование", "Alt+E", "check"),
    ("scheme.sub_list", "Список подсхем", "Alt+L", ""),
    "-",
    ("scheme.results", "Результаты на схеме", "F5", "check"),
    "-",
    ("scheme.shown_params", "Отображаемые параметры", "Alt+P", ""),
    ("scheme.note_layers", "Слои текстовых заметок", "Alt+T", ""),
    ("scheme.view", "Настройка вида", "Alt+V", ""),
    ("sub", "Таблицы схемы", [
        ("scheme.tbl_nodes", "Таблица узлов", "", ""),
        ("scheme.tbl_branches", "Таблица ветвей", "", ""),
        ("scheme.tbl_pages", "Таблица страниц", "", ""),
        ("scheme.tbl_notes", "Таблица примечаний", "", ""),
        ("scheme.tbl_shapes", "Таблица фигур", "", ""),
        ("scheme.tbl_io", "Параметры Импорта-Экспорта", "", ""),
    ]),
]

DATA = [
    ("data.general", "Общие данные", "Ctrl+0", ""),
    ("data.objects", "Объекты", "Ctrl+1", ""),
    ("data.nodes", "Узлы", "Ctrl+2", ""),
    ("data.branches", "Ветви", "Ctrl+3", ""),
    ("data.switches", "Выключатели", "Ctrl+4", ""),
    ("data.slack", "Балансирующие узлы, системы", "Ctrl+5", ""),
    ("data.sources", "Узлы источники", "Ctrl+6", ""),
    "-",
    ("data.area_tree", "Структура районов", "", ""),
    ("data.areas", "Районы", "Ctrl+7", ""),
    "-",
    ("data.periods", "Периоды ввода объектов", "Ctrl+8", ""),
    ("data.trends", "Нагрузки по периодам, тренды", "Ctrl+9", ""),
    "-",
    ("data.hourly", "Нагрузки по часам, графики", "Ctrl+G", ""),
    ("data.taps", "РПН и ПБВ трансформаторов", "", ""),
    "-",
    ("data.line_sections", "Участки линий", "Shift+Ctrl+L", ""),
    "-",
    ("data.weight_general", "Утяжеление. Общие данные", "Shift+Ctrl+A", ""),
    ("data.weight_actions", "Утяжеление. Список воздействий", "Shift+Ctrl+B", ""),
    ("data.weight_control", "Утяжеление. Контролируемые параметры", "Shift+Ctrl+C", ""),
]

RESULTS = [
    ("res.objects", "Объекты", "Alt+0", ""),
    ("res.nodes", "Узлы", "Alt+1", ""),
    ("res.branches", "Ветви", "Alt+2", ""),
    ("res.node_branches", "Узлы-ветви", "Alt+3", ""),
    ("res.umin_umax", "Узлы Umin-Umax", "Alt+4", ""),
    ("res.balance", "Баланс мощности", "Alt+5", ""),
    ("res.losses", "Структура потерь мощности", "Alt+6", ""),
    ("res.area_levels", "Уровни напряжений районов", "Alt+7", ""),
    ("res.area_flows", "Межрайонные перетоки мощности", "Alt+8", ""),
]

# Своё меню ЭнергоРасчёт: статика и динамика на одной модели
CALC = [
    ("calc.pf", "Установившийся режим", "F9", ""),
    ("calc.pf_settings", "Параметры расчёта режима", "", ""),
    "-",
    ("calc.dyn_events", "Динамика. События", "Shift+F9", ""),
    ("calc.dyn_run", "Расчёт динамики", "Ctrl+F5", ""),
    ("calc.dyn_plots", "Графики динамики", "Ctrl+F6", ""),
    ("calc.dyn_settings", "Параметры расчёта динамики", "", ""),
]

FEEDERS = [
    ("feed.settings", "Настройка расчета фидера", "", ""),
    ("feed.scheme_params", "Схемные параметры", "", ""),
    ("feed.steady", "Установившийся режим", "", ""),
    ("feed.umin_umax", "Расчет Umin-Umax по графикам", "", ""),
    "-",
    ("feed.detect", "Определение фидеров", "", "check"),
    ("feed.main_branches", "Фидеры, главные ветви", "", ""),
    ("feed.plots", "Графики фидеров", "", ""),
    ("feed.tree", "Дерево фидера", "", ""),
    ("feed.umax_umin", "Umax-Umin фидера", "", ""),
    ("feed.kt", "Определение Кт", "", ""),
]

MEASURES = [
    ("meas.date", "Дата замера", "", ""),
    ("meas.edit", "Ввод и редактирование", "Alt+F7", ""),
    ("meas.apply", "Применить", "Alt+F8", ""),
    ("meas.import", "Импорт замеров", "Alt+F9", ""),
    ("meas.export", "Экспорт замеров", "Alt+F10", ""),
    ("meas.assign", "Назначить объект", "F11", ""),
]

SERVICE = [
    ("svc.protocol", "Протокол", "", ""),
    ("svc.options", "Параметры программы", "Alt+F", ""),
    ("svc.db_restore", "Восстановление БД", "", ""),
    ("svc.journal", "Журнал событий", "Shift+Ctrl+Z", ""),
    ("svc.model_info", "Информация о модели", "", ""),
    ("svc.renumber", "Перенумерация узлов", "", ""),
    ("svc.anonymize", "Обезличить модель", "", ""),
    ("svc.check", "Проверка модели", "", ""),
    "-",
    ("svc.notes", "Заметки", "Shift+Ctrl+N", ""),
    ("svc.important", "Важные отметки", "Shift+Ctrl+M", ""),
]

CATALOG = [
    ("cat.contents", "Содержание справочника", "Alt+S", ""),
    ("cat.load_curves", "Графики нагрузки", "Alt+G", ""),
    ("cat.external", "Внешний справочник", "Ctrl+D", "check"),
    ("cat.copy_selected", "Копировать выделенное во внешний справочник", "Shift+Ctrl+E", ""),
    ("cat.merge", "Слить справочник модели с внешним", "", ""),
    ("cat.update", "Обновить справочник модели", "", ""),
    ("cat.clear", "Очистить справочник модели", "", ""),
    "-",
    ("cat.import", "Импорт", "", ""),
    ("cat.export", "Экспорт", "", ""),
    "-",
    ("cat.xlsx_export", "Выгрузить справочник в Excel...", "", ""),
    ("cat.xlsx_import", "Загрузить справочник из Excel...", "", ""),
    ("cat.xlsx_auto", "Читать файл Excel при запуске", "", "check"),
    "-",
    ("cat.open", "Открыть...", "", ""),
    ("cat.save_as", "Сохранить как...", "", ""),
]

WINDOWS = [
    ("win.layout", "Размещение окон", "Alt+W", ""),
    ("win.restore", "Восстановление порядка", "Shift+Alt+W", ""),
    "-",
    ("win.close", "Закрыть окно", "Ctrl+F4", ""),
    ("win.close_all", "Закрыть все окна", "Ctrl+Shift+F4", ""),
    ("win.normal", "Повернуть панели вкладок", "", ""),
    ("win.cascade", "Все вкладки в одну панель", "", ""),
    ("win.tile", "Вкладки в две панели", "", ""),
]

HELP = [
    ("help.manual", "Справка", "F1", ""),
    ("help.norms", "Нормативная документация", "Alt+F1", ""),
    ("help.changes", "Изменения, заметки", "", ""),
    ("help.about", "О программе", "", ""),
]

MENUS = [
    ("file", "Файл", FILE),
    ("edit", "Правка", EDIT_SCHEME),
    ("scheme", "Схема", SCHEME),
    ("data", "Данные", DATA),
    ("res", "Результаты", RESULTS),
    ("calc", "Расчёт", CALC),
    ("feed", "Фидеры", FEEDERS),
    ("meas", "Замеры", MEASURES),
    ("svc", "Сервис", SERVICE),
    ("cat", "Справочник", CATALOG),
    ("win", "Окна", WINDOWS),
    ("help", "?", HELP),
]

# Панель инструментов: id действия и значок, стандартный Qt или короткая надпись
TOOLBAR = [
    # Создать, Открыть, Сохранить только в меню Файл
    ("file.print", "П"), "-",
    ("edit.undo", "SP_ArrowBack"), ("edit.redo", "SP_ArrowForward"), ("edit.copy", "К"), ("edit.paste", "В"),
    ("edit.find", "Н"), ("edit.copy_to_file", "Ф"), ("edit.to_excel", "X"), ("edit.from_excel", "x"),
    ("edit.to_word", "W"), ("edit.to_cad", "CAD"), "-",
    ("scheme.edit_mode", "✎"), ("edit.frame", "▭"), ("edit.table_form", "▦"), ("scheme.results", "!"),
    ("edit.delete", "×"), "-",
    ("scheme.view", "⌕"), ("scheme.shown_params", "☰"), ("svc.options", "9,9"), ("edit.coloring", "◐"),
    ("cat.contents", "Сп"), ("win.layout", "≡"), ("data.general", "ОД"), ("win.close", "✕"), "-",
    ("scheme.add_node", "●"), ("scheme.add_branch", "I"), "-",
    ("calc.pf", "УР"), ("calc.dyn_run", "Дин"),
]
TOOLBAR_BLOCKS = ["calc.sc", "calc.energy_losses"]  # действия блоков, добавляются в конец панели после загрузки

EXTRA_ACTIONS = [("scheme.add_branch", "Добавить ветвь", "", "")]  # только на панели

# Размещение окон: имя и прямоугольники окон в долях рабочей области; None значит каскад
LAYOUTS = [
    ("Таблица узлов", [("nodes", 0, 0, 1, 1)]),
    ("Таблица ветвей", [("branches", 0, 0, 1, 1)]),
    ("Таблица оборудования", [("equipment", 0, 0, 1, 1)]),
    ("Таблица районов", [("areas", 0, 0, 1, 1)]),
    ("Таблица фидеров", [("feeders", 0, 0, 1, 1)]),
    ("Схема", [("scheme", 0, 0, 1, 1)]),
    ("Схема, снизу параметры", [("scheme", 0, 0, 1, .65), ("node_form", 0, .65, .5, .35), ("branch_form", .5, .65, .5, .35)]),
    ("Схема, справа параметры", [("scheme", 0, 0, .7, 1), ("node_form", .7, 0, .3, .5), ("branch_form", .7, .5, .3, .5)]),
    ("Схема, справа таблицы", [("scheme", 0, 0, .6, 1), ("nodes", .6, 0, .4, .5), ("branches", .6, .5, .4, .5)]),
    ("Таблицы узлов и ветвей", [("nodes", 0, 0, 1, .5), ("branches", 0, .5, 1, .5)]),
    ("Таблицы узлов, ветвей и оборудования", [("nodes", 0, 0, 1, 1 / 3), ("branches", 0, 1 / 3, 1, 1 / 3), ("equipment", 0, 2 / 3, 1, 1 / 3)]),
    ("Таблицы узлов, ветвей и районов", [("nodes", 0, 0, 1, 1 / 3), ("branches", 0, 1 / 3, 1, 1 / 3), ("areas", 0, 2 / 3, 1, 1 / 3)]),
    ("Все таблицы", [("nodes", 0, 0, .5, 1 / 3), ("branches", .5, 0, .5, 1 / 3), ("equipment", 0, 1 / 3, .5, 1 / 3),
                     ("areas", .5, 1 / 3, .5, 1 / 3), ("feeders", 0, 2 / 3, 1, 1 / 3)]),
    ("Все окна в одной панели", None),
]
DEFAULT_LAYOUT = "Схема, справа параметры"
