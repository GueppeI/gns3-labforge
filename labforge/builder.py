"""Construction du lab dans GNS3 et envoi des configurations par les consoles."""
from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .console import IOSSession, VPCSSession
from .gns3 import GNS3, GNS3Error
from .model import Endpoint, Lab, Node
from .render import render_cfg_file, render_node

Log = Callable[[str], None]


def link_key(a: Endpoint, b: Endpoint) -> str:
    return "|".join(sorted((str(a), str(b))))


class State:
    """Ce que labforge sait du projet GNS3 créé (out/<lab>/state.json)."""

    def __init__(self, path: Path, data: Optional[dict] = None):
        self.path = path
        self.data = data or {"project_id": None, "nodes": {}, "links": {}}

    @classmethod
    def load(cls, out_dir: Path) -> "State":
        p = out_dir / "state.json"
        if not p.exists():
            raise GNS3Error(f"{p} introuvable : lancez d'abord « labforge up »")
        return cls(p, json.loads(p.read_text()))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2))

    @property
    def project_id(self) -> str:
        return self.data["project_id"]

    def console(self, node: str) -> tuple:
        n = self.data["nodes"][node]
        return n["console_host"], n["console"]


def _layout(lab: Lab) -> Dict[str, tuple]:
    """Positions : celles du YAML, sinon disposition en cercle."""
    pos = {}
    missing = [n for n in lab.nodes.values() if n.x is None or n.y is None]
    for i, n in enumerate(missing):
        a = 2 * math.pi * i / max(len(missing), 1)
        pos[n.name] = (int(300 * math.cos(a)), int(220 * math.sin(a)))
    for n in lab.nodes.values():
        if n.x is not None and n.y is not None:
            pos[n.name] = (int(n.x), int(n.y))
    return pos


def _console_host(node: dict) -> str:
    host = node.get("console_host") or "127.0.0.1"
    return "127.0.0.1" if host in ("0.0.0.0", "::", "localhost", "0:0:0:0:0:0:0:0") else host


def up(lab: Lab, api: GNS3, out_dir: Path, force: bool = False, log: Log = print) -> State:
    log(f"serveur GNS3 {api.version()} ({api.url})")
    existing = api.project_by_name(lab.name)
    if existing:
        if not force:
            raise GNS3Error(f"le projet « {lab.name} » existe déjà (utilisez --force pour le recréer)")
        log(f"suppression de l'ancien projet {existing['project_id']}")
        api.delete_project(existing["project_id"])

    project = api.create_project(lab.name)
    pid = project["project_id"]
    state = State(out_dir / "state.json")
    state.data["project_id"] = pid
    state.data["server"] = api.url
    log(f"projet créé : {lab.name} ({pid})")

    templates = api.templates()
    by_lower = {k.lower(): v for k, v in templates.items()}
    pos = _layout(lab)
    created: Dict[str, dict] = {}
    for node in lab.nodes.values():
        tpl = by_lower.get(node.template.lower())
        if tpl is None:
            raise GNS3Error(f"{node.name} : template '{node.template}' absent du serveur")
        x, y = pos[node.name]
        n = api.add_node(pid, tpl["template_id"], node.name, x, y)
        created[node.name] = n
        log(f"  + {node.name:<8} {node.template}")

    # ports réels -> (adapter, port)
    ports = {name: {p["name"]: (p["adapter_number"], p["port_number"]) for p in n["ports"]}
             for name, n in created.items()}
    for link in lab.links:
        ends = []
        for ep in (link.a, link.b):
            if ep.interface not in ports[ep.node]:
                raise GNS3Error(f"{ep} : port absent (ports réels : {', '.join(ports[ep.node])})")
            adapter, port = ports[ep.node][ep.interface]
            ends.append({"node_id": created[ep.node]["node_id"],
                         "adapter_number": adapter, "port_number": port})
        lk = api.add_link(pid, ends[0], ends[1])
        state.data["links"][link_key(link.a, link.b)] = lk["link_id"]
        log(f"  ~ {link.a} <-> {link.b}")

    tx, ty = _title_pos(pos)
    api.add_drawing(pid, _title_svg(lab), tx, ty)

    log("démarrage de tous les nœuds…")
    api.start_all(pid)
    api.wait_status(pid, "started", 180)
    for n in api.nodes(pid):
        state.data["nodes"][n["name"]] = {
            "node_id": n["node_id"], "console": n["console"], "console_host": _console_host(n),
            "type": n["node_type"]}
    state.save()
    log(f"état enregistré dans {state.path}")
    return state


def _title_pos(pos: Dict[str, tuple]) -> tuple:
    return min(p[0] for p in pos.values()) - 60, min(p[1] for p in pos.values()) - 50


def _title_svg(lab: Lab) -> str:
    return (f'<svg width="300" height="24"><text font-family="Helvetica" font-size="14" '
            f'font-weight="bold" fill="#1f3a93">{_xml(lab.name)}</text></svg>')


def layout(lab: Lab, api: GNS3, state: State, log: Log = print) -> None:
    """Réapplique les positions du YAML sur un projet existant (sans le reconstruire)."""
    pid = state.project_id
    pos = _layout(lab)
    for node in api.nodes(pid):
        if node["name"] in pos:
            x, y = pos[node["name"]]
            api.request("PUT", f"/projects/{pid}/nodes/{node['node_id']}", {"x": x, "y": y})
            log(f"  {node['name']:<8} -> ({x}, {y})")
    tx, ty = _title_pos(pos)
    for d in api.request("GET", f"/projects/{pid}/drawings"):
        api.request("PUT", f"/projects/{pid}/drawings/{d['drawing_id']}", {"x": tx, "y": ty, "svg": _title_svg(lab)})


def _xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def open_session(node: Node, state: State, boot_timeout: float = 300):
    host, port = state.console(node.name)
    if node.kind == "vpcs":
        return VPCSSession(host, port, node.name)
    return IOSSession(host, port, node.name, boot_timeout=boot_timeout)


def _configure_one(node: Node, state: State, out_dir: Path) -> List[str]:
    t0 = time.monotonic()
    s = open_session(node, state)
    try:
        errors = s.configure(render_node(node))
        if node.kind == "router":
            s.save()
            running = s.cmd("show running-config")
            (out_dir / "running").mkdir(parents=True, exist_ok=True)
            (out_dir / "running" / f"{node.name}.txt").write_text(running + "\n")
        (out_dir / "logs").mkdir(parents=True, exist_ok=True)
        (out_dir / "logs" / f"{node.name}-config.txt").write_text("\n".join(s.transcript) + "\n")
    finally:
        s.close()
    return [f"{node.name} ({time.monotonic() - t0:.0f}s)"] + errors


def configure(lab: Lab, state: State, out_dir: Path, settle: Optional[int] = None,
              log: Log = print) -> Dict[str, List[str]]:
    (out_dir / "configs").mkdir(parents=True, exist_ok=True)
    for node in lab.nodes.values():
        if node.kind != "switch":
            (out_dir / "configs" / f"{node.name}.cfg").write_text(render_cfg_file(node))

    results: Dict[str, List[str]] = {}

    def batch(nodes: List[Node]) -> None:
        if not nodes:
            return
        with ThreadPoolExecutor(max_workers=len(nodes)) as pool:
            futures = {n.name: pool.submit(_configure_one, n, state, out_dir) for n in nodes}
            for name, f in futures.items():
                try:
                    res = f.result()
                except Exception as e:  # noqa: BLE001 - on veut continuer avec les autres nœuds
                    res = [name, f"échec : {e}"]
                results[name] = res[1:]
                status = "OK" if len(res) == 1 else f"{len(res) - 1} erreur(s)"
                log(f"  {res[0]:<20} {status}")
                for e in res[1:]:
                    log(f"      ! {e}")

    routers = [n for n in lab.nodes.values() if n.kind == "router"]
    pcs = [n for n in lab.nodes.values() if n.kind == "vpcs"]
    log(f"configuration de {len(routers)} routeur(s) en parallèle…")
    batch(routers)
    wait = lab.settle if settle is None else settle
    if pcs and wait:
        log(f"attente de {wait}s (convergence du routage avant les clients DHCP)…")
        time.sleep(wait)
    log(f"configuration de {len(pcs)} PC…")
    batch(pcs)
    return results


def down(api: GNS3, state: State) -> None:
    api.stop_all(state.project_id)


def destroy(api: GNS3, state: State) -> None:
    api.delete_project(state.project_id)
    state.path.unlink(missing_ok=True)
