"""Exécution des tests déclarés dans le YAML sur le lab qui tourne."""
from __future__ import annotations

import ipaddress
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional

from .builder import State, link_key, open_session
from .gns3 import GNS3
from .model import Lab, TestCase, normalize_ifname

Log = Callable[[str], None]


@dataclass
class Result:
    name: str
    kind: str
    passed: bool
    seconds: float
    detail: str
    output: str = ""
    metric: Optional[float] = None
    started: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


class Runner:
    def __init__(self, lab: Lab, state: State, api: Optional[GNS3] = None, log: Log = print):
        self.lab, self.state, self.api, self.log = lab, state, api, log
        self.sessions: Dict[str, object] = {}

    # ------------------------------------------------------------ utilitaires
    def session(self, name: str):
        if name not in self.sessions:
            self.sessions[name] = open_session(self.lab.nodes[name], self.state)
        s = self.sessions[name]
        s.transcript.clear()
        return s

    def close(self) -> None:
        for s in self.sessions.values():
            try:
                s.close()
            except OSError:
                pass
        self.sessions.clear()

    def resolve(self, target: str) -> str:
        """IP littérale, NOEUD:interface, ou nom de nœud (adresse DHCP lue sur le PC)."""
        try:
            return str(ipaddress.IPv4Address(target))
        except ValueError:
            pass
        if ":" in target:
            node, ifname = target.split(":", 1)
            iface = self.lab.nodes[node].interfaces[normalize_ifname(ifname)]
            return str(iface.ip.ip)
        node = self.lab.nodes[target]
        if node.kind == "vpcs":
            if node.dhcp_client:
                addr = self.session(target).address()
                if not addr:
                    raise RuntimeError(f"{target} n'a pas d'adresse DHCP")
                return addr
            return str(node.interfaces["Ethernet0"].ip.ip)
        loop = [i for i in node.ip_interfaces() if i.name.startswith("Loopback")]
        ifaces = loop or node.ip_interfaces()
        return str(ifaces[0].ip.ip)

    # ------------------------------------------------------------ tests
    def run(self, tests: Optional[List[TestCase]] = None) -> List[Result]:
        results = []
        for t in tests if tests is not None else self.lab.tests:
            t0 = time.monotonic()
            try:
                passed, detail, output, metric = getattr(self, f"t_{t.kind}")(t.params)
            except Exception as e:  # noqa: BLE001 - un test qui plante = test échoué
                passed, detail, output, metric = False, f"erreur : {e}", "", None
            r = Result(t.name, t.kind, passed, round(time.monotonic() - t0, 1), detail, output, metric)
            results.append(r)
            mark = "✓" if passed else "✗"
            self.log(f"  {mark} {t.name:<48} {detail}")
        self.close()
        return results

    def t_ping(self, p: dict):
        src = p["from"]
        target = self.resolve(str(p["to"]))
        count = int(p.get("count", 5))
        s = self.session(src)
        replies, _ = s.ping(target, count) if self.lab.nodes[src].kind == "vpcs" \
            else s.ping(target, count, p.get("source"))
        expect = p.get("expect", "success")
        ok = replies > 0 if expect == "success" else replies == 0
        label = f"{p['to']}" + (f" ({target})" if target != str(p["to"]) else "")
        detail = f"{replies}/{count} réponses vers {label}, attendu : {'succès' if expect == 'success' else 'échec'}"
        return ok, detail, "\n".join(s.transcript), None

    def t_show(self, p: dict):
        s = self.session(p["node"])
        out = s.cmd(p["command"], timeout=float(p.get("timeout", 60)))
        problems = []
        if "match" in p:
            n = len(re.findall(p["match"], out, re.M))
            if "count" in p and n != int(p["count"]):
                problems.append(f"« {p['match']} » trouvé {n} fois au lieu de {p['count']}")
            elif "count" not in p and n == 0:
                problems.append(f"« {p['match']} » absent")
        if "absent" in p and re.search(p["absent"], out, re.M):
            problems.append(f"« {p['absent']} » présent alors qu'il ne devrait pas")
        detail = "; ".join(problems) if problems else (
            f"« {p.get('match', '')} »" + (f" ×{p['count']}" if "count" in p else "") + " trouvé")
        return not problems, detail, "\n".join(s.transcript), None

    def t_trace(self, p: dict):
        target = self.resolve(str(p["to"]))
        s = self.session(p["from"])
        out = s.traceroute(target)
        hops = re.findall(r"^\s*(\d+)\s+(\d+\.\d+\.\d+\.\d+)", out, re.M)
        path = [ip for _, ip in hops]
        problems = []
        via = p.get("via")
        for v in ([via] if isinstance(via, str) else via or []):
            if v not in path:
                problems.append(f"ne passe pas par {v}")
        nvia = p.get("not_via")
        for v in ([nvia] if isinstance(nvia, str) else nvia or []):
            if v in path:
                problems.append(f"passe par {v}")
        detail = "chemin : " + " → ".join(path or ["?"])
        if problems:
            detail += " (" + ", ".join(problems) + ")"
        return not problems and bool(path), detail, "\n".join(s.transcript), None

    def t_converge(self, p: dict):
        """Ping en boucle jusqu'à la première réponse : mesure le temps de reconvergence."""
        target = self.resolve(str(p["to"]))
        timeout = float(p.get("timeout", 120))
        s = self.session(p["from"])
        t0 = time.monotonic()
        attempts = 0
        while time.monotonic() - t0 < timeout:
            attempts += 1
            replies, _ = s.ping(target, 1)
            if replies:
                dt = time.monotonic() - t0
                s.transcript[:] = s.transcript[-3:]
                return True, f"{p['to']} joignable après {dt:.1f}s ({attempts} essais)", \
                    "\n".join(s.transcript), round(dt, 1)
            time.sleep(0.5)
        s.transcript[:] = s.transcript[-3:]
        return False, f"{p['to']} toujours injoignable après {timeout:.0f}s", "\n".join(s.transcript), None

    def t_wait(self, p: dict):
        time.sleep(p["seconds"])
        return True, f"pause de {p['seconds']}s", "", None

    def _link(self, p: dict, suspend: bool):
        if self.api is None:
            raise RuntimeError("API GNS3 nécessaire pour couper un lien")
        lid = self.state.data["links"][link_key(p["a"], p["b"])]
        self.api.suspend_link(self.state.project_id, lid, suspend)
        verb = "coupé (câble suspendu)" if suspend else "rétabli"
        return True, f"lien {p['a']} ↔ {p['b']} {verb}", "", None

    def t_cut_link(self, p: dict):
        return self._link(p, True)

    def t_restore_link(self, p: dict):
        return self._link(p, False)

    def _shut(self, p: dict, shut: bool):
        ep = p["endpoint"]
        s = self.session(ep.node)
        errors = s.configure([f"interface {ep.interface}", "shutdown" if shut else "no shutdown"])
        return not errors, f"{ep} {'shutdown' if shut else 'no shutdown'}", "\n".join(s.transcript), None

    def t_shutdown(self, p: dict):
        return self._shut(p, True)

    def t_no_shutdown(self, p: dict):
        return self._shut(p, False)
