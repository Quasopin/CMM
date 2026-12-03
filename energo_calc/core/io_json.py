"""Файл проекта .ecs.json: сеть, события, параметры расчётов. Импорт и экспорт без потерь."""

import json
from dataclasses import asdict, fields
from pathlib import Path

from .model import Branch, Bus, Generator, Load, Network

FORMAT_VERSION = 1
_LISTS = {"buses": Bus, "branches": Branch, "generators": Generator, "loads": Load}


def network_to_dict(net: Network) -> dict:
    return {"format": "energo_calc", "version": FORMAT_VERSION, "network": asdict(net)}


def network_from_dict(data: dict) -> Network:
    if data.get("format") != "energo_calc":
        raise ValueError("не файл energo_calc")
    if data.get("version", 0) > FORMAT_VERSION:
        raise ValueError(f"версия файла {data['version']} новее программы")
    raw = data["network"]
    head = {k: v for k, v in raw.items() if k not in _LISTS}
    net = Network(**head)
    for key, cls in _LISTS.items():
        names = {f.name for f in fields(cls)}
        setattr(net, key, [cls(**{k: v for k, v in item.items() if k in names}) for item in raw.get(key, [])])
    return net


def save_network(net: Network, path: str | Path) -> None:
    Path(path).write_text(json.dumps(network_to_dict(net), ensure_ascii=False, indent=1), encoding="utf-8")


def load_network(path: str | Path) -> Network:
    return network_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
