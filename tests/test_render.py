import unittest

from labforge.model import parse_lab
from labforge.render import mermaid, render_cfg_file, render_node

from .helpers import demo_data


class TestRender(unittest.TestCase):
    def setUp(self):
        self.lab = parse_lab(demo_data())

    def test_edge(self):
        c = render_node(self.lab.nodes["EDGE"])
        self.assertIn("hostname EDGE", c)
        self.assertIn(" ip address 203.0.113.1 255.255.255.252", c)
        self.assertIn(" ip nat outside", c)
        self.assertIn("ip route 0.0.0.0 0.0.0.0 203.0.113.2", c)
        self.assertIn(" network 10.0.1.0 0.0.0.3 area 0", c)
        self.assertIn(" default-information originate", c)
        self.assertIn("ip nat inside source list LABFORGE-NAT interface FastEthernet0/0 overload", c)
        # OSPF limité aux interfaces listées : pas le lien ISP
        self.assertNotIn(" network 203.0.113.0 0.0.0.3 area 0", c)

    def test_core1_dhcp(self):
        c = render_node(self.lab.nodes["CORE1"])
        self.assertIn("ip dhcp excluded-address 192.168.10.1 192.168.10.99", c)
        i = c.index("ip dhcp pool LAN-B")
        self.assertEqual(c[i + 1:i + 3], [" network 192.168.20.0 255.255.255.0", " default-router 192.168.20.1"])
        self.assertIn(" passive-interface FastEthernet0/0", c)

    def test_core2_acl_and_relay(self):
        c = render_node(self.lab.nodes["CORE2"])
        self.assertIn(" ip helper-address 10.0.12.1", c)
        self.assertIn(" ip access-group PROTECT-SRV out", c)
        self.assertIn(" deny icmp 192.168.10.0 0.0.0.255 host 192.168.20.50 echo", c)

    def test_loopback_has_no_shutdown_line(self):
        c = render_node(self.lab.nodes["ISP"])
        i = c.index("interface Loopback0")
        self.assertEqual(c[i + 1:i + 3], [" ip address 8.8.8.8 255.255.255.255", "exit"])

    def test_vpcs(self):
        self.assertEqual(render_node(self.lab.nodes["PCA"]), ["ip dhcp"])
        self.assertEqual(render_node(self.lab.nodes["SRV-B"]), ["ip 192.168.20.50/24 192.168.20.1"])
        self.assertEqual(render_node(self.lab.nodes["SW-A"]), [])

    def test_cfg_file(self):
        text = render_cfg_file(self.lab.nodes["CORE2"])
        self.assertTrue(text.startswith("!\n! CORE2"))
        self.assertTrue(text.rstrip().endswith("end"))
        self.assertNotIn("\nexit\n", text)

    def test_mermaid(self):
        m = mermaid(self.lab)
        self.assertTrue(m.startswith("graph LR"))
        self.assertIn('SW_A{{"SW-A"}}', m)
        self.assertIn("10.0.12.0/30", m)
        self.assertNotIn(" SW-A ", m)


if __name__ == "__main__":
    unittest.main()
