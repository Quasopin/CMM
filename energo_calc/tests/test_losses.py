"""Потери ЭЭ: баланс сходится, метод τ близок к расчёту по графикам, технологические по 326."""

import unittest

from energo_calc.losses import (calc_losses, meter_delta, set_bus_curve, settings, structure, tau_hours,
                                tech_losses)
from energo_calc.tests.test_statics import ieee9

DAY = [0.6] * 7 + [0.9] * 5 + [1.0] * 6 + [0.8] * 6


def net9():
    net = ieee9()
    for b in net.buses:
        b.extra["region"] = "Север" if b.id in (1, 4, 5, 6) else "Юг"
    net.branches[0].g = 2.0  # корона ВЛ 4-5 через g
    net.branches[-1].g = 3.0  # холостой ход трансформатора
    set_bus_curve(net, "default", DAY)
    return net


class LossesTest(unittest.TestCase):
    def test_curves_balance(self):
        net = net9()
        res = calc_losses(net)
        self.assertFalse(res.failed_hours)
        tot = res.total()
        self.assertAlmostEqual(tot.unbalance, 0.0, delta=1e-6 * tot.w_in)
        self.assertAlmostEqual(tot.w_load, sum(DAY) * 315 * 365, delta=1.0)
        for b in res.balances:
            self.assertAlmostEqual(b.unbalance, 0.0, delta=1e-6 * max(tot.w_in, 1), msg=b.name)
        self.assertGreater(tot.w_loss_const, 0)
        self.assertEqual({b.kind for b in res.balances}, {"Район", "Сеть"})
        kinds = {n for _, n, _ in structure(net, res)}
        self.assertIn("Холостой ход трансформаторов", kinds)

    def test_tau_close_to_curves(self):
        net = net9()
        w_curves = calc_losses(net).total().w_loss_load
        settings(net)["method"] = "tau"
        res = calc_losses(net)
        self.assertAlmostEqual(res.t_max, sum(DAY) * 365, delta=1e-6)
        self.assertAlmostEqual(res.tau, tau_hours(res.t_max), delta=1e-6)
        self.assertLess(abs(res.total().w_loss_load / w_curves - 1), 0.5)

    def test_feeder_and_corona(self):
        net = net9()
        s = settings(net)
        s["feeders"] = {"10": "Ф-1"}  # трансформатор 4-1 со стороны 230 кВ
        net.branches[0].extra.update(length=100.0, corona_type="220жб-1×300")
        s["weather_hours"] = {"good": 6000, "snow": 1000, "wet": 1500, "frost": 260}
        s["leak"] = {"230": 0.5}
        res = calc_losses(net)
        corona = (0.4 * 6000 + 2.0 * 1000 + 8.1 * 1500 + 24.5 * 260) * 100 / 1000
        bl = res.branches[1]
        self.assertAlmostEqual(bl.w_shunt, corona, places=6)
        self.assertAlmostEqual(bl.w_leak, 50.0, places=6)
        fd = next(b for b in res.balances if b.kind == "Фидер")
        self.assertGreater(fd.w_import + fd.w_export, 0)
        self.assertAlmostEqual(fd.unbalance, 0.0, delta=1e-3)

    def test_tech_326(self):
        net = net9()
        s = settings(net)
        s["own_needs"] = {"4": 100.0, "7": 50.0}
        res = calc_losses(net)
        t = tech_losses(net, res)
        self.assertAlmostEqual(meter_delta({"tt": 0.5, "tn": 0.5, "line": 0.25, "meter": 1.0}), 1.1 * 1.25, 6)
        self.assertAlmostEqual(t.total, t.load + t.const + 150.0 + t.meter, places=6)
        self.assertGreater(t.meter, 0)
        self.assertEqual(len(t.rows()), 8)


if __name__ == "__main__":
    unittest.main()
