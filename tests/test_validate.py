import unittest

from labforge.model import parse_lab
from labforge.validate import broadcast_domains, has_errors, validate

from .helpers import demo_data, mutate


def errors_of(data):
    return [str(i) for i in validate(parse_lab(data)) if i.level == "error"]


def warnings_of(data):
    return [str(i) for i in validate(parse_lab(data)) if i.level == "warning"]


class TestValidate(unittest.TestCase):
    def test_demo_is_clean(self):
        issues = validate(parse_lab(demo_data()))
        self.assertEqual(issues, [], [str(i) for i in issues])

    def test_domains_through_switch(self):
        lab = parse_lab(demo_data())
        doms = broadcast_domains(lab)
        lan_b = [d for d in doms if any(ep.node == "SRV-B" for ep in d)][0]
        self.assertEqual({ep.node for ep in lan_b}, {"CORE2", "PCB", "SRV-B", "SW-B"})

    def assertError(self, fn, needle):
        errs = errors_of(mutate(fn))
        self.assertTrue(any(needle in e for e in errs), f"« {needle} » absent de {errs}")

    def test_duplicate_ip(self):
        self.assertError(lambda d: d["nodes"]["CORE2"]["interfaces"]["f1/1"].update(ip="10.0.12.1/30"),
                         "déjà utilisée")

    def test_network_address(self):
        self.assertError(lambda d: d["nodes"]["ISP"]["interfaces"].update({"f0/0": "203.0.113.0/30"}),
                         "réseau ou broadcast")

    def test_subnet_mismatch_on_link(self):
        self.assertError(lambda d: d["nodes"]["CORE2"]["interfaces"]["f1/1"].update(ip="10.0.13.2/30"),
                         "sous-réseaux différents")

    def test_subnet_mismatch_through_switch(self):
        self.assertError(lambda d: d["nodes"]["SRV-B"].update(ip="192.168.21.50/24", gateway="192.168.21.1"),
                         "sous-réseaux différents")

    def test_unknown_port(self):
        self.assertError(lambda d: d["links"].append(["ISP:f3/0", "CORE1:f2/0"]), "n'existe pas")

    def test_double_cabling(self):
        self.assertError(lambda d: d["links"].append(["ISP:f0/0", "CORE1:f2/0"]), "déjà câblé")

    def test_unknown_node_in_link(self):
        self.assertError(lambda d: d["links"].append(["R9:f0/0", "CORE1:f2/0"]), "nœud inconnu")

    def test_static_nexthop(self):
        self.assertError(lambda d: d["nodes"]["EDGE"].update(static_routes=["0.0.0.0/0 198.51.100.1"]),
                         "next-hop")

    def test_gateway_outside(self):
        self.assertError(lambda d: d["nodes"]["SRV-B"].update(gateway="192.168.10.1"), "hors du réseau")

    def test_gateway_not_a_router(self):
        self.assertError(lambda d: d["nodes"]["SRV-B"].update(gateway="192.168.20.254"), "aucun routeur")

    def test_dhcp_not_served(self):
        self.assertError(lambda d: d["nodes"]["CORE2"]["interfaces"]["f0/0"].pop("helper"),
                         "aucun pool")

    def test_ospf_area_mismatch(self):
        self.assertError(lambda d: d["nodes"]["CORE2"]["ospf"].update(area=1), "aires OSPF")

    def test_ospf_one_side(self):
        w = warnings_of(mutate(lambda d: d["nodes"]["EDGE"]["ospf"].update(interfaces=["f1/0"])))
        self.assertTrue(any("un seul côté" in x for x in w), w)

    def test_router_id_duplicate(self):
        self.assertError(lambda d: d["nodes"]["CORE2"]["ospf"].update(router_id="2.2.2.2"), "router-id")

    def test_acl_undefined(self):
        self.assertError(lambda d: d["nodes"]["CORE2"].pop("acls"), "non définie")

    def test_nat_without_outside(self):
        self.assertError(lambda d: d["nodes"]["EDGE"]["interfaces"]["f0/0"].pop("nat"), "nat: outside")

    def test_pool_gateway(self):
        self.assertError(lambda d: d["nodes"]["CORE1"]["dhcp"][0].update(gateway="192.168.11.1"),
                         "default-router")

    def test_tests_reference(self):
        self.assertError(lambda d: d["tests"].append({"ping": {"from": "PCZ", "to": "8.8.8.8"}}), "PCZ")
        self.assertError(lambda d: d["tests"].append({"ping": {"from": "PCA", "to": "nulle-part"}}),
                         "ni une IP")
        self.assertError(lambda d: d["tests"].append({"cut_link": ["ISP:f0/0", "CORE1:f1/0"]}),
                         "aucun lien")

    def test_has_errors(self):
        self.assertFalse(has_errors(validate(parse_lab(demo_data()))))


if __name__ == "__main__":
    unittest.main()
