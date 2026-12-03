"""Потери электроэнергии: технические за период по суточным графикам и по τ, балансы по районам,
подсхемам и фидерам, технологические потери по приказу Минэнерго РФ 326. Данные в Network.extra["losses"]."""

from .calc import Balance, BranchLoss, LossesResult, branch_class, calc_losses, groups, structure
from .norm326 import TechLosses, tech_losses
from .settings import CORONA, DEFAULTS, HOURS, bus_curve, meter_delta, set_bus_curve, settings, tau_hours

__all__ = ["Balance", "BranchLoss", "LossesResult", "branch_class", "calc_losses", "groups", "structure",
           "TechLosses", "tech_losses", "CORONA", "DEFAULTS", "HOURS", "bus_curve", "meter_delta",
           "set_bus_curve", "settings", "tau_hours"]
