"""Технологические потери ЭЭ по приказу Минэнерго РФ 326: технические потери, расход на собственные
нужды подстанций и потери от допустимых погрешностей системы учёта. Энергия в МВт·ч."""

from dataclasses import dataclass

from ..core.model import Network
from .calc import LossesResult
from .settings import meter_delta, settings


@dataclass
class TechLosses:
    w_in: float  # поступление в сеть
    w_out: float  # полезный отпуск
    load: float  # нагрузочные
    const: float  # условно-постоянные
    own_needs: float  # собственные нужды ПС
    meter: float  # погрешности учёта
    delta: float  # погрешность измерительного комплекса, %

    @property
    def technical(self) -> float:
        return self.load + self.const

    @property
    def total(self) -> float:
        return self.technical + self.own_needs + self.meter

    @property
    def pct(self) -> float:
        return 100.0 * self.total / self.w_in if self.w_in > 0 else 0.0

    def rows(self) -> list[tuple[str, float, float]]:
        def pct(w):
            return 100.0 * w / self.w_in if self.w_in > 0 else 0.0
        items = [("Поступление в сеть", self.w_in), ("Отпуск из сети", self.w_out),
                 ("Нагрузочные потери", self.load), ("Условно-постоянные потери", self.const),
                 ("Технические потери", self.technical), ("Расход на собственные нужды ПС", self.own_needs),
                 ("Потери от погрешностей учёта", self.meter), ("Технологические потери", self.total)]
        return [(n, w, pct(w)) for n, w in items]


def tech_losses(net: Network, res: LossesResult) -> TechLosses:
    """Погрешности учёта: ΔWпогр = δ·√(Wп² + Wо²)/100, δ = 1,1·√(δтт² + δтн² + δл² + δсч²)."""
    s = settings(net)
    tot = res.total()
    own = sum(float(v or 0.0) for v in s["own_needs"].values())
    delta = meter_delta(s["meter"])
    meter = delta * (tot.w_in ** 2 + tot.w_out ** 2) ** 0.5 / 100.0
    return TechLosses(tot.w_in, tot.w_out, tot.w_loss_load, tot.w_loss_const, own, meter, delta)
