import unittest

from labforge.model import LabError, kind_of, normalize_ifname, parse_endpoint, parse_lab, short_ifname

from .helpers import demo_data, mutate


class TestNames(unittest.TestCase):
    def test_normalize(self):
        cases = {"f0/0": "FastEthernet0/0", "Fa1/1": "FastEthernet1/1", "gi0/1": "GigabitEthernet0/1",
                 "lo0": "Loopback0", "e3": "Ethernet3", "FastEthernet2/0": "FastEthernet2/0",
                 "  s0/0/1 ": "Serial0/0/1", "g0/0.10": "GigabitEthernet0/0.10"}
        for raw, full in cases.items():
            self.assertEqual(normalize_ifname(raw), full)

    def test_normalize_rejects(self):
        for bad in ("toto", "x0/0", "", "f/0"):
            with self.assertRaises(LabError):
                normalize_ifname(bad)

    def test_short(self):
        self.assertEqual(short_ifname("FastEthernet1/0"), "Fa1/0")
        self.assertEqual(short_ifname("Ethernet0"), "e0")

    def test_kind(self):
        self.assertEqual(kind_of("VPCS"), "vpcs")
        self.assertEqual(kind_of("Ethernet switch"), "switch")
        self.assertEqual(kind_of("c7200"), "router")

    def test_endpoint(self):
        ep = parse_endpoint("CORE1:f1/0")
        self.assertEqual((ep.node, ep.interface), ("CORE1", "FastEthernet1/0"))
        with self.assertRaises(LabError):
            parse_endpoint("CORE1")


class TestParse(unittest.TestCase):
    def test_demo(self):
        lab = parse_lab(demo_data())
        self.assertEqual(lab.name, "LabForge_Entreprise")
        self.assertEqual(len(lab.nodes), 9)
        self.assertEqual(len(lab.links), 9)
        edge = lab.nodes["EDGE"]
        self.assertEqual(str(edge.interfaces["FastEthernet0/0"].ip), "203.0.113.1/30")
        self.assertEqual(edge.interfaces["FastEthernet0/0"].nat, "outside")
        self.assertTrue(edge.ospf.default_originate)
        self.assertEqual(edge.nat.overload, "FastEthernet0/0")
        self.assertTrue(lab.nodes["PCA"].dhcp_client)
        self.assertEqual(str(lab.nodes["SRV-B"].gateway), "192.168.20.1")
        core1 = lab.nodes["CORE1"]
        self.assertEqual([p.name for p in core1.dhcp], ["LAN-A", "LAN-B"])
        self.assertEqual(str(core1.dhcp[0].exclude[0][1]), "192.168.10.99")
        kinds = [t.kind for t in lab.tests]
        self.assertIn("cut_link", kinds)
        self.assertIn("converge", kinds)

    def test_defaults_template(self):
        lab = parse_lab(demo_data())
        self.assertEqual(lab.nodes["ISP"].template, "c7200")
        self.assertEqual(lab.nodes["SW-A"].kind, "switch")

    def test_errors(self):
        bad = [
            lambda d: d["lab"].pop("name"),
            lambda d: d["lab"].update(name="nom avec espaces"),
            lambda d: d["nodes"]["ISP"]["interfaces"].update({"f0/0": "203.0.113.2"}),   # sans préfixe
            lambda d: d["nodes"]["ISP"]["interfaces"].update({"f0/0": "300.1.1.1/30"}),
            lambda d: d["links"].append(["ISP"]),
            lambda d: d["nodes"]["EDGE"].update(static_routes=["0.0.0.0/0"]),
            lambda d: d["nodes"]["EDGE"]["interfaces"]["f0/0"].update(nat="dehors"),
            lambda d: d["tests"].append({"name": "x", "ping": {}, "show": {}}),
            lambda d: d["tests"].append({"cut_link": ["EDGE:f1/0"]}),
            lambda d: d.update(nodes={}),
        ]
        for fn in bad:
            with self.subTest(fn=fn):
                with self.assertRaises(LabError):
                    parse_lab(mutate(fn))

    def test_unknown_top_key_warns(self):
        lab = parse_lab(mutate(lambda d: d.update(liens=[])))
        self.assertTrue(any("liens" in w for w in lab.warnings))


if __name__ == "__main__":
    unittest.main()
