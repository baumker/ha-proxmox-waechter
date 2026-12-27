"""Ein nachgestellter Proxmox-Server mit erfundenen Werten."""

from __future__ import annotations

import time
from typing import Any

from custom_components.proxmox_waechter.client import PveClient, PveForbidden

GB = 1024**3
START = "INFO: Starting Backup of VM {} (lxc)"
DONE = "INFO: Finished Backup of VM {} (00:01:02)"


def guest(vmid: int, name: str, **extra: Any) -> dict[str, Any]:
    """Ein laufender Container in der Form von cluster/resources."""
    return {
        "type": "lxc",
        "vmid": vmid,
        "id": f"lxc/{vmid}",
        "name": name,
        "node": "pve",
        "status": "running",
        "cpu": 0.05,
        "mem": 1 * GB,
        "maxmem": 4 * GB,
        "disk": 5 * GB,
        "maxdisk": 10 * GB,
        "uptime": 5000,
        "netin": 1000,
        "netout": 500,
        "template": 0,
    } | extra


class FakePve(PveClient):
    """Antwortet aus einem Wörterbuch und merkt sich die Aufrufe."""

    web_url = "https://pve.test:8006"

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.error: Exception | None = None
        self.forbidden: set[str] = set()
        now = int(time.time())
        self.ended = now - 3600
        self.resources: list[dict[str, Any]] = [
            {
                "type": "node",
                "node": "pve",
                "status": "online",
                "cpu": 0.142,
                "mem": 20 * GB,
                "maxmem": 32 * GB,
                "disk": 48 * GB,
                "maxdisk": 100 * GB,
                "uptime": 1555200,
            },
            guest(103, "nextcloud"),
            guest(104, "paperless-ngx"),
            guest(106, "immich", disk=9 * GB),
            guest(101, "haos", type="qemu", id="qemu/101", disk=0),
            guest(900, "vorlage", template=1),
            {
                "type": "storage",
                "storage": "local-lvm",
                "node": "pve",
                "status": "available",
                "disk": 78 * GB,
                "maxdisk": 100 * GB,
                "shared": 0,
            },
        ]
        upid = "UPID:pve:0001:0002:0003:vzdump::root@pam:"
        self.paths: dict[str, Any] = {
            "nodes/pve/tasks": [
                {
                    "upid": upid,
                    "endtime": self.ended,
                    "status": "job errors",
                    "id": "",
                }
            ],
            "nodes/pve/disks/list": [
                {
                    "devpath": "/dev/nvme0n1",
                    "model": "Samsung SSD 980",
                    "serial": "S4EWNX0",
                    "size": 1000204886016,
                    "type": "nvme",
                    "health": "PASSED",
                    "wearout": 96,
                }
            ],
            "nodes/pve/disks/smart": {
                "type": "text",
                "text": "Temperature:   41 Celsius\nPower On Hours:   10,500\n",
            },
            "nodes/pve/rrddata": [{"cpu": 0.1}] * 96,
            "nodes/pve/apt/update": [
                {
                    "Package": "pve-manager",
                    "OldVersion": "9.2.30",
                    "Version": "9.2.31",
                    "Title": "Proxmox Virtual Environment Management Tools",
                },
                {"Package": "curl", "Version": "8.14.1-2"},
            ],
        }
        self.log = [
            {"n": i, "t": text}
            for i, text in enumerate(
                [
                    START.format(103),
                    DONE.format(103),
                    START.format(104),
                    "ERROR: Backup of VM 104 failed - no space left",
                    START.format(106),
                    DONE.format(106),
                    START.format(101),
                    DONE.format(101),
                ]
            )
        ]

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        self.calls.append(path)
        if self.error:
            raise self.error
        if path in self.forbidden:
            raise PveForbidden("Recht fehlt")
        if path == "cluster/resources":
            return [dict(item) for item in self.resources]
        if path.endswith("/interfaces"):
            last = path.split("/")[3]
            return [
                {"name": "lo", "inet": "127.0.0.1/8"},
                {"name": "docker0", "inet": "172.17.0.1/16"},
                {"name": "eth0", "inet": f"192.168.1.{last}/24"},
            ]
        if path.endswith("/log"):
            return self.log
        return self.paths.get(path)
