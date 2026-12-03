"""Экспорт схемы в DXF через ezdxf без Qt. Геометрия берётся из Network.layout, слои Геометрия, Подписи, Результаты."""

from pathlib import Path

from energo_calc.core import Network, PowerFlowResult

from ..schema.coloring import element_colors

GRID = 10.0  # как в ui/schema/items.py
LAYER_NAMES = {"geometry": "Геометрия", "labels": "Подписи", "results": "Результаты"}
# цвета словами → RGB
RGB = {
    "black": (0, 0, 0), "gray": (128, 128, 128), "silver": (192, 192, 192), "red": (255, 0, 0),
    "crimson": (220, 20, 60), "darkorange": (255, 140, 0), "green": (0, 128, 0), "blue": (0, 0, 255),
    "navy": (0, 0, 128), "darkblue": (0, 0, 139), "purple": (128, 0, 128), "olive": (128, 128, 0),
    "teal": (0, 128, 128), "darkcyan": (0, 139, 139),
}
VOLTAGE = [(500, "darkcyan"), (330, "teal"), (220, "green"), (150, "olive"), (110, "purple"),
           (35, "crimson"), (20, "red"), (10, "darkorange"), (6, "blue"), (0, "black")]


def voltage_name(u: float) -> str:
    return next((c for border, c in VOLTAGE if u >= border), "black")


def _snap(v: float) -> float:
    return round(v / GRID) * GRID


class _Bus:
    def __init__(self, lay: dict):
        self.x, self.y = lay.get("x", 0) * GRID, lay.get("y", 0) * GRID
        self.len = lay.get("size", 6) * GRID
        self.vert = bool(lay.get("vert", False))

    def end(self):
        return (self.x, self.y + self.len) if self.vert else (self.x + self.len, self.y)

    def mid(self):
        e = self.end()
        return (self.x + e[0]) / 2, (self.y + e[1]) / 2

    def attach(self, p):
        if self.len == 0:
            return self.x, self.y
        if self.vert:
            return self.x, self.y + min(max(_snap(p[1] - self.y), 0), self.len)
        return self.x + min(max(_snap(p[0] - self.x), 0), self.len), self.y


def export_dxf(net: Network, path: str | Path, result: PowerFlowResult | None = None, mode: str = "voltage",
               layers: dict | None = None, show_results: bool = True) -> int:
    """Записать схему в DXF. Возвращает число выведенных элементов. Ось Y развёрнута вверх, как в САПР."""
    try:
        import ezdxf
    except ImportError as e:
        raise RuntimeError("Для DXF установите пакет ezdxf: pip install ezdxf") from e
    layers = {k: True for k in LAYER_NAMES} | (layers or {})
    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    for k, name in LAYER_NAMES.items():
        if layers[k]:
            doc.layers.add(name)
    mode_colors = element_colors(net, result, mode)

    def color(key: str, u: float, on: bool = True) -> tuple:
        if mode == "voltage":
            name = voltage_name(u) if on else "gray"
        elif mode == "none":
            name = "black" if on else "gray"
        else:
            name = mode_colors.get(key, "black" if on else "gray")
        return RGB.get(name, (0, 0, 0))

    def pt(p):
        return p[0], -p[1]

    def attrs(layer: str, rgb: tuple) -> dict:
        return {"layer": LAYER_NAMES[layer], "true_color": ezdxf.rgb2int(rgb)}

    geo, lab = layers["geometry"], layers["labels"]
    res = layers["results"] and show_results and result is not None
    text_h = 8.0
    lay = net.layout
    buses = {b.id: _Bus(lay[f"bus:{b.id}"]) for b in net.buses if f"bus:{b.id}" in lay}
    count = 0
    for b in net.buses:
        g = buses.get(b.id)
        if g is None:
            continue
        count += 1
        c = color(f"bus:{b.id}", b.u_nom)
        if geo:
            if g.len == 0:
                msp.add_circle(pt((g.x, g.y)), 4, dxfattribs=attrs("geometry", c))
            else:
                msp.add_lwpolyline([pt((g.x, g.y)), pt(g.end())], dxfattribs=attrs("geometry", c) | {"const_width": 4})
        if lab:
            msp.add_text(f"{b.id} {b.name}".strip(), height=text_h,
                         dxfattribs=attrs("labels", c) | {"insert": pt((g.x + 2, g.y - 6))})
        if res and (st := result.buses.get(b.id)):
            msp.add_text(f"U={st.u:.2f} кВ δ={st.angle:.2f}°", height=text_h,
                         dxfattribs=attrs("results", RGB["darkblue"]) | {"insert": pt((g.x + 2, g.y + 16))})
    for br in net.branches:
        a, z = buses.get(br.from_bus), buses.get(br.to_bus)
        if a is None or z is None:
            continue
        count += 1
        bends = [(x * GRID, y * GRID) for x, y in lay.get(f"branch:{br.id}", {}).get("points", [])]
        pts = [a.attach(bends[0] if bends else z.mid()), *bends, z.attach(bends[-1] if bends else a.mid())]
        u = max(net.bus(br.from_bus).u_nom, net.bus(br.to_bus).u_nom)
        c = color(f"branch:{br.id}", u, br.in_service)
        i = len(pts) // 2
        m = ((pts[i - 1][0] + pts[i][0]) / 2, (pts[i - 1][1] + pts[i][1]) / 2)
        if geo:
            line = attrs("geometry", c) | ({} if br.in_service else {"linetype": "DASHED"})
            msp.add_lwpolyline([pt(p) for p in pts], dxfattribs=line)
            if br.kind == "trafo":
                for dx in (-4, 4):
                    msp.add_circle(pt((m[0] + dx, m[1])), 7, dxfattribs=attrs("geometry", c))
            elif br.kind == "switch":
                sq = [(m[0] - 6, m[1] - 6), (m[0] + 6, m[1] - 6), (m[0] + 6, m[1] + 6), (m[0] - 6, m[1] + 6)]
                msp.add_lwpolyline([pt(p) for p in sq], close=True, dxfattribs=attrs("geometry", c))
        if res and (fl := result.branch_flows.get(br.id)):
            s = fl[0]
            msp.add_text(f"{s.real:.1f}{s.imag:+.1f}j МВА", height=text_h,
                         dxfattribs=attrs("results", RGB["darkblue"]) | {"insert": pt((m[0] + 10, m[1] - 4))})
    for prefix, objs in (("gen", net.generators), ("load", net.loads)):
        for o in objs:
            g = buses.get(o.bus)
            if g is None:
                continue
            count += 1
            ll = lay.get(f"{prefix}:{o.id}", {"ax": 0, "dx": 0, "dy": -4 if prefix == "gen" else 4})
            ax = ll.get("ax", 0) * GRID
            base = (g.x, g.y + ax) if g.vert else (g.x + ax, g.y)
            p = (base[0] + ll.get("dx", 0) * GRID, base[1] + ll.get("dy", 4) * GRID)
            anchor = g.attach(p)
            c = color(f"{prefix}:{o.id}", net.bus(o.bus).u_nom, o.in_service)
            if geo:
                msp.add_line(pt(anchor), pt(p), dxfattribs=attrs("geometry", c))
                if prefix == "gen":
                    msp.add_circle(pt(p), 10, dxfattribs=attrs("geometry", c))
                else:
                    msp.add_circle(pt(p), 2, dxfattribs=attrs("geometry", c))
            if res:
                text = f"P={o.p:.1f}" if prefix == "gen" else f"{o.p:.1f}{o.q:+.1f}j"
                msp.add_text(text, height=text_h,
                             dxfattribs=attrs("results", RGB["darkblue"]) | {"insert": pt((p[0] + 14, p[1] + 4))})
    doc.saveas(str(path))
    return count
