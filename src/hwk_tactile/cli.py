"""Windows 命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from statistics import fmean
from time import monotonic, sleep, strftime

from .bus import DEFAULT_DEVICE_IDS, TactileSensorBus, list_serial_ports
from .errors import TactileError


def parse_device_ids(value: str) -> tuple[int, ...]:
    ids: list[int] = []
    for part in value.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            start_text, end_text = token.split("-", 1)
            ids.extend(range(int(start_text, 0), int(end_text, 0) + 1))
        else:
            ids.append(int(token, 0))
    if not ids or any(not 1 <= item <= 15 for item in ids):
        raise argparse.ArgumentTypeError("设备 ID 应类似 1-6、1,3,6 或 0x1,0x2")
    return tuple(dict.fromkeys(ids))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="华威科灵巧手压力传感器工具")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("ports", help="列出 Windows COM 口")

    read_parser = subparsers.add_parser("read", help="读取实时压力传感器输出值")
    read_parser.add_argument("--port", help="例如 COM3；只有一个 COM 口时可省略")
    read_parser.add_argument("--ids", type=parse_device_ids, default=DEFAULT_DEVICE_IDS)
    read_parser.add_argument("--timeout", type=float, default=0.2, help="单设备响应超时秒数")
    read_parser.add_argument("--interval", type=float, default=0.0, help="两次请求间隔秒数")
    read_parser.add_argument(
        "--rate",
        type=float,
        default=5.0,
        help="完整轮询频率 Hz；默认 5，设为 0 表示不限速",
    )
    read_parser.add_argument("--cycles", type=int, default=0, help="轮询轮数；0 表示持续运行")
    read_parser.add_argument("--json", action="store_true", help="逐包输出 JSON")
    read_parser.add_argument("--show-matrix", action="store_true", help="打印完整矩阵")
    read_parser.add_argument(
        "--strict-timeout",
        action="store_true",
        help="任一设备超时就退出；默认跳过未连接的 ID",
    )

    calibrate_parser = subparsers.add_parser("calibrate", help="发送归零校准指令")
    calibrate_parser.add_argument("--port", help="例如 COM3")
    calibrate_parser.add_argument("--ids", type=parse_device_ids, default=DEFAULT_DEVICE_IDS)
    calibrate_parser.add_argument(
        "--action",
        choices=("off", "on", "recalibrate"),
        default="recalibrate",
    )

    visualize_parser = subparsers.add_parser("visualize", help="显示实时压力热力图")
    visualize_parser.add_argument("--port", default="COM7", help="Windows COM 口")
    visualize_parser.add_argument("--id", type=int, default=1, dest="device_id")
    visualize_parser.add_argument("--rate", type=float, default=10.0, help="刷新频率 Hz")
    visualize_parser.add_argument("--timeout", type=float, default=0.3, help="响应超时秒数")
    return parser


def print_reading(reading: object, as_json: bool, show_matrix: bool) -> None:
    from .protocol import PressureReading

    assert isinstance(reading, PressureReading)
    for packet in reading.packets:
        if as_json:
            output = {
                "timestamp": packet.received_at,
                "device_id": packet.device_id,
                "request_id": packet.request_id,
                "packet": packet.packet_index,
                "total_packets": packet.total_packets,
                "rows": packet.rows,
                "columns": packet.columns,
                "unit": packet.unit,
                "data_type": packet.data_type,
                "labels": packet.labels,
                "values": packet.matrix if show_matrix else packet.values,
            }
            print(json.dumps(output, ensure_ascii=False))
            continue
        minimum = min(packet.values)
        maximum = max(packet.values)
        mean = fmean(packet.values)
        unit = packet.unit or ""
        if packet.data_type == "force_summary":
            fx, fy, normal_sum = packet.values
            print(
                f"[{strftime('%H:%M:%S')}] ID=0x{packet.device_id:02X} "
                f"力汇总 Fx={fx:.3f}{unit} Fy={fy:.3f}{unit} "
                f"Fnormal_sum={normal_sum:.3f}{unit}"
            )
            continue
        print(
            f"[{strftime('%H:%M:%S')}] ID=0x{packet.device_id:02X} "
            f"包={packet.packet_index}/{packet.total_packets} "
            f"尺寸={packet.rows}x{packet.columns} "
            f"位宽={packet.bytes_per_value * 8}bit "
            f"min={minimum}{unit} max={maximum}{unit} mean={mean:.1f}{unit}"
        )
        if show_matrix:
            for row in packet.matrix:
                print("  " + " ".join(f"{value:5d}" for value in row))


def run_ports() -> int:
    ports = list_serial_ports()
    if not ports:
        print("未发现 COM 口")
        return 1
    for port in ports:
        print(f"{port.device:8} {port.description} [{port.hwid}]")
    return 0


def run_read(args: argparse.Namespace) -> int:
    if args.rate < 0:
        raise ValueError("轮询频率不能小于 0")
    with TactileSensorBus(port=args.port, response_timeout=args.timeout) as bus:
        print(f"已打开 {bus.port} @ {bus.baudrate}，按 Ctrl+C 停止", file=sys.stderr)
        completed_cycles = 0
        while args.cycles == 0 or completed_cycles < args.cycles:
            cycle_started = monotonic()
            try:
                readings = bus.poll_devices(
                    args.ids,
                    ignore_timeouts=not args.strict_timeout,
                    interval=args.interval,
                )
            except (OSError, IOError) as error:
                print(f"串口连接中断：{error}；1 秒后重连 {bus.port}", file=sys.stderr)
                sleep(1.0)
                bus.reconnect(delay=0.0)
                continue
            for reading in readings.values():
                print_reading(reading, args.json, args.show_matrix)
            completed_cycles += 1
            if args.rate > 0:
                remaining = (1.0 / args.rate) - (monotonic() - cycle_started)
                if remaining > 0:
                    sleep(remaining)
    return 0


def run_calibrate(args: argparse.Namespace) -> int:
    commands = {"off": 0, "on": 1, "recalibrate": 2}
    with TactileSensorBus(port=args.port) as bus:
        for device_id in args.ids:
            bus.send_zero_calibration(device_id, commands[args.action])
            print(f"已向 ID=0x{device_id:02X} 发送 {args.action}")
    return 0


def run_visualize(args: argparse.Namespace) -> int:
    if not 1 <= args.device_id <= 15:
        raise ValueError("设备 ID 必须在 1..15 之间")
    if args.rate <= 0:
        raise ValueError("可视化刷新频率必须大于 0")
    from .viewer import run_viewer

    run_viewer(args.port, args.device_id, args.rate, args.timeout)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "ports":
            return run_ports()
        if args.command == "read":
            return run_read(args)
        if args.command == "calibrate":
            return run_calibrate(args)
        if args.command == "visualize":
            return run_visualize(args)
    except KeyboardInterrupt:
        print("\n已停止", file=sys.stderr)
        return 130
    except (TactileError, OSError, RuntimeError, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
