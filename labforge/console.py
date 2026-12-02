"""Client Telnet minimal + sessions IOS / VPCS sur les consoles GNS3.

`telnetlib` a été retiré de Python 3.13 : on réimplémente le strict
nécessaire (négociation IAC refusée, lecture avec expressions régulières).
"""
from __future__ import annotations

import re
import socket
import time
from typing import List, Optional, Pattern, Sequence, Tuple

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240


class ConsoleError(Exception):
    pass


class Telnet:
    def __init__(self, host: str, port: int, timeout: float = 10.0):
        try:
            self.sock = socket.create_connection((host, port), timeout)
        except OSError as e:
            raise ConsoleError(f"console {host}:{port} injoignable : {e}") from e
        self._pending = b""
        self.buf = b""
        self.closed = False

    # --- réception -----------------------------------------------------------
    def _process(self, data: bytes) -> None:
        p = self._pending + data
        out = bytearray()
        i = 0
        while i < len(p):
            c = p[i]
            if c != IAC:
                out.append(c)
                i += 1
                continue
            if i + 1 >= len(p):
                break
            cmd = p[i + 1]
            if cmd == IAC:                       # 0xFF échappé
                out.append(IAC)
                i += 2
            elif cmd in (DO, DONT, WILL, WONT):
                if i + 2 >= len(p):
                    break
                opt = p[i + 2]
                if cmd == DO:
                    self.sock.sendall(bytes([IAC, WONT, opt]))
                elif cmd == WILL:
                    self.sock.sendall(bytes([IAC, DONT, opt]))
                i += 3
            elif cmd == SB:
                end = p.find(bytes([IAC, SE]), i + 2)
                if end < 0:
                    break
                i = end + 2
            else:
                i += 2
        self._pending = bytes(p[i:])
        self.buf += bytes(out)

    def _fill(self, timeout: float) -> bool:
        if self.closed:
            raise EOFError("connexion fermée")
        self.sock.settimeout(max(timeout, 0.01))
        try:
            data = self.sock.recv(65536)
        except socket.timeout:
            return False
        if not data:
            self.closed = True
            raise EOFError("connexion fermée par la console")
        self._process(data)
        return True

    def expect(self, patterns: Sequence[Pattern[bytes]], timeout: float
               ) -> Tuple[int, Optional[re.Match], bytes]:
        """Attend qu'un motif apparaisse ; renvoie (index, match, texte lu)."""
        deadline = time.monotonic() + timeout
        while True:
            for idx, pat in enumerate(patterns):
                m = pat.search(self.buf)
                if m:
                    data, self.buf = self.buf[:m.end()], self.buf[m.end():]
                    return idx, m, data
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                data, self.buf = self.buf, b""
                return -1, None, data
            try:
                self._fill(min(remaining, 0.5))
            except EOFError:
                data, self.buf = self.buf, b""
                return -1, None, data

    def wait_for(self, pattern: Pattern[bytes], timeout: float) -> Optional[int]:
        """Attend un motif SANS consommer le tampon ; renvoie sa position ou None."""
        deadline = time.monotonic() + timeout
        while True:
            m = pattern.search(self.buf)
            if m:
                return m.start()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                self._fill(min(remaining, 0.5))
            except EOFError:
                return None

    def read_eager(self, wait: float = 0.3) -> bytes:
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if not self._fill(end - time.monotonic()):
                break
        data, self.buf = self.buf, b""
        return data

    def write(self, data: bytes) -> None:
        self.sock.sendall(data.replace(bytes([IAC]), bytes([IAC, IAC])))

    def close(self) -> None:
        try:
            self.sock.close()
        finally:
            self.closed = True


def clean(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace").replace("\r", "")
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)   # séquences ANSI
    text = re.sub(r".\x08", "", text)                       # retours arrière
    return text


IOS_PROMPT = re.compile(rb"(?:^|[\r\n])([A-Za-z0-9_.\-]+)(?:\(([^)]*)\))?([>#]) ?$")
IOS_ASK = [
    IOS_PROMPT,
    re.compile(rb"\[yes/no\]:? ?$"),
    re.compile(rb"\[confirm\] ?$"),
    re.compile(rb"Press RETURN to get started.*$", re.S),
    re.compile(rb"Password: ?$"),
    re.compile(rb"\]\? ?$"),                     # Destination filename [startup-config]?
]
SYSLOG = re.compile(r"^\*?[A-Z][a-z]{2}\s+\d+ [\d:.]+: %[A-Z0-9_]+-\d-")
IOS_ERROR = re.compile(r"^% (Invalid|Incomplete|Ambiguous|Unknown|Bad|Unrecognized).*$", re.M)


class IOSSession:
    """Session sur la console d'un routeur IOS (Dynamips)."""

    def __init__(self, host: str, port: int, name: str = "", boot_timeout: float = 300):
        self.name = name or f"{host}:{port}"
        self.t = Telnet(host, port)
        self.transcript: List[str] = []
        self._wake(boot_timeout)

    def _wake(self, boot_timeout: float) -> None:
        deadline = time.monotonic() + boot_timeout
        while time.monotonic() < deadline:
            self.t.write(b"\r")
            idx, m, data = self.t.expect(IOS_ASK, 5)
            if idx == 0:
                self.prompt = clean(m.group(0)).strip()
                break
            if idx == 1:                       # dialogue de configuration initiale
                self.t.write(b"no\r")
                time.sleep(3)
            time.sleep(1)
        else:
            raise ConsoleError(f"{self.name} : aucun prompt après {boot_timeout:.0f}s")
        time.sleep(0.5)
        self.t.read_eager(0.5)
        self.cmd("end")
        self.cmd("enable")
        self.cmd("terminal length 0")
        self.cmd("terminal width 200")
        self.transcript.clear()

    def cmd(self, line: str, timeout: float = 60) -> str:
        """Envoie une ligne et renvoie la sortie (sans l'écho ni le prompt).

        Piège classique : un message syslog arrivé juste avant (ex. voisin OSPF
        qui tombe) est suivi d'un prompt réaffiché par « logging synchronous ».
        Si on prend ce vieux prompt pour la fin de la commande, la sortie est vide
        et toutes les commandes suivantes sont décalées d'un cran. On jette donc
        tout ce qui précède l'écho de la commande avant d'attendre le prompt.
        """
        self.t.read_eager(0.05)
        self.t.write(line.encode() + b"\r")
        if line.strip():
            pos = self.t.wait_for(re.compile(re.escape(line.strip().encode())), min(timeout, 15))
            if pos is not None:
                start = max(self.t.buf.rfind(b"\n", 0, pos), self.t.buf.rfind(b"\r", 0, pos))
                self.t.buf = self.t.buf[start + 1:]
        idx, m, data = self.t.expect(IOS_ASK, timeout)
        while idx in (1, 2, 5):               # questions interactives
            self.t.write(b"yes\r" if idx == 1 else b"\r")
            idx, m, more = self.t.expect(IOS_ASK, timeout)
            data += more
        if idx == -1:
            raise ConsoleError(f"{self.name} : pas de réponse à « {line} »")
        text = clean(data)
        tail = clean(m.group(0))
        body = text[: len(text) - len(tail)]
        lines = body.split("\n")
        if lines and line.strip() and line.strip() in lines[0]:
            lines = lines[1:]
        # messages syslog affichés au milieu d'une sortie + prompt réaffiché par logging synchronous
        lines = [x for x in lines if not SYSLOG.match(x.strip())]
        while lines and IOS_PROMPT.fullmatch(lines[-1].strip().encode()):
            lines.pop()
        out = "\n".join(lines).strip("\n")
        shown = self.prompt + line
        self.transcript.append(f"{shown}\n{out}" if out else shown)
        self.prompt = tail.strip()
        return out

    prompt = ""

    def configure(self, lines: List[str]) -> List[str]:
        """Passe en mode configuration ; renvoie la liste des erreurs IOS."""
        errors = []
        self.cmd("configure terminal")
        for line in lines:
            out = self.cmd(line.strip())
            m = IOS_ERROR.search(out)
            if m:
                errors.append(f"{line.strip()} -> {m.group(0)}")
        self.cmd("end")
        return errors

    def save(self) -> str:
        return self.cmd("write memory", timeout=120)

    def ping(self, target: str, count: int = 5, source: Optional[str] = None) -> Tuple[int, str]:
        line = f"ping {target} repeat {count} timeout 1"
        if source:
            line += f" source {source}"
        out = self.cmd(line, timeout=30 + count * 3)
        m = re.search(r"Success rate is (\d+) percent \((\d+)/(\d+)\)", out)
        return (int(m.group(2)) if m else 0), out

    def traceroute(self, target: str) -> str:
        return self.cmd(f"traceroute {target} numeric timeout 1 probe 1 ttl 1 8", timeout=90)

    def close(self) -> None:
        self.t.close()


VPCS_PROMPT = re.compile(rb"(?:^|[\r\n])([A-Za-z0-9_\-]+)(?:\[\d+\])?> ?$")


class VPCSSession:
    """Session sur un PC virtuel VPCS."""

    def __init__(self, host: str, port: int, name: str = "", boot_timeout: float = 60):
        self.name = name or f"{host}:{port}"
        self.t = Telnet(host, port)
        self.transcript: List[str] = []
        deadline = time.monotonic() + boot_timeout
        while time.monotonic() < deadline:
            self.t.write(b"\r")
            idx, _, _ = self.t.expect([VPCS_PROMPT], 3)
            if idx == 0:
                break
        else:
            raise ConsoleError(f"{self.name} : prompt VPCS introuvable")
        self.t.read_eager(0.5)

    def cmd(self, line: str, timeout: float = 60) -> str:
        self.t.write(line.encode() + b"\r")
        idx, m, data = self.t.expect([VPCS_PROMPT], timeout)
        if idx == -1:
            raise ConsoleError(f"{self.name} : pas de réponse à « {line} »")
        text = clean(data)
        body = text[: len(text) - len(clean(m.group(0)))]
        lines = body.split("\n")
        if lines and line in lines[0]:
            lines = lines[1:]
        out = "\n".join(lines).strip("\n")
        self.transcript.append(f"{self.name}> {line}\n{out}" if out else f"{self.name}> {line}")
        return out

    def configure(self, lines: List[str], dhcp_retries: int = 4) -> List[str]:
        errors = []
        for line in lines:
            out = self.cmd(line, timeout=90)
            if line == "ip dhcp":
                tries = 1
                while "DORA" not in out and tries < dhcp_retries:
                    time.sleep(5)
                    out = self.cmd(line, timeout=90)
                    tries += 1
                if "DORA" not in out:
                    errors.append(f"ip dhcp -> aucun bail obtenu ({out.strip()[:80]})")
            elif "Invalid" in out or "error" in out.lower():
                errors.append(f"{line} -> {out.strip()}")
        self.cmd("save")
        return errors

    def address(self) -> Optional[str]:
        out = self.cmd("show ip")
        m = re.search(r"IP/MASK\s*:\s*(\d+\.\d+\.\d+\.\d+)/(\d+)", out)
        if m and m.group(1) != "0.0.0.0":
            return m.group(1)
        return None

    def ping(self, target: str, count: int = 5) -> Tuple[int, str]:
        out = self.cmd(f"ping {target} -c {count}", timeout=30 + count * 3)
        replies = len(re.findall(r"bytes from .* icmp_seq=", out))
        return replies, out

    def traceroute(self, target: str) -> str:
        return self.cmd(f"trace {target} -P 1 -m 8", timeout=90)

    def close(self) -> None:
        self.t.close()
