import unittest
import struct

from hwk_tactile.errors import CRCError, ProtocolError
from hwk_tactile.protocol import (
    CHANNEL_DATA,
    FrameParser,
    Operation,
    crc16,
    decode_frame,
    encode_frame,
    make_flags,
    parse_pressure_payload,
    parse_pressure_payloads,
)


class ProtocolTests(unittest.TestCase):
    def test_crc_matches_document_query(self) -> None:
        self.assertEqual(crc16(b"\x01"), 0xC0C1)
        self.assertEqual(crc16(b"\x01").to_bytes(2, "little"), b"\xC1\xC0")

    def test_encode_matches_document_id5_query(self) -> None:
        frame = encode_frame(5, CHANNEL_DATA, 0xE1, b"\x01")
        self.assertEqual(frame.hex(" ").upper(), "3C 3C 52 E1 01 00 01 C1 C0 3E 3E")

    def test_decode_document_response_and_pressure_matrix(self) -> None:
        values = tuple(range(72))
        payload = b"\x01\x01\x06\x0C" + b"".join(
            value.to_bytes(2, "little") for value in values
        )
        raw = encode_frame(5, CHANNEL_DATA, 0xE2, payload)
        frame = decode_frame(raw)
        packet = parse_pressure_payload(frame, received_at=123.0)

        self.assertEqual(len(payload), 148)
        self.assertEqual(frame.operation, Operation.ACK_EXAMPLE)
        self.assertEqual(packet.rows, 12)
        self.assertEqual(packet.columns, 6)
        self.assertEqual(packet.matrix[0], (0, 1, 2, 3, 4, 5))
        self.assertEqual(packet.matrix[-1], (66, 67, 68, 69, 70, 71))

    def test_document_zero_payload_crc(self) -> None:
        payload = b"\x01\x01\x06\x0C" + bytes(6 * 12 * 2)
        self.assertEqual(len(payload), 148)
        self.assertEqual(crc16(payload), 0x1C29)

    def test_incremental_parser_handles_noise_fragmentation_and_bad_crc(self) -> None:
        good = encode_frame(1, CHANNEL_DATA, make_flags(7, Operation.ACK), b"\x01\x01\x01\x01\x34\x12")
        bad = bytearray(good)
        bad[-4] ^= 0xFF
        parser = FrameParser()

        self.assertEqual(parser.feed(b"noise<"), [])
        frames = parser.feed(bytes(bad) + good[:3])
        self.assertEqual(frames, [])
        frames = parser.feed(good[3:])

        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].device_id, 1)
        self.assertGreaterEqual(parser.crc_errors, 1)

    def test_decode_rejects_crc_error(self) -> None:
        raw = bytearray(encode_frame(1, CHANNEL_DATA, 1, b"\x01"))
        raw[6] = 2
        with self.assertRaises(CRCError):
            decode_frame(raw)

    def test_pressure_size_must_match_header(self) -> None:
        frame = decode_frame(
            encode_frame(1, CHANNEL_DATA, 2, b"\x01\x01\x02\x02\x00\x00")
        )
        with self.assertRaises(ProtocolError):
            parse_pressure_payload(frame)

    def test_parser_returns_multiple_frames_from_one_read(self) -> None:
        first = encode_frame(
            1,
            CHANNEL_DATA,
            make_flags(1, Operation.ACK),
            b"\x01\x01\x01\x01\x01\x00",
        )
        second = encode_frame(
            2,
            CHANNEL_DATA,
            make_flags(2, Operation.ACK_EXAMPLE),
            b"\x01\x01\x01\x01\x02\x00",
        )

        frames = FrameParser().feed(first + second)

        self.assertEqual([frame.device_id for frame in frames], [1, 2])
        self.assertEqual([frame.request_id for frame in frames], [1, 2])

    def test_parse_com7_composite_payload(self) -> None:
        # COM7 实机抓包：压力矩阵 + Fx/Fy/法向合力三个 32 位分量。
        pressure_values = (
            0, 0, 0, 0,
            0, 0, 0, 0,
            0, 0, 0, 0,
            2, 9, 7, 0,
            6, 16, 10, 0,
            10, 18, 16, 0,
            3, 10, 5, 0,
            0, 0, 0, 0,
        )
        payload = (
            bytes((2, 1, 4, 8))
            + b"".join(value.to_bytes(2, "little") for value in pressure_values)
            + bytes((2, 3, 4))
            + struct.pack("<fff", 0.669, -0.0359, 112.0)
        )
        frame = decode_frame(encode_frame(1, CHANNEL_DATA, 0x47, payload))

        blocks = parse_pressure_payloads(frame, received_at=123.0)

        self.assertEqual(len(blocks), 2)
        self.assertEqual((blocks[0].rows, blocks[0].columns), (8, 4))
        self.assertEqual(blocks[0].bytes_per_value, 2)
        self.assertEqual(blocks[0].unit, "g")
        self.assertEqual(len(blocks[0].values), 32)
        self.assertEqual((blocks[1].rows, blocks[1].columns), (1, 3))
        self.assertEqual(blocks[1].bytes_per_value, 4)
        self.assertEqual(blocks[1].unit, "g")
        self.assertEqual(blocks[1].data_type, "force_summary")
        self.assertEqual(blocks[1].labels, ("Fx", "Fy", "Fnormal_sum"))
        self.assertAlmostEqual(blocks[1].values[0], 0.669, places=5)
        self.assertAlmostEqual(blocks[1].values[1], -0.0359, places=5)
        self.assertAlmostEqual(blocks[1].values[2], 112.0, places=5)
        self.assertAlmostEqual(sum(blocks[0].values), blocks[1].values[2], places=5)


if __name__ == "__main__":
    unittest.main()
