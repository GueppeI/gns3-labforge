# gns3-labforge

[![CI](https://github.com/GueppeI/gns3-labforge/actions/workflows/ci.yml/badge.svg)](https://github.com/GueppeI/gns3-labforge/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.9%20%E2%86%92%203.14-blue)
![License](https://img.shields.io/badge/license-MIT-green)

**Lab as code pour GNS3** : on décrit un réseau dans un fichier YAML (équipements, adresses, OSPF,
DHCP, NAT, ACL, câbles **et tests**), et `labforge` :

1. **valide** le fichier hors-ligne : câblage, adressage, routage, services ;
2. **construit** le projet dans GNS3 par son API REST (nœuds, ports, câbles, démarrage) ;
3. **configure** chaque routeur et PC par sa console Telnet, en parallèle ;
4. **teste** le réseau : ping, `show`, traceroute, pannes de câble et mesure de la reconvergence ;
5. **produit** un rapport Markdown (avec schéma Mermaid) et un JUnit XML.

Le projet est né des TP réseau GNS3 (configuration de base, STP, routage statique, DHCP, NAT, ACL).
On y refaisait sans cesse les mêmes gestes à la main : placer les routeurs, tirer les câbles,
taper les configurations, pinguer, copier les sorties. Ici, tout est dans un seul fichier versionné
et rejouable.

```text
$ labforge run labs/entreprise-ospf.yml --force
▶ validation        9 nœuds (4 routeurs), 9 liens, 25 tests      ✓ lab valide
▶ construction      projet + 9 nœuds + 9 liens, démarrage
▶ configuration     4 routeurs en parallèle (~30 s), puis 3 PC (DHCP)
▶ tests             25 étapes : connectivité, NAT, ACL, 2 pannes avec mesures
  19/19 vérifications réussies  → out/LabForge_Entreprise/report.md
  terminé en 294s
```

## Lab de démonstration

`labs/entreprise-ospf.yml` décrit une PME sur deux sites reliés en triangle OSPF :

```mermaid
graph LR
  ISP["ISP<br/>c7200"]
  EDGE["EDGE<br/>c7200 · OSPF · NAT"]
  CORE1["CORE1<br/>c7200 · OSPF · DHCP"]
  CORE2["CORE2<br/>c7200 · OSPF · ACL"]
  SW_A{{"SW-A"}}
  SW_B{{"SW-B"}}
  PCA(["PCA<br/>DHCP"])
  PCB(["PCB<br/>DHCP"])
  SRV_B(["SRV-B<br/>192.168.20.50/24"])
  ISP ---|"Fa0/0 – Fa0/0<br/>203.0.113.0/30"| EDGE
  EDGE ---|"Fa1/0 – Fa1/0<br/>10.0.1.0/30"| CORE1
  EDGE ---|"Fa1/1 – Fa1/0<br/>10.0.2.0/30"| CORE2
  CORE1 ---|"Fa1/1 – Fa1/1<br/>10.0.12.0/30"| CORE2
  CORE1 ---|"Fa0/0 – e0"| SW_A
  PCA ---|"e0 – e1"| SW_A
  CORE2 ---|"Fa0/0 – e0"| SW_B
  PCB ---|"e0 – e1"| SW_B
  SRV_B ---|"e0 – e2"| SW_B
```

| Élément | Rôle |
|---|---|
| **EDGE** | bordure : PAT vers l'ISP, route par défaut redistribuée en OSPF (`default-information originate`) |
| **CORE1** | serveur DHCP **central** pour les deux LAN |
| **CORE2** | relais DHCP (`ip helper-address`) + ACL `PROTECT-SRV` (le LAN-A ne pingue pas SRV-B) |
| **ISP** | « Internet » (8.8.8.8 en loopback) ; il ne connaît aucune adresse privée |

Les tests enchaînent une **coupure de câble** (le routeur ne voit rien et attend le *dead timer* OSPF)
puis un **`shutdown`** (détection immédiate), et mesurent le temps de reconvergence dans les deux cas.

## Résultats réels (GNS3 2.2.61, Dynamips c7200, MacBook M5)

Exécution complète depuis zéro : **19/19 vérifications vertes en 294 s**, construction comprise.
Le rapport généré est dans [`docs/exemple-execution/rapport.md`](docs/exemple-execution/rapport.md),
avec les configurations envoyées et les `show running-config` relevés après coup.

| Mesure | Valeur | Explication |
|---|---:|---|
| Reconvergence après **coupure du câble** EDGE–CORE1 | **42,8 s** | l'interface reste « up » : il faut attendre le *dead interval* OSPF (4 × hello = 40 s) |
| Reconvergence après **`shutdown`** de la même interface | **8,9 s** | la perte est détectée tout de suite, il ne reste que le calcul SPF et la mise à jour des LSA |
| Chemin PCA → Internet nominal | `192.168.10.1 → 10.0.1.1 → 8.8.8.8` | lien direct CORE1–EDGE |
| Chemin pendant la panne | `192.168.10.1 → 10.0.12.2 → 10.0.2.1 → 8.8.8.8` | détour par CORE2, puis retour au chemin nominal après réparation |

On voit ainsi concrètement pourquoi on règle les timers OSPF (ou qu'on utilise BFD) sur les
liens où une panne n'éteint pas l'interface (média partagé, convertisseur de média, lien opérateur).

| | |
|---|---|
| ![run](docs/captures/06-run-build.png) | ![tests](docs/captures/07-run-tests.png) |
| ![nat](docs/captures/10-nat-pat.png) | ![dhcp](docs/captures/11-dhcp-acl.png) |


## Installation

```bash
git clone https://github.com/GueppeI/gns3-labforge.git
cd gns3-labforge
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

Prérequis pour `up` / `configure` / `test` : un serveur GNS3 2.2 avec les templates du lab
(`c7200`, `VPCS`, `Ethernet switch`). Les commandes `validate`, `render` et `diagram` fonctionnent
sans GNS3.

Les identifiants de l'API sont lus automatiquement dans `~/.config/GNS3/<version>/gns3_server.conf`.
On peut aussi les fournir par l'environnement :

```bash
export LABFORGE_GNS3_URL=http://127.0.0.1:3080
export LABFORGE_GNS3_USER=admin
export LABFORGE_GNS3_PASSWORD=...
```

## Commandes

| Commande | Effet | GNS3 requis |
|---|---|:---:|
| `labforge validate lab.yml` | contrôle le fichier (code retour 1 en cas d'erreur) | – |
| `labforge render lab.yml` | écrit les `.cfg` IOS/VPCS générés dans `out/<lab>/configs` | – |
| `labforge diagram lab.yml` | affiche le schéma Mermaid | – |
| `labforge up lab.yml [--force]` | crée le projet, les nœuds et les câbles, puis démarre tout | ✓ |
| `labforge configure lab.yml` | pousse les configurations par les consoles (routeurs en parallèle) | ✓ |
| `labforge test lab.yml [--only mot]` | exécute les tests et écrit `report.md`, `junit.xml`, `results.json` | ✓ |
| `labforge run lab.yml --force` | `validate` + `up` + `configure` + `test` | ✓ |
| `labforge layout lab.yml` | réapplique les positions x/y du YAML au projet existant | ✓ |
| `labforge down` / `destroy` / `export` | arrête les nœuds, supprime le projet, exporte en `.gns3project` | ✓ |

## Format du fichier

```yaml
lab:
  name: Mon_Lab            # nom du projet GNS3
  settle: 40               # attente (s) entre routeurs et PC (convergence avant DHCP)
defaults:
  template: c7200

nodes:
  R1:
    interfaces:
      lo0: 1.1.1.1/32
      f0/0: {ip: 10.0.0.1/30, nat: outside, description: WAN}
      f1/0: {ip: 192.168.1.1/24, nat: inside, helper: 10.0.0.2, acl_in: FILTRE}
    static_routes: ["0.0.0.0/0 10.0.0.2"]
    ospf: {router_id: 1.1.1.1, area: 0, interfaces: [f1/0], passive: [f1/0], default_originate: true}
    dhcp:
      - {pool: LAN, network: 192.168.1.0/24, gateway: 192.168.1.1, dns: 8.8.8.8,
         exclude: [192.168.1.1-192.168.1.20]}
    nat: {overload: f0/0, inside: [192.168.0.0/16], static: ["192.168.1.10 203.0.113.10"]}
    acls:
      FILTRE: ["deny tcp any host 192.168.1.10 eq 23", "permit ip any any"]
    extra: ["service timestamps log datetime msec"]   # lignes IOS libres
  SW1: {template: Ethernet switch}
  PC1: {template: VPCS, ip: dhcp}
  PC2: {template: VPCS, ip: 192.168.1.50/24, gateway: 192.168.1.1}

links:
  - [R1:f1/0, SW1:e0]
  - [PC1:e0, SW1:e1]

tests:
  - ping: {from: PC1, to: PC2}                     # nom de nœud : IP résolue (même DHCP)
  - ping: {from: PC1, to: 8.8.8.8, expect: failure}
  - show: {node: R1, command: show ip ospf neighbor, match: FULL, count: 2}
  - trace: {from: PC1, to: 8.8.8.8, via: 10.0.0.2, not_via: 10.9.9.9}
  - cut_link: [R1:f0/0, R2:f0/0]                   # suspend le câble dans GNS3
  - converge: {from: PC1, to: 8.8.8.8, timeout: 120}   # mesure le temps de retour
  - restore_link: [R1:f0/0, R2:f0/0]
  - shutdown: R1:f0/0
  - no_shutdown: R1:f0/0
  - wait: 30
```

Les noms d'interface acceptent les abréviations Cisco (`f0/0`, `Fa1/1`, `gi0/1`, `lo0`, `e0`).

## Ce que la validation détecte

`labs/exemple-casse.yml` contient volontairement 14 erreurs ; `labforge validate` les trouve toutes
avant de toucher à GNS3 :

```text
✗ [lien 5] R1:FastEthernet1/0 est déjà câblé (lien 2)
✗ [lien 6] R2:FastEthernet3/0 n'existe pas sur un c7200 (ports : FastEthernet0/0, …)
✗ [R1 FastEthernet1/1] adresse 10.0.0.1 déjà utilisée par R1 FastEthernet0/0
✗ [segment] sous-réseaux différents sur le même segment : R1:Fa0/0=10.0.0.1/30, R2:Fa0/0=10.0.0.6/30
✗ [PC1] passerelle 192.168.10.1 hors du réseau 192.168.1.0/24
✗ [PC2] client DHCP mais aucun pool (local ou via ip helper) ne dessert ce segment
✗ [R1] route 0.0.0.0/0 : next-hop 172.16.0.1 n'est sur aucun réseau connecté
✗ [R2] FastEthernet1/0 : ACL 'FILTRE' non définie
✗ [lien 1] aires OSPF différentes (0 / 1)
✗ [R2] router-id 1.1.1.1 déjà utilisé par R1
✗ [ping #1] nœud inconnu 'PC9'
```

Les domaines de diffusion sont calculés **à travers les switches** (union-find) : deux interfaces
reliées au même switch doivent être dans le même sous-réseau, et la passerelle d'un PC doit
appartenir à un routeur de son segment.

## Architecture

```mermaid
graph TD
  YAML[lab.yml] --> M[model.py<br/>parsing + normalisation]
  M --> V[validate.py<br/>câblage · IP · OSPF · DHCP · NAT · ACL]
  M --> R[render.py<br/>configs IOS / VPCS · Mermaid]
  V --> B[builder.py<br/>up · configure · down]
  R --> B
  B --> G[gns3.py<br/>API REST v2]
  B --> C[console.py<br/>Telnet + sessions IOS / VPCS]
  B --> T[runner.py<br/>ping · show · trace · pannes · mesures]
  T --> P[report.py<br/>Markdown + JUnit]
```

| Module | Points notables |
|---|---|
| `console.py` | client Telnet écrit à la main (`telnetlib` a disparu en Python 3.13) : négociation IAC, motifs découpés entre deux paquets, questions IOS (`[confirm]`, `[yes/no]`), erreurs `% Invalid input` remontées |
| `gns3.py` | API REST sans dépendance (urllib), identifiants lus dans la config locale, ports réels des nœuds résolus par nom (`FastEthernet1/0` → adapter 1, port 0) |
| `builder.py` | routeurs configurés en parallèle (`ThreadPoolExecutor`), attente de convergence avant les clients DHCP, état du projet dans `out/<lab>/state.json` |
| `runner.py` | adresse DHCP d'un PC résolue à la volée, coupure de câble par l'API (`suspend`), mesure de reconvergence par ping en boucle |

## Tests et CI

```bash
python -m unittest discover -s tests -t . -v
ruff check .
```

56 tests unitaires, sans GNS3 : un **faux routeur IOS** Telnet (avec négociation d'options) et un
**faux serveur GNS3** HTTP tournent dans des threads. La CI GitHub Actions lance le lint, les tests
sur Python 3.10, 3.12, 3.13 et 3.14 (3.9 testé en local sur macOS), valide le lab de démo et vérifie que le lab cassé est bien refusé.

## Licence

MIT
