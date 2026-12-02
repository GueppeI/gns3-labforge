"""Chargement d'un fichier de lab YAML vers un modèle Python typé.

Le fichier décrit les équipements, leurs interfaces, le routage (statique,
OSPF), les services (DHCP, NAT, ACL), les câbles et les tests à exécuter.
Ce module ne parle jamais à GNS3 : il ne fait que lire et normaliser.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml


class LabError(Exception):
    """Erreur de description du lab (fichier YAML invalide)."""


# Ports connus des templates utilisés dans les TP (utilisés hors-ligne par
# la validation ; au moment du build, les vrais ports viennent de GNS3).
PORT_CATALOG: Dict[str, List[str]] = {
    "c7200": ["FastEthernet0/0", "FastEthernet1/0", "FastEthernet1/1",
              "FastEthernet2/0", "FastEthernet2/1"],
    "c3725": ["FastEthernet0/0", "FastEthernet0/1", "FastEthernet1/0"],
    "vpcs": ["Ethernet0"],
    "switch": [f"Ethernet{i}" for i in range(8)],
}

_IF_PREFIXES = {
    "fastethernet": "FastEthernet", "fa": "FastEthernet", "f": "FastEthernet",
    "gigabitethernet": "GigabitEthernet", "gi": "GigabitEthernet", "g": "GigabitEthernet",
    "ethernet": "Ethernet", "eth": "Ethernet", "e": "Ethernet",
    "loopback": "Loopback", "lo": "Loopback",
    "serial": "Serial", "s": "Serial",
}


def normalize_ifname(name: str) -> str:
    """'f1/0' -> 'FastEthernet1/0', 'lo0' -> 'Loopback0', 'e0' -> 'Ethernet0'."""
    m = re.fullmatch(r"\s*([A-Za-z]+)\s*(\d+(?:/\d+)*(?:\.\d+)?)\s*", str(name))
    if not m:
        raise LabError(f"nom d'interface invalide : {name!r}")
    prefix, num = m.group(1).lower(), m.group(2)
    if prefix not in _IF_PREFIXES:
        raise LabError(f"type d'interface inconnu : {name!r}")
    return _IF_PREFIXES[prefix] + num


def short_ifname(name: str) -> str:
    """'FastEthernet1/0' -> 'Fa1/0' (pour les schémas)."""
    for full, short in (("FastEthernet", "Fa"), ("GigabitEthernet", "Gi"),
                        ("Loopback", "Lo"), ("Ethernet", "e"), ("Serial", "Se")):
        if name.startswith(full):
            return short + name[len(full):]
    return name


def kind_of(template: str) -> str:
    t = template.lower()
    if t == "vpcs":
        return "vpcs"
    if "switch" in t:
        return "switch"
    return "router"


@dataclass
class Interface:
    name: str
    ip: Optional[ipaddress.IPv4Interface] = None
    description: str = ""
    nat: Optional[str] = None             # "inside" | "outside"
    helper: Optional[ipaddress.IPv4Address] = None
    acl_in: Optional[str] = None
    acl_out: Optional[str] = None
    shutdown: bool = False


@dataclass
class DhcpPool:
    name: str
    network: ipaddress.IPv4Network
    gateway: ipaddress.IPv4Address
    dns: List[ipaddress.IPv4Address] = field(default_factory=list)
    exclude: List[Tuple[ipaddress.IPv4Address, ipaddress.IPv4Address]] = field(default_factory=list)
    domain: str = ""
    lease_days: int = 1


@dataclass
class Ospf:
    process: int = 1
    area: int = 0
    router_id: Optional[ipaddress.IPv4Address] = None
    interfaces: Optional[List[str]] = None   # None = toutes les interfaces avec IP
    passive: List[str] = field(default_factory=list)
    default_originate: bool = False


@dataclass
class Nat:
    overload: str                              # interface de sortie (PAT)
    inside_networks: List[ipaddress.IPv4Network]
    static: List[Tuple[ipaddress.IPv4Address, ipaddress.IPv4Address]] = field(default_factory=list)


@dataclass
class Node:
    name: str
    template: str
    kind: str
    x: Optional[int] = None
    y: Optional[int] = None
    interfaces: Dict[str, Interface] = field(default_factory=dict)
    static_routes: List[Tuple[ipaddress.IPv4Network, ipaddress.IPv4Address]] = field(default_factory=list)
    ospf: Optional[Ospf] = None
    dhcp: List[DhcpPool] = field(default_factory=list)
    nat: Optional[Nat] = None
    acls: Dict[str, List[str]] = field(default_factory=dict)
    extra: List[str] = field(default_factory=list)
    # VPCS
    dhcp_client: bool = False
    gateway: Optional[ipaddress.IPv4Address] = None

    @property
    def ports(self) -> List[str]:
        return PORT_CATALOG.get(self.template.lower(), PORT_CATALOG.get(self.kind, []))

    def ip_interfaces(self) -> List[Interface]:
        return [i for i in self.interfaces.values() if i.ip is not None]


@dataclass(frozen=True)
class Endpoint:
    node: str
    interface: str

    def __str__(self) -> str:
        return f"{self.node}:{self.interface}"


@dataclass
class Link:
    a: Endpoint
    b: Endpoint


@dataclass
class TestCase:
    name: str
    kind: str
    params: Dict[str, Any]


@dataclass
class Lab:
    name: str
    nodes: Dict[str, Node]
    links: List[Link]
    tests: List[TestCase]
    settle: int = 30
    description: str = ""
    path: Optional[Path] = None
    warnings: List[str] = field(default_factory=list)


# --------------------------------------------------------------------------- parsing

TEST_KINDS = ("ping", "show", "trace", "converge", "wait",
              "cut_link", "restore_link", "shutdown", "no_shutdown")


def _ip(value: Any, what: str) -> ipaddress.IPv4Address:
    try:
        return ipaddress.IPv4Address(str(value))
    except ValueError as e:
        raise LabError(f"{what} : adresse IPv4 invalide {value!r}") from e


def _iface(value: Any, what: str) -> ipaddress.IPv4Interface:
    if "/" not in str(value):
        raise LabError(f"{what} : préfixe manquant dans {value!r} (ex. 10.0.0.1/30)")
    try:
        return ipaddress.IPv4Interface(str(value))
    except ValueError as e:
        raise LabError(f"{what} : adresse invalide {value!r}") from e


def _net(value: Any, what: str) -> ipaddress.IPv4Network:
    try:
        return ipaddress.IPv4Network(str(value), strict=True)
    except ValueError as e:
        raise LabError(f"{what} : réseau invalide {value!r}") from e


def parse_endpoint(text: str) -> Endpoint:
    if ":" not in str(text):
        raise LabError(f"extrémité de lien invalide {text!r} (attendu NOEUD:interface)")
    node, ifname = str(text).split(":", 1)
    return Endpoint(node.strip(), normalize_ifname(ifname))


def _parse_interface(node: str, name: str, spec: Any) -> Interface:
    ifname = normalize_ifname(name)
    where = f"{node} {ifname}"
    if spec is None:
        return Interface(ifname)
    if isinstance(spec, str):
        return Interface(ifname, ip=_iface(spec, where))
    if not isinstance(spec, dict):
        raise LabError(f"{where} : format d'interface invalide")
    nat = spec.get("nat")
    if nat not in (None, "inside", "outside"):
        raise LabError(f"{where} : nat doit valoir inside ou outside")
    return Interface(
        ifname,
        ip=_iface(spec["ip"], where) if spec.get("ip") else None,
        description=str(spec.get("description", "")),
        nat=nat,
        helper=_ip(spec["helper"], f"{where} helper") if spec.get("helper") else None,
        acl_in=spec.get("acl_in"),
        acl_out=spec.get("acl_out"),
        shutdown=bool(spec.get("shutdown", False)),
    )


def _parse_range(text: str, what: str) -> Tuple[ipaddress.IPv4Address, ipaddress.IPv4Address]:
    parts = [p.strip() for p in str(text).split("-")]
    if len(parts) == 1:
        a = _ip(parts[0], what)
        return a, a
    if len(parts) != 2:
        raise LabError(f"{what} : plage invalide {text!r}")
    a, b = _ip(parts[0], what), _ip(parts[1], what)
    if int(b) < int(a):
        raise LabError(f"{what} : plage inversée {text!r}")
    return a, b


def _parse_node(name: str, spec: Dict[str, Any], defaults: Dict[str, Any]) -> Node:
    if not isinstance(spec, dict):
        raise LabError(f"{name} : la définition doit être un dictionnaire")
    template = str(spec.get("template", defaults.get("template", "c7200")))
    node = Node(name=name, template=template, kind=spec.get("kind", kind_of(template)),
                x=spec.get("x"), y=spec.get("y"))

    if node.kind == "vpcs":
        ip = spec.get("ip")
        if ip == "dhcp":
            node.dhcp_client = True
        elif ip:
            node.interfaces["Ethernet0"] = Interface("Ethernet0", ip=_iface(ip, name))
        if spec.get("gateway"):
            node.gateway = _ip(spec["gateway"], f"{name} gateway")
        node.interfaces.setdefault("Ethernet0", Interface("Ethernet0"))
        return node

    for ifname, ispec in (spec.get("interfaces") or {}).items():
        iface = _parse_interface(name, ifname, ispec)
        node.interfaces[iface.name] = iface

    for route in spec.get("static_routes") or []:
        parts = str(route).split()
        if len(parts) != 2:
            raise LabError(f"{name} : route statique invalide {route!r} (attendu 'réseau/préfixe next-hop')")
        node.static_routes.append((_net(parts[0], f"{name} route"), _ip(parts[1], f"{name} next-hop")))

    if spec.get("ospf") is not None:
        o = spec["ospf"] or {}
        node.ospf = Ospf(
            process=int(o.get("process", 1)),
            area=int(o.get("area", 0)),
            router_id=_ip(o["router_id"], f"{name} router-id") if o.get("router_id") else None,
            interfaces=[normalize_ifname(i) for i in o["interfaces"]] if o.get("interfaces") else None,
            passive=[normalize_ifname(i) for i in o.get("passive", [])],
            default_originate=bool(o.get("default_originate", False)),
        )

    for pool in spec.get("dhcp") or []:
        pname = pool.get("pool") or pool.get("name")
        if not pname:
            raise LabError(f"{name} : pool DHCP sans nom")
        w = f"{name} pool {pname}"
        node.dhcp.append(DhcpPool(
            name=pname,
            network=_net(pool["network"], w),
            gateway=_ip(pool["gateway"], w),
            dns=[_ip(d, w) for d in (pool.get("dns") or [])] if isinstance(pool.get("dns"), list)
            else ([_ip(pool["dns"], w)] if pool.get("dns") else []),
            exclude=[_parse_range(r, w) for r in pool.get("exclude", [])],
            domain=str(pool.get("domain", "")),
            lease_days=int(pool.get("lease", 1)),
        ))

    if spec.get("nat"):
        n = spec["nat"]
        node.nat = Nat(
            overload=normalize_ifname(n["overload"]),
            inside_networks=[_net(x, f"{name} nat") for x in n.get("inside", [])],
            static=[(_ip(s.split()[0], f"{name} nat"), _ip(s.split()[1], f"{name} nat"))
                    for s in n.get("static", [])],
        )

    for acl_name, lines in (spec.get("acls") or {}).items():
        node.acls[str(acl_name)] = [str(x) for x in lines]
    node.extra = [str(x) for x in spec.get("extra", [])]
    return node


def _parse_test(i: int, spec: Dict[str, Any]) -> TestCase:
    if not isinstance(spec, dict):
        raise LabError(f"test n°{i} : format invalide")
    kinds = [k for k in spec if k in TEST_KINDS]
    if len(kinds) != 1:
        raise LabError(f"test n°{i} : il faut exactement une action parmi {', '.join(TEST_KINDS)}")
    kind = kinds[0]
    params = spec[kind]
    if kind == "wait":
        params = {"seconds": int(params)}
    elif kind in ("cut_link", "restore_link"):
        if not isinstance(params, list) or len(params) != 2:
            raise LabError(f"test n°{i} : {kind} attend [NOEUD:if, NOEUD:if]")
        params = {"a": parse_endpoint(params[0]), "b": parse_endpoint(params[1])}
    elif kind in ("shutdown", "no_shutdown"):
        params = {"endpoint": parse_endpoint(params)}
    elif not isinstance(params, dict):
        raise LabError(f"test n°{i} : paramètres de {kind} invalides")
    name = spec.get("name") or f"{kind} #{i}"
    return TestCase(name=str(name), kind=kind, params=dict(params))


KNOWN_TOP = {"lab", "defaults", "nodes", "links", "tests"}


def load_lab(path: "str | Path") -> Lab:
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise LabError(f"YAML invalide : {e}") from e
    return parse_lab(data, path)


def parse_lab(data: Any, path: Optional[Path] = None) -> Lab:
    if not isinstance(data, dict):
        raise LabError("le fichier doit contenir un dictionnaire YAML")
    warnings = [f"clé inconnue ignorée : '{k}'" for k in data if k not in KNOWN_TOP]
    meta = data.get("lab") or {}
    if not meta.get("name"):
        raise LabError("lab.name est obligatoire")
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", str(meta["name"])):
        raise LabError("lab.name : lettres, chiffres, _ et - uniquement")
    defaults = data.get("defaults") or {}

    nodes: Dict[str, Node] = {}
    for name, spec in (data.get("nodes") or {}).items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_\-]*", str(name)):
            raise LabError(f"nom de nœud invalide : {name!r}")
        nodes[str(name)] = _parse_node(str(name), spec or {}, defaults)
    if not nodes:
        raise LabError("aucun nœud défini")

    links = []
    for i, l in enumerate(data.get("links") or [], 1):
        if not isinstance(l, list) or len(l) != 2:
            raise LabError(f"lien n°{i} : attendu [NOEUD:if, NOEUD:if]")
        links.append(Link(parse_endpoint(l[0]), parse_endpoint(l[1])))

    tests = [_parse_test(i, t) for i, t in enumerate(data.get("tests") or [], 1)]
    return Lab(name=str(meta["name"]), description=str(meta.get("description", "")),
               settle=int(meta.get("settle", 30)), nodes=nodes, links=links,
               tests=tests, path=path, warnings=warnings)
