"""Окна результатов расчёта режима и динамики.

Виджеты независимы от главного окна: им нужна только функция get_network.
ResultsWindow.calculated передаёт результат статики в DynamicsWindow.set_power_flow,
поэтому динамика стартует от рассчитанного режима без переноса данных.
"""



def __getattr__(name):
    """Окна импортируются лениво, чтобы tables, export и scenario работали без Qt."""
    if name in ("ResultsWindow", "NodeBranchesDialog"):
        from . import results_window
        return getattr(results_window, name)
    if name == "DynamicsWindow":
        from .dynamics_window import DynamicsWindow
        return DynamicsWindow
    raise AttributeError(name)


def create_windows(get_network):
    """Создаёт связанную пару окон результатов и динамики."""
    from .dynamics_window import DynamicsWindow
    from .results_window import ResultsWindow
    results = ResultsWindow(get_network)
    dynamics = DynamicsWindow(get_network)
    results.calculated.connect(dynamics.set_power_flow)
    return results, dynamics


__all__ = ["ResultsWindow", "DynamicsWindow", "NodeBranchesDialog", "create_windows", "register"]


def register(app):
    """Подключение к оболочке по контракту energo_calc/ui/README.md."""

    def make_results(app):
        from .results_window import ResultsWindow
        w = ResultsWindow(lambda: app.network)
        w.calculated.connect(lambda pf: app.set_results(pf=pf))
        app.network_replaced.connect(w.reset)
        app.network_changed.connect(w.reset)
        return w

    def make_dynamics(app):
        from .dynamics_window import DynamicsWindow
        w = DynamicsWindow(lambda: app.network, get_power_flow=lambda: app.pf_result)
        w.load_events(app.events)

        def done(pf, dyn):
            app.events[:] = w.scenario()
            app.set_results(pf=pf, dyn=dyn)

        def drop_pf(*_):
            w.pf = None
        w.simulated.connect(done)
        app.network_replaced.connect(drop_pf)
        app.network_replaced.connect(lambda: w.load_events(app.events))
        app.network_changed.connect(drop_pf)
        return w

    app.register_window("results", "Результаты расчёта режима", make_results, action_id="res.nodes")
    app.register_window("dynamics", "Динамика", make_dynamics, action_id="calc.dyn_events")

    def results(tab=None, run=False):
        sub = app.show_window("results")
        if sub is None:
            return None
        w = sub.widget()
        if run or w.pf is None:
            w.run()
        if tab is not None:
            w.tabs.setCurrentIndex(tab)
        return w

    def node_branches():
        w = results()
        if w is not None and w.pf is not None and app.selection.startswith("bus:"):
            from .results_window import NodeBranchesDialog
            NodeBranchesDialog(w.net, w.pf, int(app.selection.split(":")[1]), w).exec()

    def dynamics(run=False):
        sub = app.show_window("dynamics")
        if sub is not None and run:
            sub.widget().run()

    app.set_handler("calc.pf", lambda: results(0, run=True))
    app.set_handler("res.branches", lambda: results(1))
    app.set_handler("res.balance", lambda: results(2))
    app.set_handler("res.umin_umax", lambda: results(3))
    app.set_handler("res.node_branches", node_branches)
    app.set_handler("calc.dyn_run", lambda: dynamics(run=True))
    app.set_handler("calc.dyn_plots", dynamics)
