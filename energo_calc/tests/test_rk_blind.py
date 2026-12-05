"""Финальная слепая сверка на схемах РК: эталон против программы.

Эталон: tests/blind_rk/ref/rk_N.ref.json, его пишет python -m energo_calc.tests.blind_rk, сценарии в scenarios.json.
Программа сверяется дважды: прямым расчётом здесь же и файлом, выгруженным через окна интерфейса,
BLIND_RK_PROG/rk_N.json, по умолчанию /mnt/project-files/blind_rk/prog; нет файла — эта часть пропускается.
Допуски: U, токи, энергия и ряды 1e-6 относительных, углы 1e-5 град, мощности 1e-4 МВт; при "decimals" в разделе
файла — половина последнего знака.
"""

import json
import os
from pathlib import Path

import pytest

from energo_calc import dynamics as D
from energo_calc.core import Event
from energo_calc.core.io_json import load_network
from energo_calc.losses import calc_losses
from energo_calc.shortcircuit import ScModel
from energo_calc.statics import Action, WeightingSettings, run_weighting, solve_power_flow

HERE = Path(__file__).resolve().parent / "blind_rk"
EX = Path(__file__).resolve().parents[1] / "examples"
PROG = Path(os.environ.get("BLIND_RK_PROG", "/mnt/project-files/blind_rk/prog"))
NETS = ("rk_100", "rk_1000", "rk_2000")


def _ref(name):
    p = HERE / "ref" / f"{name}.ref.json"
    if not p.exists():
        pytest.skip(f"нет эталона {p}")
    return json.loads(p.read_text(encoding="utf-8")), json.loads((HERE / "scenarios.json").read_text("utf-8"))[name]


def program(name, scn):
    """Результаты программы в формате эталона."""
    net = load_network(EX / f"{name}.ecs.json")
    pf = solve_power_flow(net)
    out = {"pf": {"bus": {str(b.id): {"u": pf.buses[b.id].u, "angle": pf.buses[b.id].angle} for b in net.buses},
                  "branch": {str(k): {"p_from": f.real, "q_from": f.imag, "p_to": t.real, "q_to": t.imag}
                             for k, (f, t) in pf.branch_flows.items()},
                  "gen_q": {str(k): q for k, q in pf.gen_q.items()},
                  "losses": {"p": pf.losses.real, "q": pf.losses.imag}}}
    m = ScModel(net)
    out["sc"] = {}
    for bid in scn["sc_buses"]:
        row = {k: m.fault(bid, k).ik for k in scn["sc_kinds"]}
        row["ip3"] = m.fault(bid, "3").ip
        out["sc"][str(bid)] = row
    net.extra["losses"] = dict(scn["losses"])
    lr = calc_losses(net)
    out["losses_day"] = {"branch": {str(k): v.total for k, v in lr.branches.items()}, "w_load": lr.total().w_load,
                         "w_loss": lr.total().w_loss}
    w = scn["weighting"]
    wr = run_weighting(net, [Action(a["bus"], dp_load=a["dp_load"], dq_load=a["dq_load"]) for a in w["actions"]],
                       WeightingSettings(max_steps=w["max_steps"]))
    out["weighting"] = {"steps": wr.steps, "k": wr.k,
                        "bus_u": {str(b.id): wr.result.buses[b.id].u for b in wr.limit_network.buses}}
    d = scn["dynamics"]
    dr = D.simulate(net, pf, [Event(e["t"], e["kind"], e["target"], e["params"]) for e in d["events"]],
                    t_end=d["t_end"], dt=d["dt"])
    out["dynamics"] = {"t": dr.t, "series": {k: v for k, v in dr.series.items() if not k.endswith(":efd")}}
    return out


def compare(ref, got):
    bad = []

    def chk(a, b, rel, abs_, what, dec=None):
        if dec is not None:
            rel, abs_ = 0.0, 0.5 * 10 ** -dec
        if a != pytest.approx(b, rel=rel, abs=abs_):
            bad.append(f"{what}: эталон {a!r}, программа {b!r}")

    pf, gp = ref["pf"], got["pf"]
    dec = gp.get("decimals")
    for k, v in pf["bus"].items():
        chk(v["u"], gp["bus"][k]["u"], 1e-6, 1e-9, f"U узла {k}", dec)
        chk(v["angle"], gp["bus"][k]["angle"], 0.0, 1e-5, f"угол узла {k}", dec)
    for k, v in pf["branch"].items():
        for f in ("p_from", "q_from", "p_to", "q_to"):
            chk(v[f], gp["branch"][k][f], 1e-6, 1e-4, f"{f} ветви {k}", dec)
    for k, v in pf["gen_q"].items():
        chk(v, gp["gen_q"][k], 1e-6, 1e-4, f"Q генератора {k}", dec)
    chk(pf["losses"]["p"], gp["losses"]["p"], 1e-6, 1e-4, "потери P", dec)
    dec = got["sc"].get("decimals")
    for k, row in ref["sc"].items():
        for kind, v in row.items():
            chk(v, got["sc"][k][kind], 1e-6, 1e-9, f"КЗ {kind} в узле {k}", dec)
    dec = got["losses_day"].get("decimals")
    for k, v in ref["losses_day"]["branch"].items():
        chk(v, got["losses_day"]["branch"][k], 1e-6, 1e-6, f"потери ветви {k}", dec)
    for f in ("w_load", "w_loss"):
        chk(ref["losses_day"][f], got["losses_day"][f], 1e-6, 1e-4, f, dec)
    w, gw = ref["weighting"], got["weighting"]
    chk(w["k"], gw["k"], 0.0, 1e-12, "k утяжеления")
    for k, v in w["bus_u"].items():
        chk(v, gw["bus_u"][k], 1e-6, 1e-9, f"U узла {k} в пределе", gw.get("decimals"))
    dy, gd = ref["dynamics"], got["dynamics"]
    if len(dy["t"]) != len(gd["t"]):
        bad.append(f"точек динамики {len(dy['t'])} и {len(gd['t'])}")
    else:
        for key, vals in dy["series"].items():
            if gd["series"].get(key) is None or vals != pytest.approx(gd["series"][key], rel=1e-6, abs=1e-6):
                bad.append(f"ряд {key}")
    return bad


@pytest.mark.parametrize("name", NETS)
def test_program_matches_reference(name):
    ref, scn = _ref(name)
    bad = compare(ref, program(name, scn))
    assert not bad, f"{len(bad)} расхождений: " + "; ".join(bad[:15])


@pytest.mark.parametrize("name", NETS)
def test_interface_matches_reference(name):
    ref, _ = _ref(name)
    p = PROG / f"{name}.json"
    if not p.exists():
        pytest.skip(f"нет выгрузки программы через окна {p}")
    bad = compare(ref, json.loads(p.read_text(encoding="utf-8")))
    assert not bad, f"{len(bad)} расхождений: " + "; ".join(bad[:15])
