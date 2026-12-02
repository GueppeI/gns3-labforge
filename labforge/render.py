"""Génération des configurations (IOS, VPCS) et du schéma Mermaid."""
from __future__ import annotations

import ipaddress
from typing import List

from .model import Lab, Node, short_ifname
from .validate import ospf_interfaces


def _wildcard(net: ipaddress.IPv4Network) -> str:
    return str(net.hostmask)


def render_router(node: Node) -> List[str]:
    """Lignes à taper en mode « configure terminal » (sous-modes indentés)."""
    c: List[str] = [f"hostname {node.name}", "no ip domain-lookup",
                    "line console 0", " logging synchronous", " exec-timeout 0 0", "exit"]

    for iface in node.interfaces.values():
        c.append(f"interface {iface.name}")
        if iface.description:
            c.append(f" description {iface.description}")
        if iface.ip:
            c.append(f" ip address {iface.ip.ip} {iface.ip.netmask}")
        if iface.nat:
            c.append(f" ip nat {iface.nat}")
        if iface.helper:
            c.append(f" ip helper-address {iface.helper}")
        if iface.acl_in:
            c.append(f" ip access-group {iface.acl_in} in")
        if iface.acl_out:
            c.append(f" ip access-group {iface.acl_out} out")
        if not iface.name.startswith("Loopback"):
            c.append(" shutdown" if iface.shutdown else " no shutdown")
        c.append("exit")

    for name, lines in node.acls.items():
        c.append(f"ip access-list extended {name}")
        c.extend(f" {line}" for line in lines)
        c.append("exit")

    for net, nh in node.static_routes:
        c.append(f"ip route {net.network_address} {net.netmask} {nh}")

    if node.ospf:
        o = node.ospf
        c.append(f"router ospf {o.process}")
        if o.router_id:
            c.append(f" router-id {o.router_id}")
        nets = []
        for iface in ospf_interfaces(node):
            net = iface.ip.network
            if net not in nets:
                nets.append(net)
                c.append(f" network {net.network_address} {_wildcard(net)} area {o.area}")
        for p in o.passive:
            c.append(f" passive-interface {p}")
        if o.default_originate:
            c.append(" default-information originate")
        c.append("exit")

    for pool in node.dhcp:
        for a, b in pool.exclude:
            c.append(f"ip dhcp excluded-address {a}" + (f" {b}" if b != a else ""))
    for pool in node.dhcp:
        c.append(f"ip dhcp pool {pool.name}")
        c.append(f" network {pool.network.network_address} {pool.network.netmask}")
        c.append(f" default-router {pool.gateway}")
        if pool.dns:
            c.append(" dns-server " + " ".join(str(d) for d in pool.dns))
        if pool.domain:
            c.append(f" domain-name {pool.domain}")
        c.append(f" lease {pool.lease_days}")
        c.append("exit")

    if node.nat:
        c.append("ip access-list standard LABFORGE-NAT")
        c.extend(f" permit {n.network_address} {_wildcard(n)}" for n in node.nat.inside_networks)
        c.append("exit")
        c.append(f"ip nat inside source list LABFORGE-NAT interface {node.nat.overload} overload")
        for inside, outside in node.nat.static:
            c.append(f"ip nat inside source static {inside} {outside}")

    c.extend(node.extra)
    return c


def render_vpcs(node: Node) -> List[str]:
    if node.dhcp_client:
        return ["ip dhcp"]
    iface = node.interfaces.get("Ethernet0")
    if iface is None or iface.ip is None:
        return []
    line = f"ip {iface.ip.ip}/{iface.ip.network.prefixlen}"
    if node.gateway:
        line += f" {node.gateway}"
    return [line]


def render_node(node: Node) -> List[str]:
    if node.kind == "router":
        return render_router(node)
    if node.kind == "vpcs":
        return render_vpcs(node)
    return []


def render_cfg_file(node: Node) -> str:
    """Fichier .cfg lisible (style « show running-config »)."""
    lines = render_node(node)
    if node.kind == "vpcs":
        return "\n".join(lines) + "\n"
    out = ["!", f"! {node.name} - généré par labforge", "!"]
    for line in lines:
        if line == "exit":
            out.append("!")
        else:
            out.append(line)
    out.append("end")
    return "\n".join(out) + "\n"


def mermaid(lab: Lab) -> str:
    """Schéma de la topologie au format Mermaid (rendu par GitHub et HackMD)."""
    out = ["graph LR"]

    def nid(name: str) -> str:
        return name.replace("-", "_")

    for node in lab.nodes.values():
        if node.kind == "switch":
            out.append(f'  {nid(node.name)}{{{{"{node.name}"}}}}')
        elif node.kind == "vpcs":
            addr = "DHCP" if node.dhcp_client else (
                str(node.interfaces["Ethernet0"].ip) if node.interfaces["Ethernet0"].ip else "")
            out.append(f'  {nid(node.name)}(["{node.name}<br/>{addr}"])')
        else:
            extras = []
            if node.ospf:
                extras.append("OSPF")
            if node.nat:
                extras.append("NAT")
            if node.dhcp:
                extras.append("DHCP")
            if node.acls:
                extras.append("ACL")
            label = node.name + "<br/>" + node.template + (" · " + " · ".join(extras) if extras else "")
            out.append(f'  {nid(node.name)}["{label}"]')
    for link in lab.links:
        ia = lab.nodes[link.a.node].interfaces.get(link.a.interface)
        ib = lab.nodes[link.b.node].interfaces.get(link.b.interface)
        net = (ia.ip.network if ia and ia.ip else (ib.ip.network if ib and ib.ip else None))
        label = f"{short_ifname(link.a.interface)} – {short_ifname(link.b.interface)}"
        if net and lab.nodes[link.a.node].kind == "router" and lab.nodes[link.b.node].kind == "router":
            label += f"<br/>{net}"
        out.append(f'  {nid(link.a.node)} ---|"{label}"| {nid(link.b.node)}')
    return "\n".join(out) + "\n"
