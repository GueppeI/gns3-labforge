"""Client de l'API REST du serveur GNS3 (v2), sans dépendance externe."""
from __future__ import annotations

import base64
import configparser
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional


class GNS3Error(Exception):
    pass


def _local_server_conf() -> Optional[Path]:
    """Cherche gns3_server.conf (macOS / Linux) de la version la plus récente."""
    base = Path.home() / ".config" / "GNS3"
    if not base.is_dir():
        return None
    candidates = sorted(base.glob("*/gns3_server.conf"), reverse=True)
    return candidates[0] if candidates else None


class GNS3:
    def __init__(self, url: str = "http://127.0.0.1:3080", user: Optional[str] = None,
                 password: Optional[str] = None, timeout: float = 60):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self._auth = None
        if user and password:
            token = base64.b64encode(f"{user}:{password}".encode()).decode()
            self._auth = f"Basic {token}"

    @classmethod
    def from_env(cls) -> "GNS3":
        """URL et identifiants : variables LABFORGE_GNS3_* sinon config locale de GNS3."""
        url = os.environ.get("LABFORGE_GNS3_URL")
        user = os.environ.get("LABFORGE_GNS3_USER")
        password = os.environ.get("LABFORGE_GNS3_PASSWORD")
        conf = _local_server_conf()
        if conf and not (url and user):
            cp = configparser.ConfigParser(interpolation=None)
            cp.read(conf)
            s = cp["Server"] if cp.has_section("Server") else {}
            host = s.get("host", "localhost")
            port = s.get("port", "3080")
            url = url or f"{s.get('protocol', 'http')}://{'127.0.0.1' if host == 'localhost' else host}:{port}"
            if s.get("auth", "False").lower() == "true":
                user = user or s.get("user")
                password = password or s.get("password")
        return cls(url or "http://127.0.0.1:3080", user, password)

    # ------------------------------------------------------------------ HTTP
    def request(self, method: str, path: str, body: Any = None, raw: bool = False,
                timeout: Optional[float] = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.url}/v2{path}", data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self._auth:
            req.add_header("Authorization", self._auth)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                payload = resp.read()
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")
            try:
                detail = json.loads(detail).get("message", detail)
            except ValueError:
                pass
            raise GNS3Error(f"{method} {path} -> HTTP {e.code} : {detail}") from None
        except urllib.error.URLError as e:
            raise GNS3Error(f"serveur GNS3 injoignable ({self.url}) : {e.reason}") from None
        if raw:
            return payload
        return json.loads(payload) if payload else None

    # ------------------------------------------------------------------ API
    def version(self) -> str:
        return self.request("GET", "/version")["version"]

    def templates(self) -> Dict[str, Dict[str, Any]]:
        return {t["name"]: t for t in self.request("GET", "/templates")}

    def template_id(self, name: str) -> str:
        tpls = self.templates()
        for tname, t in tpls.items():
            if tname.lower() == name.lower():
                return t["template_id"]
        raise GNS3Error(f"template '{name}' introuvable (disponibles : {', '.join(sorted(tpls))})")

    def projects(self) -> List[Dict[str, Any]]:
        return self.request("GET", "/projects")

    def project_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        return next((p for p in self.projects() if p["name"] == name), None)

    def create_project(self, name: str) -> Dict[str, Any]:
        return self.request("POST", "/projects", {"name": name, "auto_close": False})

    def open_project(self, pid: str) -> None:
        self.request("POST", f"/projects/{pid}/open")

    def close_project(self, pid: str) -> None:
        self.request("POST", f"/projects/{pid}/close")

    def delete_project(self, pid: str) -> None:
        self.request("DELETE", f"/projects/{pid}")

    def add_node(self, pid: str, template_id: str, name: str, x: int, y: int) -> Dict[str, Any]:
        node = self.request("POST", f"/projects/{pid}/templates/{template_id}",
                            {"x": x, "y": y, "compute_id": "local"})
        if node["name"] != name:
            node = self.request("PUT", f"/projects/{pid}/nodes/{node['node_id']}", {"name": name})
        return node

    def nodes(self, pid: str) -> List[Dict[str, Any]]:
        return self.request("GET", f"/projects/{pid}/nodes")

    def links(self, pid: str) -> List[Dict[str, Any]]:
        return self.request("GET", f"/projects/{pid}/links")

    def add_link(self, pid: str, a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
        return self.request("POST", f"/projects/{pid}/links", {"nodes": [a, b]})

    def suspend_link(self, pid: str, link_id: str, suspend: bool = True) -> None:
        self.request("PUT", f"/projects/{pid}/links/{link_id}", {"suspend": suspend})

    def start_all(self, pid: str) -> None:
        self.request("POST", f"/projects/{pid}/nodes/start", timeout=300)

    def stop_all(self, pid: str) -> None:
        self.request("POST", f"/projects/{pid}/nodes/stop", timeout=300)

    def add_drawing(self, pid: str, svg: str, x: int, y: int, z: int = 0) -> None:
        self.request("POST", f"/projects/{pid}/drawings", {"svg": svg, "x": x, "y": y, "z": z})

    def export(self, pid: str, dest: Path) -> Path:
        payload = self.request(
            "GET", f"/projects/{pid}/export?include_snapshots=false&include_images=false"
                   "&reset_mac_addresses=false&compression=zip", raw=True, timeout=600)
        dest.write_bytes(payload)
        return dest

    def wait_status(self, pid: str, status: str = "started", timeout: float = 120) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if all(n["status"] == status for n in self.nodes(pid)):
                return
            time.sleep(2)
        raise GNS3Error(f"les nœuds ne sont pas tous '{status}' après {timeout:.0f}s")
