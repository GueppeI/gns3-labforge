import unittest

from labforge.console import ConsoleError, IOSSession, Telnet, clean

from .helpers import FakeIOS


class TestTelnet(unittest.TestCase):
    def test_iac_parsing_split_across_chunks(self):
        t = Telnet.__new__(Telnet)
        t._pending, t.buf = b"", b""
        sent = []
        t.sock = type("S", (), {"sendall": lambda self, d: sent.append(d)})()
        t._process(b"ab\xff")           # IAC coupé en fin de paquet
        t._process(b"\xfb\x01cd\xff\xff")  # WILL ECHO puis 0xFF échappé
        self.assertEqual(t.buf, b"abcd\xff")
        self.assertEqual(sent, [bytes([255, 254, 1])])   # DONT ECHO

    def test_clean(self):
        self.assertEqual(clean(b"a\r\nb\x1b[0mc x\x08y"), "a\nbc y")

    def test_unreachable(self):
        with self.assertRaises(ConsoleError):
            Telnet("127.0.0.1", 1, timeout=1)


class TestIOSSession(unittest.TestCase):
    def setUp(self):
        self.fake = FakeIOS("EDGE")
        self.fake.start()
        self.s = IOSSession("127.0.0.1", self.fake.port, "EDGE", boot_timeout=20)

    def tearDown(self):
        self.s.close()

    def test_wake_and_negotiation(self):
        self.assertIn("enable", self.fake.lines)
        self.assertIn("terminal length 0", self.fake.lines)
        # DO NAWS -> WONT NAWS, WILL ECHO -> DONT ECHO
        self.assertIn(bytes([255, 252, 31]), self.fake.received_negotiation)
        self.assertIn(bytes([255, 254, 1]), self.fake.received_negotiation)
        self.assertEqual(self.s.prompt, "EDGE#")

    def test_cmd_strips_echo_and_prompt(self):
        out = self.s.cmd("show version")
        self.assertEqual(out, "Cisco IOS Software, 7200 Software (C7200-ADVENTERPRISEK9-M)")
        self.assertEqual(self.s.transcript[-1].splitlines()[0], "EDGE#show version")

    def test_syslog_lines_are_dropped(self):
        out = self.s.cmd("show ip ospf neighbor")
        self.assertEqual(out.count("FULL"), 1, out)
        self.assertNotIn("%OSPF", out)
        self.assertFalse(out.rstrip().endswith("EDGE#"))

    def test_stale_prompt_does_not_shift_outputs(self):
        self.fake.race = True
        out = self.s.cmd("show ip ospf neighbor")
        self.assertIn("FULL/DR", out)
        self.assertEqual(self.s.cmd("show version"),
                         "Cisco IOS Software, 7200 Software (C7200-ADVENTERPRISEK9-M)")

    def test_configure_reports_errors(self):
        errors = self.s.configure(["interface FastEthernet0/0", " no shutdown", "exit", "bogus command"])
        self.assertEqual(len(errors), 1)
        self.assertIn("bogus command", errors[0])
        self.assertIn("% Invalid input", errors[0])
        self.assertEqual(self.s.prompt, "EDGE#")

    def test_ping(self):
        replies, out = self.s.ping("8.8.8.8", 5)
        self.assertEqual(replies, 4)
        self.assertIn("Success rate", out)

    def test_save(self):
        self.assertIn("[OK]", self.s.save())


if __name__ == "__main__":
    unittest.main()
