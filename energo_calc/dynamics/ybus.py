"""Матрица проводимостей сети в о.е. на Sбаз и Uном узла, разреженная scipy.sparse, решение через разложение LU.

Ветвь: r, x в Ом и g, b в мкСм приведены к стороне from_bus. Трансформатор: идеальный t:1 со стороны to_bus,
t = ratio * Uном_to / Uном_from, как в statics, поперечная проводимость целиком у from_bus. ЛЭП: П-схема, по половине на конец.
"""

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

from ..core import Network


def bus_index(net: Network) -> dict[int, int]:
    return {b.id: i for i, b in enumerate(net.buses)}


def build_ybus(net: Network, tripped: set[int] = frozenset(), diag=None) -> sp.csr_matrix:
    """Разреженная Y, csr complex128. diag — добавка на диагональ по индексу узла: нагрузки, машины, КЗ."""
    idx = bus_index(net)
    u_nom = {b.id: b.u_nom for b in net.buses}
    n = len(idx)
    rows, cols, vals = [], [], []

    def add(i, j, v):
        rows.append(i)
        cols.append(j)
        vals.append(v)

    for br in net.branches:
        if not br.in_service or br.id in tripped:
            continue
        i, j = idx[br.from_bus], idx[br.to_bus]
        u_f, u_t = u_nom[br.from_bus], u_nom[br.to_bus]
        z_base = u_f**2 / net.s_base
        ys = 1 / complex(br.r / z_base, br.x / z_base)
        ysh = complex(br.g, br.b) * 1e-6 * z_base
        if br.kind == "trafo":
            ysh = complex(br.g, -br.b) * 1e-6 * z_base  # B трансформатора индуктивная, как в statics
            t = br.ratio * u_t / u_f
            add(i, i, ys + ysh)
            add(j, j, ys * t**2)
            add(i, j, -ys * t)
            add(j, i, -ys * t)
        else:
            add(i, i, ys + ysh / 2)
            add(j, j, ys + ysh / 2)
            add(i, j, -ys)
            add(j, i, -ys)
    for k, v in (diag or {}).items():
        if v:
            add(k, k, v)
    return sp.coo_matrix((np.asarray(vals, dtype=np.complex128), (rows, cols)), shape=(n, n)).tocsr()


class Factor:
    """Разложение LU разреженной Y: решение Y·x = b без обращения матрицы."""

    def __init__(self, y):
        y = sp.csc_matrix(y, dtype=np.complex128) if sp.issparse(y) else sp.csc_matrix(np.asarray(y, dtype=np.complex128))
        try:
            self.lu = splu(y)
        except RuntimeError as e:
            raise ValueError("Матрица проводимостей вырождена: есть узел без связи с землёй или ЭДС") from e
        self.n = y.shape[0]

    def solve(self, b) -> np.ndarray:
        x = self.lu.solve(np.asarray(b, dtype=np.complex128))
        if not np.all(np.isfinite(x)):
            raise ValueError("Матрица проводимостей вырождена: есть узел без связи с землёй или ЭДС")
        return x

    def column(self, k: int) -> np.ndarray:
        """Столбец k обратной матрицы Z = Y⁻¹."""
        e = np.zeros(self.n, dtype=np.complex128)
        e[k] = 1.0
        return self.solve(e)


def invert(a: list[list[complex]]) -> list[list[complex]]:
    """Обращение Гаусса-Жордана с выбором ведущего элемента, плотное, для малых матриц. В расчётах используется Factor."""
    if sp.issparse(a):
        a = a.toarray().tolist()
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


def matvec(a, x: list[complex]) -> list[complex]:
    if sp.issparse(a):
        return list(a @ np.asarray(x, dtype=np.complex128))
    return [sum(aij * xj for aij, xj in zip(row, x)) for row in a]
