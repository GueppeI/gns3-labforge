"""Validation hors-ligne d'un lab : on trouve les erreurs AVANT de démarrer GNS3.

Contrôles effectués :
  * câblage : nœuds/interfaces existants, interface utilisée deux fois ;
  * adressage : doublons, adresse réseau/broadcast, sous-réseaux incohérents
    dans un même domaine de diffusion (calculé à travers les switches) ;
  * routage : next-hop des routes statiques joignable, voisins OSPF dans
    la même aire, OSPF activé d'un seul côté d'un lien ;
  * services : passerelle des PC, pools DHCP joignables (local ou relais),
    interfaces NAT, ACL référencées mais non définies ;
  * tests : nœuds et interfaces référencés existants.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Dict, List, Optional, Set

from .model import Endpoint, Interface, Lab, Node


@dataclass
class Issue:
    level: str        # "error" | "warning"
    where: str
    message: str

    def __str__(self) -> str:
        icon = "✗" if self.level == "error" else "!"
        return f"{icon} [{self.where}] {self.message}"


class _UnionFind:
    def __init__(self) -> None:
        self.parent: Dict[Endpoint, Endpoint] = {}

    def find(self, x: Endpoint) -> Endpoint:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: Endpoint, b: Endpoint) -> None:
        self.parent[self.find(a)] = self.find(b)


def broadcast_domains(lab: Lab) -> List[Set[Endpoint]]:
    """Regroupe les interfaces reliées au même segment L2.

    Un switch GNS3 « Ethernet switch » est un seul VLAN : tous ses ports
    sont donc dans le même domaine.
    """
    uf = _UnionFind()
    for link in lab.links:
        uf.union(link.a, link.b)
    for node in lab.nodes.values():
        if node.kind == "switch":
            ports = [Endpoint(node.name, p) for p in node.ports]
            for p in ports[1:]:
                uf.union(ports[0], p)
    groups: Dict[Endpoint, Set[Endpoint]] = {}
    for ep in list(uf.parent):
        groups.setdefault(uf.find(ep), set()).add(ep)
    used = {l.a for l in lab.links} | {l.b for l in lab.links}
    return [g for g in groups.values() if g & used]


def _iface(lab: Lab, ep: Endpoint) -> Optional[Interface]:
    node = lab.nodes.get(ep.node)
    return node.interfaces.get(ep.interface) if node else None


def ospf_interfaces(node: Node) -> List[Interface]:
    if not node.ospf:
        return []
    if node.ospf.interfaces is None:
        return node.ip_interfaces()
    return [node.interfaces[i] for i in node.ospf.interfaces if i in node.interfaces]


def validate(lab: Lab) -> List[Issue]:
    issues: List[Issue] = [Issue("warning", "fichier", w) for w in lab.warnings]

    def err(where: str, msg: str) -> None:
        issues.append(Issue("error", where, msg))

    def warn(where: str, msg: str) -> None:
        issues.append(Issue("warning", where, msg))

    # ---------------------------------------------------------------- câblage
    used: Dict[Endpoint, int] = {}
    for i, link in enumerate(lab.links, 1):
        for ep in (link.a, link.b):
            node = lab.nodes.get(ep.node)
            if node is None:
                err(f"lien {i}", f"nœud inconnu '{ep.node}'")
                continue
            if node.ports and ep.interface not in node.ports:
                err(f"lien {i}", f"{ep} n'existe pas sur un {node.template} "
                                 f"(ports : {', '.join(node.ports)})")
            if ep in used:
                err(f"lien {i}", f"{ep} est déjà câblé (lien {used[ep]})")
            used[ep] = i
        if link.a.node == link.b.node:
            err(f"lien {i}", "un nœud ne peut pas être relié à lui-même")

    for node in lab.nodes.values():
        for ifname in node.interfaces:
            if ifname.startswith("Loopback"):
                continue
            if node.ports and ifname not in node.ports:
                err(node.name, f"{ifname} n'existe pas sur un {node.template}")
            elif node.kind == "router" and Endpoint(node.name, ifname) not in used \
                    and node.interfaces[ifname].ip is not None:
                warn(node.name, f"{ifname} a une adresse mais n'est pas câblée")
        if node.kind == "vpcs" and Endpoint(node.name, "Ethernet0") not in used:
            warn(node.name, "PC non câblé")

    # ---------------------------------------------------------------- adressage
    seen: Dict[ipaddress.IPv4Address, str] = {}
    for node in lab.nodes.values():
        for iface in node.ip_interfaces():
            ip = iface.ip
            where = f"{node.name} {iface.name}"
            if ip.ip in seen:
                err(where, f"adresse {ip.ip} déjà utilisée par {seen[ip.ip]}")
            seen[ip.ip] = where
            net = ip.network
            if net.prefixlen < 31 and ip.ip in (net.network_address, net.broadcast_address):
                err(where, f"{ip} est l'adresse réseau ou broadcast")

    domains = broadcast_domains(lab)
    for dom in domains:
        l3 = [(ep, _iface(lab, ep)) for ep in sorted(dom, key=str)]
        l3 = [(ep, i) for ep, i in l3 if i is not None and i.ip is not None]
        nets = {i.ip.network for _, i in l3}
        if len(nets) > 1:
            detail = ", ".join(f"{ep}={i.ip}" for ep, i in l3)
            err("segment", f"sous-réseaux différents sur le même segment : {detail}")

    # adresses de chaque domaine -> pour vérifier passerelles et relais
    dom_of: Dict[Endpoint, int] = {}
    for idx, dom in enumerate(domains):
        for ep in dom:
            dom_of[ep] = idx

    def routers_ips_in_domain(idx: int) -> Dict[ipaddress.IPv4Address, Endpoint]:
        out = {}
        for ep in domains[idx]:
            node = lab.nodes.get(ep.node)
            iface = _iface(lab, ep)
            if node and node.kind == "router" and iface and iface.ip:
                out[iface.ip.ip] = ep
        return out

    # ---------------------------------------------------------------- PC
    pools = [(n, p) for n in lab.nodes.values() for p in n.dhcp]
    for node in lab.nodes.values():
        if node.kind != "vpcs":
            continue
        ep = Endpoint(node.name, "Ethernet0")
        idx = dom_of.get(ep)
        iface = node.interfaces["Ethernet0"]
        if node.dhcp_client:
            if idx is None:
                continue
            gw_ifaces = [(e, _iface(lab, e)) for e in domains[idx]]
            served = False
            for e, gi in gw_ifaces:
                if not gi or not gi.ip or lab.nodes[e.node].kind != "router":
                    continue
                local = any(p.network == gi.ip.network for p in lab.nodes[e.node].dhcp)
                relay = gi.helper is not None and any(p.network == gi.ip.network for _, p in pools)
                if local or relay:
                    served = True
            if not served:
                err(node.name, "client DHCP mais aucun pool (local ou via ip helper) ne dessert ce segment")
            continue
        if iface.ip is None:
            warn(node.name, "PC sans adresse IP")
            continue
        if node.gateway is None:
            warn(node.name, "pas de passerelle : le PC ne sortira pas de son réseau")
        elif node.gateway not in iface.ip.network:
            err(node.name, f"passerelle {node.gateway} hors du réseau {iface.ip.network}")
        elif idx is not None and node.gateway not in routers_ips_in_domain(idx):
            err(node.name, f"passerelle {node.gateway} : aucun routeur n'a cette adresse sur le segment")

    # ---------------------------------------------------------------- routage
    for node in lab.nodes.values():
        connected = [i.ip.network for i in node.ip_interfaces()]
        for net, nh in node.static_routes:
            if not any(nh in c for c in connected):
                err(node.name, f"route {net} : next-hop {nh} n'est sur aucun réseau connecté")
        for pool in node.dhcp:
            w = f"{node.name} pool {pool.name}"
            if pool.gateway not in pool.network:
                err(w, f"default-router {pool.gateway} hors de {pool.network}")
            for a, b in pool.exclude:
                if a not in pool.network or b not in pool.network:
                    err(w, f"exclusion {a}-{b} hors de {pool.network}")
            if not any(pool.network == c for c in connected):
                relayed = any(i.helper is not None and i.ip and i.ip.network == pool.network
                              for n in lab.nodes.values() for i in n.interfaces.values())
                if not relayed:
                    warn(w, "aucune interface locale ni relais (ip helper) sur ce réseau")
        if node.ospf:
            for name in (node.ospf.interfaces or []) + node.ospf.passive:
                if name not in node.interfaces:
                    err(node.name, f"OSPF : interface {name} inconnue")
        if node.nat:
            out_if = node.interfaces.get(node.nat.overload)
            if out_if is None:
                err(node.name, f"NAT : interface {node.nat.overload} inconnue")
            elif out_if.nat != "outside":
                err(node.name, f"NAT : {node.nat.overload} doit être 'nat: outside'")
            if not any(i.nat == "inside" for i in node.interfaces.values()):
                err(node.name, "NAT : aucune interface 'nat: inside'")
        for iface in node.interfaces.values():
            for acl in (iface.acl_in, iface.acl_out):
                if acl and acl not in node.acls:
                    err(node.name, f"{iface.name} : ACL '{acl}' non définie")
            if iface.helper and not any(iface.helper in c for c in connected) \
                    and not any(iface.helper == i.ip.ip for n in lab.nodes.values() for i in n.ip_interfaces()):
                warn(node.name, f"{iface.name} : relais vers {iface.helper}, adresse inconnue du lab")

    # voisinages OSPF lien par lien (routeur <-> routeur en direct)
    for i, link in enumerate(lab.links, 1):
        na, nb = lab.nodes.get(link.a.node), lab.nodes.get(link.b.node)
        if not na or not nb or na.kind != "router" or nb.kind != "router":
            continue
        ia, ib = _iface(lab, link.a), _iface(lab, link.b)
        oa = ia is not None and any(x is ia for x in ospf_interfaces(na))
        ob = ib is not None and any(x is ib for x in ospf_interfaces(nb))
        if oa != ob:
            warn(f"lien {i}", f"OSPF actif d'un seul côté ({link.a} / {link.b}) : pas d'adjacence")
        elif oa and ob:
            if na.ospf.area != nb.ospf.area:
                err(f"lien {i}", f"aires OSPF différentes ({na.ospf.area} / {nb.ospf.area})")
            if ia.name in na.ospf.passive or ib.name in nb.ospf.passive:
                warn(f"lien {i}", "interface passive sur un lien entre routeurs : pas d'adjacence")

    rids = {}
    for node in lab.nodes.values():
        if node.ospf and node.ospf.router_id:
            if node.ospf.router_id in rids:
                err(node.name, f"router-id {node.ospf.router_id} déjà utilisé par {rids[node.ospf.router_id]}")
            rids[node.ospf.router_id] = node.name

    # ---------------------------------------------------------------- tests
    for t in lab.tests:
        p = t.params
        refs = []
        if t.kind in ("ping", "trace", "converge"):
            refs.append(p.get("from"))
            if "to" not in p:
                err(t.name, "destination 'to' manquante")
        elif t.kind == "show":
            refs.append(p.get("node"))
            if "command" not in p:
                err(t.name, "'command' manquant")
        elif t.kind in ("cut_link", "restore_link"):
            if not any({l.a, l.b} == {p["a"], p["b"]} for l in lab.links):
                err(t.name, f"aucun lien {p['a']} <-> {p['b']}")
        elif t.kind in ("shutdown", "no_shutdown"):
            ep = p["endpoint"]
            refs.append(ep.node)
            if ep.node in lab.nodes and ep.interface not in lab.nodes[ep.node].interfaces:
                err(t.name, f"{ep} : interface non déclarée")
        for r in refs:
            if r not in lab.nodes:
                err(t.name, f"nœud inconnu '{r}'")
        to = p.get("to")
        if isinstance(to, str) and ":" not in to and to not in lab.nodes:
            try:
                ipaddress.IPv4Address(to)
            except ValueError:
                err(t.name, f"destination '{to}' : ni une IP ni un nœud du lab")
        if t.kind == "ping" and p.get("expect", "success") not in ("success", "failure"):
            err(t.name, "expect doit valoir success ou failure")

    return issues


def has_errors(issues: List[Issue]) -> bool:
    return any(i.level == "error" for i in issues)
