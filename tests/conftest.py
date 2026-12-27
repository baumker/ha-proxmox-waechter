"""Gemeinsame Vorbereitung."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.proxmox_waechter.const import DOMAIN

from .fake_pve import FakePve

DATA = {
    "source": "token",
    "host": "pve.test",
    "port": 8006,
    "token_id": "ha@pve!karte",
    "token_secret": "12345678-aaaa",
}


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations: None) -> None:
    """Eigene Integrationen erlauben."""


@pytest.fixture
def pve() -> FakePve:
    """Der nachgestellte Server."""
    return FakePve()


@pytest.fixture
def web() -> dict[str, bool]:
    """Welche Webseiten antworten; alle anderen antworten."""
    return {}


@pytest.fixture
async def entry(hass: HomeAssistant, pve: FakePve, web: dict[str, bool]):
    """Eine eingerichtete Integration."""

    async def answers(_self, url: str) -> bool:
        return web.get(url, True)

    config = MockConfigEntry(domain=DOMAIN, data=DATA, title="pve")
    config.add_to_hass(hass)
    base = "custom_components.proxmox_waechter"
    with (
        patch(f"{base}.config_flow.build_client", return_value=pve),
        patch(f"{base}.build_client", return_value=pve),
        patch(f"{base}.coordinator.WaechterCoordinator._answers", answers),
    ):
        assert await hass.config_entries.async_setup(config.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        yield config
