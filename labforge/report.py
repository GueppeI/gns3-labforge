"""Rapports : Markdown (lisible, compatible GitHub/HackMD) et JUnit XML (CI)."""
from __future__ import annotations

import datetime as dt
from typing import List, Optional
from xml.sax.saxutils import escape

from .model import Lab
from .render import mermaid
from .runner import Result

ACTIONS = ("wait", "cut_link", "restore_link", "shutdown", "no_shutdown")

KIND_LABEL = {
    "ping": "ping", "show": "vérif. show", "trace": "traceroute", "converge": "convergence",
    "wait": "pause", "cut_link": "panne", "restore_link": "réparation",
    "shutdown": "shutdown", "no_shutdown": "no shutdown",
}


def markdown(lab: Lab, results: List[Result], gns3_version: Optional[str] = None,
             with_outputs: bool = True) -> str:
    checks = [r for r in results if r.kind not in ACTIONS]
    passed = sum(r.passed for r in checks)
    total_time = sum(r.seconds for r in results)
    now = dt.datetime.now().strftime("%d.%m.%Y %H:%M")
    out = [f"# Rapport de tests — {lab.name}", ""]
    if lab.description:
        out += [f"> {lab.description}", ""]
    out += [
        f"- **Date** : {now}",
        f"- **Serveur GNS3** : {gns3_version or 'n/a'}",
        f"- **Équipements** : {len(lab.nodes)} · **liens** : {len(lab.links)}",
        f"- **Résultat** : **{passed}/{len(checks)} vérifications réussies** "
        f"({'✅ tout est vert' if passed == len(checks) else '❌ échecs présents'}) — durée {total_time:.0f}s",
        "",
        "## Topologie",
        "",
        "```mermaid",
        mermaid(lab).rstrip(),
        "```",
        "",
        "## Résultats",
        "",
        "| # | Étape | Type | Résultat | Durée | Détail |",
        "|---|---|---|:---:|---:|---|",
    ]
    for i, r in enumerate(results, 1):
        icon = "✅" if r.passed else "❌"
        if r.kind in ACTIONS:
            icon = "⚙️" if r.passed else "❌"
        detail = r.detail.replace("|", "\\|")
        out.append(f"| {i} | {r.name} | {KIND_LABEL.get(r.kind, r.kind)} | {icon} | {r.seconds:.1f}s | {detail} |")

    metrics = [r for r in results if r.metric is not None]
    if metrics:
        out += ["", "## Mesures", ""]
        for r in metrics:
            out.append(f"- **{r.name}** : {r.metric:.1f} s")

    if with_outputs:
        out += ["", "## Sorties des équipements", ""]
        for i, r in enumerate(results, 1):
            if not r.output.strip():
                continue
            out += [f"### {i}. {r.name}", "", "```", r.output.strip(), "```", ""]
    return "\n".join(out).rstrip() + "\n"


def junit(lab: Lab, results: List[Result]) -> str:
    cases = [r for r in results if r.kind not in ACTIONS]
    failures = sum(not r.passed for r in cases)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<testsuite name="{escape(lab.name)}" tests="{len(cases)}" failures="{failures}" '
             f'time="{sum(r.seconds for r in results):.1f}">']
    for r in cases:
        lines.append(f'  <testcase classname="{escape(lab.name)}.{r.kind}" name="{escape(r.name)}" '
                     f'time="{r.seconds:.1f}">')
        if not r.passed:
            lines.append(f'    <failure message="{escape(r.detail, {chr(34): "&quot;"})}"/>')
        if r.output:
            lines.append(f"    <system-out>{escape(r.output)}</system-out>")
        lines.append("  </testcase>")
    lines.append("</testsuite>")
    return "\n".join(lines) + "\n"
