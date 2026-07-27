import unittest

from hwk_tactile.cli import build_parser
from hwk_tactile.viewer import heat_color


class CliTests(unittest.TestCase):
    def test_read_defaults_to_five_hz(self) -> None:
        args = build_parser().parse_args(("read", "--port", "COM7", "--ids", "1"))
        self.assertEqual(args.rate, 5.0)
        self.assertEqual(args.ids, (1,))

    def test_visualize_arguments(self) -> None:
        args = build_parser().parse_args(
            ("visualize", "--port", "COM8", "--id", "2", "--rate", "5")
        )
        self.assertEqual(args.port, "COM8")
        self.assertEqual(args.device_id, 2)
        self.assertEqual(args.rate, 5.0)

    def test_heat_color_is_bounded(self) -> None:
        self.assertRegex(heat_color(-1, 0, 100), r"^#[0-9a-f]{6}$")
        self.assertRegex(heat_color(200, 0, 100), r"^#[0-9a-f]{6}$")


if __name__ == "__main__":
    unittest.main()
