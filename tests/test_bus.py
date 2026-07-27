import unittest

from hwk_tactile import TactileSensorBus
from hwk_tactile.protocol import CHANNEL_CALIBRATION, CHANNEL_DATA, Operation, decode_frame, encode_frame, make_flags


class FakeSerial:
    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.is_open = True
        self._rx = bytearray()
        self.writes: list[bytes] = []

    @property
    def in_waiting(self) -> int:
        return len(self._rx)

    def reset_input_buffer(self) -> None:
        self._rx.clear()

    def write(self, data: bytes) -> int:
        self.writes.append(data)
        request = decode_frame(data)
        if request.channel == CHANNEL_DATA:
            payload = b"\x01\x01\x02\x02\x01\x00\x02\x00\x03\x00\x04\x00"
            response_flags = make_flags(request.request_id, Operation.ACK_EXAMPLE)
            self._rx.extend(encode_frame(request.device_id, CHANNEL_DATA, response_flags, payload))
        return len(data)

    def read(self, size: int = 1) -> bytes:
        if not self._rx:
            return b""
        size = min(size, len(self._rx))
        result = bytes(self._rx[:size])
        del self._rx[:size]
        return result

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.is_open = False


class BusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fake: FakeSerial | None = None

        def factory(**kwargs: object) -> FakeSerial:
            self.fake = FakeSerial(**kwargs)
            return self.fake

        self.bus = TactileSensorBus("COM_TEST", serial_factory=factory)

    def tearDown(self) -> None:
        self.bus.close()

    def test_poll_device(self) -> None:
        reading = self.bus.poll_device(3)

        self.assertEqual(reading.device_id, 3)
        self.assertEqual(reading.packets[0].matrix, ((1, 2), (3, 4)))
        assert self.fake is not None
        request = decode_frame(self.fake.writes[0])
        self.assertEqual(request.channel, CHANNEL_DATA)
        self.assertEqual(request.payload, b"\x01")
        self.assertEqual(self.fake.kwargs["baudrate"], 921600)

    def test_calibration_frame(self) -> None:
        self.bus.send_zero_calibration(2, 2)

        assert self.fake is not None
        frame = decode_frame(self.fake.writes[-1])
        self.assertEqual(frame.device_id, 2)
        self.assertEqual(frame.channel, CHANNEL_CALIBRATION)
        self.assertEqual(frame.operation, Operation.PUT)
        self.assertEqual(frame.payload, b"\x01\x02")


if __name__ == "__main__":
    unittest.main()

