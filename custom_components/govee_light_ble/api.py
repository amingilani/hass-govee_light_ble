import asyncio
import re
import bleak_retry_connector
from bleak_retry_connector import BleakOutOfConnectionSlotsError
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak import (
    BleakClient,
    BLEDevice
)
from datetime import datetime, timedelta
from homeassistant.core import HomeAssistant
from homeassistant.components import bluetooth
from .const import WRITE_CHARACTERISTIC_UUID, READ_CHARACTERISTIC_UUID
from . import crypto
from .api_utils import (
    LedPacketHead,
    LedPacketCmd,
    LedColorType,
    LedPacket,
    GoveeUtils
)

import logging
_LOGGER = logging.getLogger(__name__)

_SLOT_ERROR_THRESHOLD = 2
_SLOT_BACKOFF_DURATION = timedelta(minutes=5)
_MAX_CONNECTION_AGE = timedelta(hours=1)
_HANDSHAKE_TIMEOUT = 5
# What follows R, G, B in a segmented colour command. The H3001 takes one 0xff
# (homebridge-govee's capture: 33 05 15 01 RR GG BB 00 00 00 00 00 FF).
_SEGMENT_COLOR_SUFFIX = {"H3001": [0, 0, 0, 0, 0, 0xff]}
_DEFAULT_SEGMENT_COLOR_SUFFIX = [0, 0, 0, 0, 0, 0xff, 0xff]
# How many individually colourable sections a model has (bits in the colour
# command's segment mask)
SEGMENT_COUNTS = {"H3001": 8}


def model_from_name(name: str | None) -> str | None:
    """ Govee model (e.g. H3001) from a BLE name such as Govee_H3001_12D1 """
    match = re.search(r"(?<![0-9A-Z])(H[0-9]{3}[0-9A-Z])(?![0-9A-Z])", (name or "").upper())
    return match.group(1) if match else None

class GoveeAPI:
    state: bool | None = None
    brightness: int | None = None
    color: tuple[int, ...] | None = None

    def __init__(self, hass: HomeAssistant, ble_device: BLEDevice, update_callback, segmented: bool = False, model: str | None = None):
        self._conn = None
        self._hass = hass
        self._ble_device = ble_device
        self._segmented = segmented
        self._packet_buffer = []
        self._client = None
        self._connected_at: datetime | None = None
        self._update_callback = update_callback
        self._slot_error_count = 0
        self._slot_backoff_until: datetime | None = None
        self._lock = asyncio.Lock()
        #models that ignore anything not wrapped in crypto.Session (see crypto.py)
        self._encrypted = model in crypto.ENCRYPTED_MODELS
        self._session: crypto.Session | None = None
        self._handshake_reply: asyncio.Future | None = None
        self._segment_color_suffix = _SEGMENT_COLOR_SUFFIX.get(model, _DEFAULT_SEGMENT_COLOR_SUFFIX)
        self.segment_count = SEGMENT_COUNTS.get(model)
        #true while sections have different colours, so a single colour is always sent
        self._mixed = False

    @property
    def address(self):
        return self._ble_device.address

    def update_ble_device(self, ble_device: BLEDevice) -> None:
        self._ble_device = ble_device

    async def _ensureConnected(self):
        """ connects to a bluetooth device """
        if self._client is not None and self._client.is_connected:
            age = datetime.now() - self._connected_at if self._connected_at else None
            if age is None or age > _MAX_CONNECTION_AGE:
                _LOGGER.debug("Forcing reconnect to %s — connection age %s", self.address, age)
                try:
                    await self._client.disconnect()
                except Exception:
                    pass
                self._client = None
                self._connected_at = None
            else:
                return None
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:
                pass
            self._client = None
        await self._connect()

    async def _connect(self):
        def _disconnected(client: BleakClient) -> None:
            if self._client is client:
                self._client = None
                self._connected_at = None

        connectable_device = bluetooth.async_ble_device_from_address(
            self._hass, self.address, connectable=True
        ) or self._ble_device

        #the session (and its counters) belongs to one connection
        self._session = None
        self._client = await bleak_retry_connector.establish_connection(
            BleakClient,
            connectable_device,
            self.address,
            disconnected_callback=_disconnected
        )
        try:
            await self._client.start_notify(READ_CHARACTERISTIC_UUID, self._handleReceive)
            if self._encrypted:
                await self._negotiateSession()
        except Exception:
            client = self._client
            self._client = None
            try:
                await client.disconnect()
            except Exception:
                pass
            raise
        self._connected_at = datetime.now()

    async def _negotiateSession(self):
        """ the encrypted transport's handshake, once per connection """
        self._handshake_reply = asyncio.get_running_loop().create_future()
        try:
            frame, tx_iv_key = crypto.build_handshake()
            _LOGGER.debug("Sending handshake to %s: %s", self.address, frame.hex(" "))
            await self._client.write_gatt_char(WRITE_CHARACTERISTIC_UUID, frame, False)
            reply = await asyncio.wait_for(self._handshake_reply, _HANDSHAKE_TIMEOUT)
        finally:
            self._handshake_reply = None
        rx_iv_key, dev_info = crypto.parse_handshake_response(reply)
        _LOGGER.debug("Handshake with %s verified, it is a %s", self.address, dev_info[:5].decode(errors="replace"))
        self._session = crypto.Session(tx_iv_key, rx_iv_key, dev_info)

    async def _transmitPacket(self, packet: LedPacket):
        """ transmit the actiual packet """
        #convert to bytes
        frame = await GoveeUtils.generateFrame(packet)
        if self._encrypted:
            frame = self._session.seal(frame)
        #transmit to UUID
        await self._client.write_gatt_char(WRITE_CHARACTERISTIC_UUID, frame, False)

    async def _handleRequest(self, packet: LedPacket):
        """ process received responses """
        match packet.cmd:
            case LedPacketCmd.POWER:
                self.state = packet.payload[0] == 0x01
            case LedPacketCmd.BRIGHTNESS:
                #segmented devices 0-100
                self.brightness = packet.payload[0] / 100 * 255 if self._segmented else packet.payload[0]
            case LedPacketCmd.COLOR:
                red = packet.payload[1]
                green = packet.payload[2]
                blue = packet.payload[3]
                self.color = (red, green, blue)
            case LedPacketCmd.SEGMENT:
                red = packet.payload[2]
                green = packet.payload[3]
                blue = packet.payload[4]
                self.color = (red, green, blue)

    async def _handleReceive(self, characteristic: BleakGATTCharacteristic, frame: bytearray):
        """ receives packets async """
        if self._encrypted:
            if crypto.is_handshake_frame(frame):
                if self._handshake_reply is not None and not self._handshake_reply.done():
                    self._handshake_reply.set_result(bytes(frame))
                return
            if self._session is None:
                return
            try:
                frame = bytearray(self._session.open(bytes(frame)))
            except Exception:
                _LOGGER.debug("Could not decrypt from %s: %s", self.address, bytes(frame).hex(" "))
                return
        if not await GoveeUtils.verifyChecksum(frame):
            _LOGGER.warning("Received packet with bad checksum, ignoring")
            return
        
        packet = LedPacket(
            head=frame[0],
            cmd=frame[1],
            payload=frame[2:-1]
        )
        #only requests are expected to send a response
        if packet.head == LedPacketHead.REQUEST:
            await self._handleRequest(packet)
            await self._update_callback()

    async def _preparePacket(self, cmd: LedPacketCmd, payload: bytes | list = b'', request: bool = False, repeat: int = 3):
        """ add data to transmission buffer """
        #request data or perform a change
        head = LedPacketHead.REQUEST if request else LedPacketHead.COMMAND
        packet = LedPacket(head, cmd, payload)
        for _ in range(repeat):
            self._packet_buffer.append(packet)

    async def sendPacketBuffer(self):
        """ transmits all buffered data """
        async with self._lock:
            _LOGGER.debug("sendPacketBuffer called for %s with %d packets", self.address, len(self._packet_buffer))
            if not self._packet_buffer:
                return None
            if self._slot_backoff_until is not None:
                now = datetime.now()
                if now < self._slot_backoff_until:
                    remaining = int((self._slot_backoff_until - now).total_seconds())
                    _LOGGER.debug("Proxy slot backoff active, skipping for %ds more", remaining)
                    self._packet_buffer = []
                    return None
                self._slot_backoff_until = None
            packets, self._packet_buffer = self._packet_buffer, []
            try:
                await self._ensureConnected()
                for packet in packets:
                    await self._transmitPacket(packet)
                self._slot_error_count = 0
            except BleakOutOfConnectionSlotsError:
                self._slot_error_count += 1
                _LOGGER.warning("No proxy connection slots available (consecutive errors: %d)", self._slot_error_count)
                if self._slot_error_count >= _SLOT_ERROR_THRESHOLD:
                    self._slot_backoff_until = datetime.now() + _SLOT_BACKOFF_DURATION
                    _LOGGER.warning(
                        "Backing off for %d minutes after repeated slot exhaustion",
                        int(_SLOT_BACKOFF_DURATION.total_seconds() // 60)
                    )
                raise
            except Exception as err:
                _LOGGER.error("Error communicating with %s: %s", self.address, err, exc_info=True)
                client = self._client
                self._client = None
                if client is not None:
                    try:
                        await client.disconnect()
                    except Exception:
                        pass
                raise

    async def disconnect(self):
        """ disconnects the BLE client, guarded by the same lock as sendPacketBuffer """
        async with self._lock:
            if self._client is not None:
                client = self._client
                self._client = None
                self._connected_at = None
                try:
                    await client.disconnect()
                except Exception:
                    pass

    async def requestStateBuffered(self):
        """ adds a request for the current power state to the transmit buffer """
        await self._preparePacket(LedPacketCmd.POWER, request=True)

    async def requestBrightnessBuffered(self):
        """ adds a request for the current brightness state to the transmit buffer """
        await self._preparePacket(LedPacketCmd.BRIGHTNESS, request=True)

    async def requestColorBuffered(self):
        """ adds a request for the current color state to the transmit buffer """
        if self._segmented:
            #0x01 means first segment
            await self._preparePacket(LedPacketCmd.SEGMENT, b'\x01', request=True)
        else:
            #legacy devices
            await self._preparePacket(LedPacketCmd.COLOR, request=True)
    
    async def setStateBuffered(self, state: bool):
        """ adds the state to the transmit buffer """
        if self.state == state:
            return None #nothing to do
        #0x1 = ON, Ox0 = OFF
        await self._preparePacket(LedPacketCmd.POWER, [0x1 if state else 0x0])
        await self.requestStateBuffered()
    
    async def setBrightnessBuffered(self, brightness: int):
        """ adds the brightness to the transmit buffer """
        if self.brightness == brightness:
            return None #nothing to do
        #legacy devices 0-255
        payload = round(brightness)
        if self._segmented:
            #segmented devices 0-100
            payload = round(brightness / 255 * 100)
        await self._preparePacket(LedPacketCmd.BRIGHTNESS, [payload])
        await self.requestBrightnessBuffered()
        
    async def setColorBuffered(self, red: int, green: int, blue: int):
        """ adds the color to the transmit buffer """
        if self.color == (red, green, blue) and not self._mixed:
            return None #nothing to do
        self._mixed = False
        if self._segmented:
            await self._preparePacket(LedPacketCmd.COLOR, [LedColorType.SEGMENTS, 0x01, red, green, blue, *self._segment_color_suffix])
        else:
            #legacy devices
            await self._preparePacket(LedPacketCmd.COLOR, [LedColorType.SINGLE, red, green, blue])
            await self._preparePacket(LedPacketCmd.COLOR, [LedColorType.LEGACY, red, green, blue])
        await self.requestColorBuffered()

    async def setSegmentColorsBuffered(self, colors: list[tuple[int, int, int]], segments: int):
        """ adds colours for each section to the transmit buffer, repeating the list along the light """
        masks: dict[tuple[int, int, int], int] = {}
        for i in range(segments):
            color = tuple(colors[i % len(colors)])
            masks[color] = masks.get(color, 0) | (1 << i)
        for (red, green, blue), mask in masks.items():
            #the last two bytes are the segment mask, lowest section first
            await self._preparePacket(LedPacketCmd.COLOR, [LedColorType.SEGMENTS, 0x01, red, green, blue, 0, 0, 0, 0, 0, mask & 0xff, (mask >> 8) & 0xff])
        self._mixed = len(masks) > 1
        self.color = tuple(colors[0])
