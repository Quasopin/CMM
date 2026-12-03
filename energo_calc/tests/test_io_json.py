import tempfile
import unittest
from pathlib import Path

from energo_calc.core import Branch, Bus, Generator, Load, Network, load_network, save_network


class TestIO(unittest.TestCase):
    def test_roundtrip(self):
        net = Network(name="2 узла", buses=[Bus(1, kind="SLACK", u_set=115), Bus(2)],
                      branches=[Branch(1, 1, 2, 5.0, 20.0, 140.0)],
                      generators=[Generator(1, 1, 50.0, extra={"ka": 50})], loads=[Load(1, 2, 40.0, 15.0)])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "n.ecs.json"
            save_network(net, p)
            self.assertEqual(load_network(p), net)


if __name__ == "__main__":
    unittest.main()
