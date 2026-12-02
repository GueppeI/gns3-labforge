"""Outils communs aux tests : lab minimal et faux serveurs."""
import copy
import socket
import threading
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "labs" / "entreprise-ospf.yml"


def demo_data():
    return yaml.safe_load(DEMO.read_text(encoding="utf-8"))


def mutate(fn):
    data = copy.deepcopy(demo_data())
    fn(data)
    return data


class FakeIOS(threading.Thread):
    """Faux routeur IOS joignable en Telnet sur 127.0.0.1 (une connexion)."""

    def __init__(self, hostname="R1"):
        super().__init__(daemon=True)
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.hostname = hostname
        self.mode = ">"
        self.received_negotiation = b""
        self.lines = []
        self.race = False   # simule un syslog + prompt réaffiché juste avant la réponse

    def prompt(self):
        return f"\r\n{self.hostname}{self.mode}".encode()

    def answer(self, line):
        if line in ("enable",):
            self.mode = "#"
        elif line == "configure terminal":
            self.mode = "(config)#"
            return b"Enter configuration commands, one per line.  End with CNTL/Z."
        elif line.startswith("interface "):
            self.mode = "(config-if)#"
        elif line == "exit":
            self.mode = "(config)#" if self.mode != "#" else "#"
        elif line == "end":
            self.mode = "#" if self.mode != ">" else ">"
        elif line == "bogus command":
            return b"                 ^\r\n% Invalid input detected at '^' marker."
        elif line.startswith("ping "):
            return (b"Type escape sequence to abort.\r\nSending 5, 100-byte ICMP Echos to 8.8.8.8\r\n"
                    b".!!!!\r\nSuccess rate is 80 percent (4/5), round-trip min/avg/max = 1/2/4 ms")
        elif line == "write memory":
            return b"Building configuration...\r\n[OK]"
        elif line == "show ip ospf neighbor":
            return (b"Neighbor ID     Pri   State           Dead Time   Address         Interface\r\n"
                    b"2.2.2.2           1   FULL/DR         00:00:35    10.0.1.2        FastEthernet1/0\r\n"
                    + f"{self.hostname}#\r\n".encode()
                    + b"*Dec  2 08:11:29.943: %OSPF-5-ADJCHG: Process 1, Nbr 2.2.2.2 on FastEthernet1/0 "
                      b"from LOADING to FULL, Loading Done")
        elif line == "show version":
            return b"Cisco IOS Software, 7200 Software (C7200-ADVENTERPRISEK9-M)"
        return b""

    def run(self):
        conn, _ = self.srv.accept()
        # négociation Telnet comme Dynamips : WILL ECHO, WILL SGA, DO NAWS
        conn.sendall(bytes([255, 251, 1, 255, 251, 3, 255, 253, 31]))
        conn.sendall(b"\r\n\r\nPress RETURN to get started!\r\n")
        buf = b""
        raw = b""
        while True:
            try:
                data = conn.recv(4096)
            except OSError:
                break
            if not data:
                break
            # retire les réponses de négociation (IAC x y) où qu'elles soient dans le flux
            raw += data
            clean, i = bytearray(), 0
            while i < len(raw):
                if raw[i] == 255:
                    if i + 2 >= len(raw):
                        break
                    self.received_negotiation += raw[i:i + 3]
                    i += 3
                else:
                    clean.append(raw[i])
                    i += 1
            raw = raw[i:]
            buf += bytes(clean)
            while b"\r" in buf:
                line, buf = buf.split(b"\r", 1)
                text = line.decode()
                self.lines.append(text)
                out = self.answer(text)
                if self.race:
                    self.race = False
                    conn.sendall(b"\r\n*Dec  2 08:11:29.943: %OSPF-5-ADJCHG: Process 1, Nbr 2.2.2.2 on "
                                 b"FastEthernet1/0 from FULL to DOWN, Neighbor Down: Dead timer expired"
                                 + self.prompt())
                    import time
                    time.sleep(0.4)
                conn.sendall(text.encode() + (b"\r\n" + out if out else b"") + self.prompt())
        conn.close()
        self.srv.close()
