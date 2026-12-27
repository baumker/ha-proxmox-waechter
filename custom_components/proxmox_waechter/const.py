"""Konstanten für Proxmox Waechter."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Final

DOMAIN: Final = "proxmox_waechter"
SHARED_DOMAIN: Final = "proxmoxve_custom"
LOGGER = logging.getLogger(__package__)

CONF_SOURCE: Final = "source"
CONF_SHARED_ENTRY: Final = "shared_entry_id"
CONF_TOKEN_ID: Final = "token_id"
CONF_TOKEN_SECRET: Final = "token_secret"
CONF_FINGERPRINT: Final = "fingerprint"
SOURCE_SHARED: Final = "shared"
SOURCE_TOKEN: Final = "token"

CONF_PVE_URL: Final = "pve_url"
CONF_BACKUP_HOURS: Final = "backup_hours"
CONF_READ_DISKS: Final = "read_disks"
CONF_POWER: Final = "power_entity"
CONF_ENERGY: Final = "energy_entity"
CONF_GPU_POWER: Final = "gpu_power_entity"
CONF_APP_UPDATES: Final = "app_updates"
CONF_APP_SECURITY: Final = "app_security"
CONF_NOTIFY_DEVICES: Final = "notify_devices"
CONF_NOTIFY_WARNINGS: Final = "notify_warnings"
CONF_NOTIFY_PATH: Final = "notify_path"

DEFAULT_PORT: Final = 8006
DEFAULT_BACKUP_HOURS: Final = 36

WARN_PERCENT: Final = 85
FAIL_PERCENT: Final = 95
WARN_DAYS_LEFT: Final = 30

UPDATE_INTERVAL: Final = timedelta(seconds=30)

# So viele Runden in Folge muss eine Störung bestehen oder behoben sein, bis
# das Handy davon erfährt. Ein Neustart von Proxmox bleibt so meist still.
NOTIFY_INTERVAL: Final = timedelta(minutes=1)
NOTIFY_TICKS: Final = 5
NOTIFY_LINES: Final = 8

# Wie oft die langsameren Abfragen laufen, in Sekunden.
EVERY_WEB: Final = 60
EVERY_ADDRESS: Final = 300
EVERY_HISTORY: Final = 300
EVERY_BACKUP: Final = 600
EVERY_DISKS: Final = 1800
EVERY_UPDATES: Final = 3600
# Nur mit eingeschalteten App-Prüfungen. Ins Internet geht es einmal am Tag.
EVERY_APPS: Final = 900

# So viele Abfragen in Folge muss ein Gast fehlen, bis er als gelöscht gilt.
GONE_AFTER: Final = 3
# So lange werden Änderungen der Stromsensoren gesammelt, in Sekunden.
POWER_DELAY: Final = 5
# So oft in Folge muss eine Webseite schweigen, bis sie als gestört gilt.
WEB_FAILS: Final = 2

MAX_NAME: Final = 64
MAX_URL: Final = 2048
MAX_IMAGE_BYTES: Final = 40 * 1024
MAX_IMAGE_SIDE: Final = 256

FALLBACK_ICON: Final = "kiste"
CARD_FILE: Final = "proxmox-waechter-card.js"
