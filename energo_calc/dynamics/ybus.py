"""Матрица проводимостей сети в о.е. на Sбаз и Uном узла, решение линейной системы без внешних библиотек.

Ветвь: r, x в Ом и g, b в мкСм приведены к стороне from_bus. Трансформатор: идеальный t:1 со стороны to_bus,
t = ratio * Uном_to / Uном_from, как в statics, поперечная проводимость целиком у from_bus. ЛЭП: П-схема, по половине на конец.
"""

from ..core import Network


def bus_index(net: Network) -> dict[int, int]:
    return {b.id: i for i, b in enumerate(net.buses)}


def build_ybus(net: Network, tripped: set[int] = frozenset()) -> list[list[complex]]:
    idx = bus_index(net)
    n = len(idx)
    y = [[0j] * n for _ in range(n)]
    for br in net.branches:
        if not br.in_service or br.id in tripped:
            continue
        i, j = idx[br.from_bus], idx[br.to_bus]
        u_f, u_t = net.bus(br.from_bus).u_nom, net.bus(br.to_bus).u_nom
        z_base = u_f**2 / net.s_base
        ys = 1 / complex(br.r / z_base, br.x / z_base)
        ysh = complex(br.g, br.b) * 1e-6 * z_base
        if br.kind == "trafo":
            ysh = complex(br.g, -br.b) * 1e-6 * z_base  # B трансформатора индуктивная, как в statics
            t = br.ratio * u_t / u_f
            y[i][i] += ys + ysh
            y[j][j] += ys * t**2
            y[i][j] -= ys * t
            y[j][i] -= ys * t
        else:
            y[i][i] += ys + ysh / 2
            y[j][j] += ys + ysh / 2
            y[i][j] -= ys
            y[j][i] -= ys
    return y


def invert(a: list[list[complex]]) -> list[list[complex]]:
    """Обращение Гаусса-Жордана с выбором ведущего элемента."""
    n = len(a)
    m = [row[:] + [1 + 0j if i == k else 0j for k in range(n)] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-14:
            raise ValueError("Матрица проводимостей вырождена: есть узел без связи с землёй или ЭДС")
        m[c], m[p] = m[p], m[c]
        piv = m[c][c]
        m[c] = [v / piv for v in m[c]]
        for r in range(n):
            if r != c and m[r][c] != 0:
                f = m[r][c]
                m[r] = [vr - f * vc for vr, vc in zip(m[r], m[c])]
    return [row[n:] for row in m]


def matvec(a: list[list[complex]], x: list[complex]) -> list[complex]:
    return [sum(aij * xj for aij, xj in zip(row, x)) for row in a]
