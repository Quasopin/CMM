"""Окно потерь электроэнергии: исходные данные, графики нагрузки, потери, балансы, технологические потери."""


def register(app) -> None:
    from .window import LossesWindow

    def make(_app):
        w = LossesWindow(app)
        w.setProperty("window_kind", "table")
        return w

    def show(tab: int, run: bool = False):
        sub = app.show_window("losses")
        if sub is not None:
            w = sub.widget()
            w.tabs.setCurrentIndex(tab)
            if run:
                w.calculate()

    app.register_window("losses", "Потери электроэнергии", make)
    app.add_action("calc", "calc.energy_losses", "Расчёт потерь электроэнергии", "", lambda: show(2, True))
    app.add_action("res", "res.energy_losses", "Потери электроэнергии", "", lambda: show(2))
    app.add_action("res", "res.energy_balance", "Балансы электроэнергии", "", lambda: show(4))
    app.add_action("res", "res.tech_losses", "Технологические потери по приказу 326", "", lambda: show(5))
    app.set_handler("cat.load_curves", lambda: show(1))
