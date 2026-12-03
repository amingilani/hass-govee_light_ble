from __future__ import annotations

from dataclasses import dataclass
from typing import Callable
import base64
import binascii
import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryNotReady, ServiceValidationError
from homeassistant.const import CONF_ADDRESS, CONF_NAME

from . import lan
from .coordinator import GoveeCoordinator
from .const import DOMAIN

import logging
_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.LIGHT]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_RGB = vol.All(vol.ExactSequence((cv.byte, cv.byte, cv.byte)), vol.Coerce(tuple))

#lights over Wi-Fi (Govee's LAN API, see lan.py), by address rather than
#entity: they aren't Bluetooth devices of this integration
LAN_SET_BULBS_SCHEMA = vol.Schema({
    vol.Required("host"): cv.string,
    vol.Required("colors"): vol.All(cv.ensure_list, vol.Length(min=1, max=2000), [vol.Any(None, _RGB)]),
    vol.Optional("background", default=(0, 0, 0)): _RGB,
    vol.Optional("brightness", default=100): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
})
LAN_SET_SEGMENTS_SCHEMA = vol.Schema({
    vol.Required("host"): cv.string,
    vol.Required("colors"): vol.All(cv.ensure_list, vol.Length(min=1), [_RGB]),
    vol.Optional("segments", default=10): vol.All(vol.Coerce(int), vol.Range(min=1, max=56)),
})
LAN_SET_SCENE_SCHEMA = vol.Schema({
    vol.Required("host"): cv.string,
    vol.Required("code"): vol.All(vol.Coerce(int), vol.Range(min=0, max=0xFFFF)),
    vol.Optional("param", default=""): cv.string,
})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the Wi-Fi actions, which need no config entry"""

    async def lan_set_bulbs(call: ServiceCall) -> None:
        background = call.data["background"]
        try:
            groups = lan.bulb_groups(call.data["colors"], background)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        await lan.send(call.data["host"], lan.picture_packets(groups, background, call.data["brightness"]))

    async def lan_set_segments(call: ServiceCall) -> None:
        await lan.send(call.data["host"], lan.segment_packets(call.data["colors"], call.data["segments"]))

    async def lan_set_scene(call: ServiceCall) -> None:
        try:
            param = base64.b64decode(call.data["param"], validate=True)
        except binascii.Error as err:
            raise ServiceValidationError("param must be base64, as in Govee's effect library") from err
        await lan.send(call.data["host"], lan.scene_packets(call.data["code"], param))

    hass.services.async_register(DOMAIN, "lan_set_bulbs", lan_set_bulbs, schema=LAN_SET_BULBS_SCHEMA)
    hass.services.async_register(DOMAIN, "lan_set_scene", lan_set_scene, schema=LAN_SET_SCENE_SCHEMA)
    hass.services.async_register(DOMAIN, "lan_set_segments", lan_set_segments, schema=LAN_SET_SEGMENTS_SCHEMA)
    return True

@dataclass
class RuntimeData:
    """Class to hold your data."""

    coordinator: DataUpdateCoordinator
    cancel_update_listener: Callable

async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Set up Integration from a config entry."""

    hass.data.setdefault(DOMAIN, {})

    #look for device
    device_address = config_entry.data[CONF_ADDRESS]
    if not bluetooth.async_ble_device_from_address(hass, device_address, False):
        raise ConfigEntryNotReady(
            f"Could not find LED BLE device with address {device_address}"
        )

    # Initialise the coordinator that manages data updates from your api.
    # This is defined in coordinator.py
    coordinator = GoveeCoordinator(hass, config_entry)

    # Perform an initial data load from api.
    # async_config_entry_first_refresh() is special in that it does not log errors if it fails
    await coordinator.async_refresh()

    # Initialise a listener for config flow options changes.
    # See config_flow for defining an options setting that shows up as configure on the integration.
    cancel_update_listener = config_entry.add_update_listener(_async_update_listener)

    # Add the coordinator and update listener to hass data to make
    hass.data[DOMAIN][config_entry.entry_id] = RuntimeData(
        coordinator, cancel_update_listener
    )

    # Setup platforms (based on the list of entity types in PLATFORMS defined above)
    # This calls the async_setup method in each of your entity type files.
    await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)

    # Return true to denote a successful setup.
    return True

async def _async_update_listener(hass: HomeAssistant, config_entry):
    """Handle config options update."""
    # Reload the integration when the options change.
    await hass.config_entries.async_reload(config_entry.entry_id)

async def async_unload_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    # This is called when you remove your integration or shutdown HA.
    # If you have created any custom services, they need to be removed here too.

    # Remove the config options update listener
    runtime_data = hass.data[DOMAIN][config_entry.entry_id]
    runtime_data.cancel_update_listener()

    # Disconnect the BLE client before tearing down platforms
    await runtime_data.coordinator.disconnect()

    # Unload platforms
    unload_ok = await hass.config_entries.async_unload_platforms(
        config_entry, PLATFORMS
    )

    # Remove the config entry from the hass data object.
    if unload_ok:
        hass.data[DOMAIN].pop(config_entry.entry_id)

    # Return that unloading was successful.
    return unload_ok

async def async_migrate_entry(hass: HomeAssistant, config_entry: ConfigEntry):
    """Migrate old entry."""
    _LOGGER.debug("Migrating configuration from version %s", config_entry.version)

    if config_entry.version == 1:
        hass.config_entries.async_update_entry(config_entry, data={
            CONF_ADDRESS: config_entry.unique_id.upper(),
            CONF_NAME: config_entry.title,
            "segmented": True
        }, version=2)

    _LOGGER.debug("Migration to configuration version %s successful", config_entry.version)

    return True
