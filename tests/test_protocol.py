"""Protobuf encoding, button packets, and the DirCon conversation over a local socket.

Expected bytes are written out rather than built with the app's own helpers, so an accidental
change to what Zwift receives fails here."""
import asyncio
import struct
import unittest
from unittest import mock

from support import AppTestCase, AsyncAppTestCase, ar

SERVICE = bytes.fromhex("0000fc8200001000800000805f9b34fb")
ASYNC = bytes.fromhex("0000000219ca465186e5fa29dcdd09d1")
SYNC_RX = bytes.fromhex("0000000319ca465186e5fa29dcdd09d1")
SYNC_TX = bytes.fromhex("0000000419ca465186e5fa29dcdd09d1")
UNKNOWN = bytes(16)

HEARTBEAT = bytes.fromhex("03 08 00 10 00 18 00 20 00 28 00 30 00")
PADDLES = bytes.fromhex("1a 04 08 00 10 00 1a 04 08 01 10 00")
PRESSED = bytes.fromhex("23 08 ff fe ff ff 0f") + PADDLES
RELEASED = bytes.fromhex("23 08 ff ff ff ff 0f")


class VarintTest(unittest.TestCase):
    KNOWN = {0: "00", 1: "01", 127: "7f", 128: "80 01", 300: "ac 02", 16384: "80 80 01",
             0xFFFFFFFF: "ff ff ff ff 0f"}

    def test_encode(self):
        for value, encoded in self.KNOWN.items():
            with self.subTest(value=value):
                self.assertEqual(ar._varint(value), bytes.fromhex(encoded))

    def test_decode(self):
        for value, encoded in self.KNOWN.items():
            with self.subTest(value=value):
                data = bytes.fromhex(encoded)
                self.assertEqual(ar.pb_read_varint(data, 0), (value, len(data)))

    def test_decode_starts_at_the_index_and_stops_after_the_value(self):
        self.assertEqual(ar.pb_read_varint(bytes.fromhex("ff ac 02 55"), 1), (300, 3))

    def test_decode_cut_short(self):
        with self.assertRaises(IndexError):
            ar.pb_read_varint(b"\x80", 0)

    def test_fields(self):
        self.assertEqual(ar.pb_varint(1, 300), bytes.fromhex("08 ac 02"))
        self.assertEqual(ar.pb_bytes(2, b"\x01\x02"), bytes.fromhex("12 02 01 02"))
        self.assertEqual(ar.pb_bytes(3, "Hi"), bytes.fromhex("1a 02 48 69"))


class ButtonPacketTest(unittest.TestCase):
    def check(self, packet, payload):
        self.assertEqual(packet, bytes([1, 6, 0, 0, 0, 16 + len(payload)]) + ASYNC + payload)

    def test_pressed(self):
        self.check(ar.PKT_PRESSED, PRESSED)

    def test_released(self):
        self.check(ar.PKT_RELEASED_FULL, RELEASED + PADDLES)
        self.check(ar.PKT_RELEASED, RELEASED)

    def test_heartbeat(self):
        self.check(ar.PKT_HEARTBEAT, HEARTBEAT)

    def test_pressing_changes_only_the_ride_on_bit(self):
        pressed, _ = ar.pb_read_varint(ar.Z_PRESSED, 2)
        released, _ = ar.pb_read_varint(ar.RELEASED, 2)
        self.assertEqual(pressed ^ released, 0x80)


class IdentityTest(AppTestCase):
    def test_identity_is_created_once_then_reused(self):
        first, second = ar.Identity(), ar.Identity()
        self.assertEqual(vars(first), vars(second))
        self.assertRegex(first.serial, r"^3225\d{7}$")
        self.assertRegex(first.mac, r"^B4:6F:2D(:[0-9A-F]{2}){3}$")
        self.assertRegex(first.name, r"^KICKR BIKE PRO [0-9A-F]{4}$")


class DirConTest(AsyncAppTestCase):
    """Plays Zwift's part against the real Controller."""

    async def asyncSetUp(self):
        self.identity = ar.Identity()
        self.ctl = ar.Controller(self.identity, hold_seconds=0.05)
        self.server = await asyncio.start_server(self.ctl.handle, "127.0.0.1", 0)
        self.addCleanup(self.server.close)
        self.reader, self.writer = await self.connect()

    async def connect(self):
        reader, writer = await asyncio.open_connection(*self.server.sockets[0].getsockname())
        self.addAsyncCleanup(self.disconnect, writer)
        return reader, writer

    async def disconnect(self, writer):
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass

    async def receive(self):
        """(message id, sequence, result code, body) of the next packet."""
        async def read():
            version, msg_id, seq, rc, length = struct.unpack(">BBBBH", await self.reader.readexactly(6))
            self.assertEqual(version, 1)
            return msg_id, seq, rc, await self.reader.readexactly(length)
        return await asyncio.wait_for(read(), 5)

    async def request(self, msg_id, body=b"", seq=7):
        self.writer.write(struct.pack(">BBBBH", 1, msg_id, seq, 0, len(body)) + body)
        return await self.receive()

    async def command(self, data):
        """Write to the controller and check that the write itself is acknowledged."""
        self.assertEqual(await self.request(4, SYNC_RX + data), (4, 7, 0, SYNC_RX))

    async def handshake(self):
        await self.command(b"RideOn\x01\x02")
        self.assertEqual(await self.receive(), (6, 0, 0, SYNC_TX + b"RideOn\x02\x03"))
        self.assertEqual(await self.receive(), (6, 0, 0, ASYNC + HEARTBEAT))

    async def until(self, condition):
        async def poll():
            while not condition():
                await asyncio.sleep(0.01)
        await asyncio.wait_for(poll(), 5)

    async def test_discover_services(self):
        self.assertEqual(await self.request(1, seq=42), (1, 42, 0, SERVICE))

    async def test_discover_characteristics(self):
        self.assertEqual(await self.request(2, SERVICE),
                         (2, 7, 0, SERVICE + SYNC_RX + b"\x02" + ASYNC + b"\x04" + SYNC_TX + b"\x04"))
        self.assertEqual(await self.request(2, UNKNOWN), (2, 7, 3, UNKNOWN))

    async def test_enable_notifications(self):
        self.assertEqual(await self.request(5, ASYNC + b"\x01"), (5, 7, 0, ASYNC))
        self.assertEqual(await self.request(5, UNKNOWN + b"\x01"), (5, 7, 4, UNKNOWN))

    async def test_unknown_message(self):
        self.assertEqual(await self.request(99), (99, 7, 1, b""))

    async def test_handshake_connects_and_disconnecting_ends_it(self):
        await self.request(1)
        self.assertFalse(self.ctl.connected, "an open connection isn't ready before the handshake")
        await self.handshake()
        self.assertTrue(self.ctl.connected)
        self.writer.close()
        await self.until(lambda: not self.ctl.connected)

    async def test_get_device_info(self):
        await self.command(bytes.fromhex("00 08 00"))
        pages = [await self.receive(), await self.receive()]
        for msg_id, seq, rc, body in pages:
            self.assertEqual((msg_id, seq, rc), (6, 0, 0))
            self.assertTrue(body.startswith(SYNC_TX + bytes.fromhex("3c 08 00 12")))
        self.assertIn(self.identity.serial.encode(), pages[0][3])
        self.assertIn(self.identity.uid.encode(), pages[1][3])

    async def test_get_other_objects(self):
        for request, reply in {
            "00 08 10": "3c 08 10 12 00",
            "00 08 83 06": "3c 08 83 06",
            "00 08 80 08": "3c 08 80 08 12 1d 08 d8 01 10 03 1a 0a 08 01 10 ff ff 03 18 fe ff 03"
                           " 1a 0a 08 02 10 ff ff 03 18 fe ff 03",
            "00 08 80 0a": "3c 08 80 0a 12 03 0a 01 05",
            "00 08 05": "3c 08 05 12 00",                # not one the app knows: empty reply
        }.items():
            with self.subTest(request=request):
                await self.command(bytes.fromhex(request))
                self.assertEqual(await self.receive(), (6, 0, 0, SYNC_TX + bytes.fromhex(reply)))

    async def test_set_commands(self):
        for request, reply in {"44 01": "3e 08 44 10 00", "41 01": "3e 08 41 10 01"}.items():
            with self.subTest(request=request):
                await self.command(bytes.fromhex(request))
                self.assertEqual(await self.receive(), (6, 0, 0, SYNC_TX + bytes.fromhex(reply)))

    async def test_press_ride_on(self):
        await self.handshake()
        with mock.patch.object(ar, "BUTTON_INTERVAL", 0.005):
            await self.ctl.press_ride_on()
        frames = [await self.receive()]
        while frames[-1] != (6, 0, 0, ASYNC + RELEASED):
            frames.append(await self.receive())
        held = frames[:-9]
        self.assertGreaterEqual(len(held), 1)
        self.assertEqual(set(held), {(6, 0, 0, ASYNC + PRESSED)})
        self.assertEqual(frames[-9:-1], [(6, 0, 0, ASYNC + RELEASED + PADDLES)] * 8)

    async def test_buttons_go_only_to_connections_that_did_the_handshake(self):
        _, idle = await self.connect()
        await self.handshake()
        await self.until(lambda: len(self.ctl.sessions) == 2)
        waiting = next(s for s in self.ctl.sessions if not s.ready)
        with mock.patch.object(waiting, "writer") as writer:
            await self.ctl.broadcast(ar.PKT_PRESSED)
        writer.write.assert_not_called()
        self.assertEqual(await self.receive(), (6, 0, 0, ASYNC + PRESSED))


if __name__ == "__main__":
    unittest.main()
