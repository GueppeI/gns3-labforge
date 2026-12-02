"""Interface en ligne de commande : python -m labforge <commande> <lab.yml>."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import List, Optional

from . import __version__, builder
from .gns3 import GNS3, GNS3Error
from .model import Lab, LabError, load_lab
from .render import mermaid, render_cfg_file
from .report import ACTIONS, junit, markdown
from .runner import Result, Runner
from .validate import has_errors, validate

USE_COLOR = sys.stdout.isatty()


def c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


def title(text: str) -> None:
    print(c(f"\n▶ {text}", "1;36"))


def out_dir(args, lab: Lab) -> Path:
    return Path(args.out) if args.out else Path("out") / lab.name


def cmd_validate(args, lab: Lab) -> int:
    title(f"validation de {lab.path}")
    issues = validate(lab)
    routers = sum(n.kind == "router" for n in lab.nodes.values())
    print(f"  {len(lab.nodes)} nœuds ({routers} routeurs), {len(lab.links)} liens, {len(lab.tests)} tests")
    for i in issues:
        print("  " + c(str(i), "31" if i.level == "error" else "33"))
    errors = sum(i.level == "error" for i in issues)
    warnings = len(issues) - errors
    if errors:
        print(c(f"  ✗ {errors} erreur(s), {warnings} avertissement(s)", "1;31"))
        return 1
    print(c(f"  ✓ lab valide ({warnings} avertissement(s))", "1;32"))
    return 0


def cmd_render(args, lab: Lab) -> int:
    d = out_dir(args, lab) / "configs"
    d.mkdir(parents=True, exist_ok=True)
    title(f"génération des configurations dans {d}")
    for node in lab.nodes.values():
        if node.kind == "switch":
            continue
        text = render_cfg_file(node)
        (d / f"{node.name}.cfg").write_text(text)
        print(f"  {node.name:<8} {len(text.splitlines()):>3} lignes")
    return 0


def cmd_diagram(args, lab: Lab) -> int:
    print(mermaid(lab), end="")
    return 0


def _guard(lab: Lab) -> None:
    if has_errors(validate(lab)):
        raise LabError("le lab contient des erreurs : corrigez-les (labforge validate)")


def cmd_up(args, lab: Lab) -> int:
    _guard(lab)
    title(f"construction de {lab.name} dans GNS3")
    builder.up(lab, GNS3.from_env(), out_dir(args, lab), force=args.force, log=lambda m: print("  " + m))
    return 0


def cmd_configure(args, lab: Lab) -> int:
    _guard(lab)
    title("configuration des équipements par la console")
    od = out_dir(args, lab)
    res = builder.configure(lab, builder.State.load(od), od, settle=args.settle,
                            log=lambda m: print("  " + m))
    return 1 if any(res.values()) else 0


def _run_tests(args, lab: Lab) -> List[Result]:
    od = out_dir(args, lab)
    api = GNS3.from_env()
    tests = lab.tests
    if args.only:
        tests = [t for t in tests if any(o.lower() in t.name.lower() for o in args.only)]
    title(f"exécution de {len(tests)} test(s)")
    results = Runner(lab, builder.State.load(od), api, log=print).run(tests)
    (od / "results.json").write_text(json.dumps([r.to_dict() for r in results], indent=2, ensure_ascii=False))
    _write_reports(lab, results, od, api)
    return results


def _write_reports(lab: Lab, results: List[Result], od: Path, api: Optional[GNS3]) -> None:
    try:
        version = api.version() if api else None
    except GNS3Error:
        version = None
    (od / "report.md").write_text(markdown(lab, results, version))
    (od / "junit.xml").write_text(junit(lab, results))
    checks = [r for r in results if r.kind not in ACTIONS]
    ok = sum(r.passed for r in checks)
    color = "1;32" if ok == len(checks) else "1;31"
    print(c(f"\n  {ok}/{len(checks)} vérifications réussies", color) + f"  → {od / 'report.md'}")


def cmd_test(args, lab: Lab) -> int:
    _guard(lab)
    results = _run_tests(args, lab)
    return 0 if all(r.passed for r in results) else 1


def cmd_report(args, lab: Lab) -> int:
    od = out_dir(args, lab)
    raw = json.loads((od / "results.json").read_text())
    results = [Result(**r) for r in raw]
    _write_reports(lab, results, od, None)
    return 0


def cmd_layout(args, lab: Lab) -> int:
    title("réapplication des positions du YAML")
    builder.layout(lab, GNS3.from_env(), builder.State.load(out_dir(args, lab)))
    return 0


def cmd_down(args, lab: Lab) -> int:
    title("arrêt des nœuds")
    builder.down(GNS3.from_env(), builder.State.load(out_dir(args, lab)))
    print("  ✓ nœuds arrêtés")
    return 0


def cmd_destroy(args, lab: Lab) -> int:
    title("suppression du projet GNS3")
    builder.destroy(GNS3.from_env(), builder.State.load(out_dir(args, lab)))
    print("  ✓ projet supprimé")
    return 0


def cmd_export(args, lab: Lab) -> int:
    od = out_dir(args, lab)
    api = GNS3.from_env()
    state = builder.State.load(od)
    title("export du projet (.gns3project)")
    api.stop_all(state.project_id)
    dest = api.export(state.project_id, od / f"{lab.name}.gns3project")
    print(f"  ✓ {dest} ({dest.stat().st_size / 1e6:.1f} Mo)")
    return 0


def cmd_run(args, lab: Lab) -> int:
    t0 = time.monotonic()
    if cmd_validate(args, lab):
        return 1
    cmd_up(args, lab)
    cmd_configure(args, lab)
    results = _run_tests(args, lab)
    print(c(f"\n  terminé en {time.monotonic() - t0:.0f}s", "1"))
    return 0 if all(r.passed for r in results) else 1


COMMANDS = {
    "validate": (cmd_validate, "vérifie le fichier (câblage, adressage, routage, tests)"),
    "render": (cmd_render, "génère les configurations .cfg sans GNS3"),
    "diagram": (cmd_diagram, "affiche le schéma Mermaid de la topologie"),
    "up": (cmd_up, "crée le projet, les nœuds et les liens puis démarre tout"),
    "configure": (cmd_configure, "pousse les configurations par les consoles"),
    "test": (cmd_test, "exécute les tests et écrit report.md + junit.xml"),
    "report": (cmd_report, "régénère les rapports depuis results.json"),
    "layout": (cmd_layout, "réapplique les positions x/y du YAML au projet existant"),
    "down": (cmd_down, "arrête les nœuds"),
    "destroy": (cmd_destroy, "supprime le projet GNS3"),
    "export": (cmd_export, "exporte le projet en .gns3project"),
    "run": (cmd_run, "validate + up + configure + test en une commande"),
}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="labforge", description="Labs réseau GNS3 décrits en YAML : "
                                 "construction, configuration et tests automatiques.")
    ap.add_argument("--version", action="version", version=f"labforge {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in COMMANDS.items():
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("lab", help="fichier YAML du lab")
        sp.add_argument("-o", "--out", help="dossier de sortie (défaut : out/<nom du lab>)")
        if name in ("up", "run"):
            sp.add_argument("--force", action="store_true", help="recrée le projet s'il existe")
        if name in ("configure", "run"):
            sp.add_argument("--settle", type=int, help="attente (s) entre routeurs et PC")
        if name in ("test", "run"):
            sp.add_argument("--only", nargs="+", help="ne lancer que les tests dont le nom contient…")
    args = ap.parse_args(argv)
    for attr in ("force", "settle", "only"):
        if not hasattr(args, attr):
            setattr(args, attr, None)
    try:
        lab = load_lab(args.lab)
        return COMMANDS[args.command][0](args, lab)
    except (LabError, GNS3Error) as e:
        print(c(f"erreur : {e}", "1;31"), file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        print(c(f"erreur : {e}", "1;31"), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
