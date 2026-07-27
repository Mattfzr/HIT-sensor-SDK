"""基于 Tkinter 的轻量实时压力热力图。"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from time import monotonic
import tkinter as tk
from tkinter import ttk

from .bus import TactileSensorBus
from .errors import TactileError
from .protocol import PressurePacket, PressureReading


def heat_color(value: int | float, minimum: int | float, maximum: int | float) -> str:
    """将数值映射为蓝-青-黄-红热力颜色。"""

    ratio = 0.0 if maximum <= minimum else (value - minimum) / (maximum - minimum)
    ratio = max(0.0, min(1.0, ratio))
    if ratio < 1 / 3:
        local = ratio * 3
        red, green, blue = 20, int(70 + 170 * local), int(210 + 35 * local)
    elif ratio < 2 / 3:
        local = (ratio - 1 / 3) * 3
        red, green, blue = int(20 + 235 * local), 240, int(245 - 210 * local)
    else:
        local = (ratio - 2 / 3) * 3
        red, green, blue = 255, int(240 - 190 * local), 35
    return f"#{red:02x}{green:02x}{blue:02x}"


def text_color(value: int | float, minimum: int | float, maximum: int | float) -> str:
    ratio = 0.0 if maximum <= minimum else (value - minimum) / (maximum - minimum)
    return "#111111" if 0.25 <= ratio <= 0.78 else "#ffffff"


class HeatmapPanel(ttk.Frame):
    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, padding=6)
        self.summary = ttk.Label(self, anchor="w")
        self.summary.pack(fill="x", pady=(0, 4))
        self.canvas = tk.Canvas(self, highlightthickness=1, highlightbackground="#888888")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _event: self.redraw())
        self.packet: PressurePacket | None = None
        self.scale_max = 1.0

    def update_packet(self, packet: PressurePacket) -> None:
        self.packet = packet
        values = packet.values
        unit = packet.unit or ""
        self.scale_max = max(float(max(abs(value) for value in values)), self.scale_max * 0.92, 1.0)
        if packet.data_type == "force_summary":
            fx, fy, normal_sum = values
            summary = (
                f"力汇总   Fx {fx:.3f}{unit}   Fy {fy:.3f}{unit}   "
                f"法向合力 {normal_sum:.3f}{unit}"
            )
        else:
            summary = (
                f"空间压力块 {packet.packet_index}/{packet.total_packets}   "
                f"{packet.rows}×{packet.columns}   {packet.bytes_per_value * 8}-bit   "
                f"最小 {min(values)}{unit}   最大 {max(values)}{unit}   "
                f"平均 {sum(values) / len(values):.1f}{unit}"
            )
        self.summary.configure(text=summary)
        self.redraw()

    def redraw(self) -> None:
        packet = self.packet
        if packet is None:
            return
        self.canvas.delete("all")
        width = max(1, self.canvas.winfo_width())
        height = max(1, self.canvas.winfo_height())
        cell_width = width / packet.columns
        cell_height = height / packet.rows
        minimum = -int(self.scale_max) if packet.data_type == "force_summary" else 0
        maximum = int(self.scale_max)
        show_values = min(cell_width, cell_height) >= 28
        for row_index, row in enumerate(packet.matrix):
            for column_index, value in enumerate(row):
                x0 = column_index * cell_width
                y0 = row_index * cell_height
                x1 = (column_index + 1) * cell_width
                y1 = (row_index + 1) * cell_height
                self.canvas.create_rectangle(
                    x0,
                    y0,
                    x1,
                    y1,
                    fill=heat_color(value, minimum, maximum),
                    outline="#777777",
                )
                if show_values:
                    self.canvas.create_text(
                        (x0 + x1) / 2,
                        (y0 + y1) / 2,
                        text=(
                            f"{packet.labels[column_index]}\n"
                            f"{value:.3f}{packet.unit or ''}"
                            if packet.labels
                            else str(value)
                        ),
                        fill=text_color(value, minimum, maximum),
                    )


@dataclass(frozen=True, slots=True)
class ViewerError:
    message: str


class LiveViewer:
    def __init__(
        self,
        root: tk.Tk,
        port: str,
        device_id: int,
        rate: float,
        timeout: float,
    ) -> None:
        self.root = root
        self.root.title("华威科触觉传感器")
        self.root.geometry("820x560")
        self.port_var = tk.StringVar(value=port)
        self.device_var = tk.IntVar(value=device_id)
        self.rate_var = tk.DoubleVar(value=rate)
        self.timeout = timeout
        self.status_var = tk.StringVar(value="未启动")
        self._messages: queue.Queue[PressureReading | ViewerError] = queue.Queue(maxsize=1)
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._panels: list[HeatmapPanel] = []
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(40, self._process_messages)
        self.start()

    def _build_ui(self) -> None:
        controls = ttk.Frame(self.root, padding=8)
        controls.pack(fill="x")
        ttk.Label(controls, text="端口").pack(side="left")
        self.port_entry = ttk.Entry(controls, textvariable=self.port_var, width=9)
        self.port_entry.pack(side="left", padx=(4, 12))
        ttk.Label(controls, text="设备 ID").pack(side="left")
        self.device_spin = ttk.Spinbox(
            controls, from_=1, to=15, textvariable=self.device_var, width=5
        )
        self.device_spin.pack(side="left", padx=(4, 12))
        ttk.Label(controls, text="频率 Hz").pack(side="left")
        self.rate_spin = ttk.Spinbox(
            controls, from_=1, to=60, increment=1, textvariable=self.rate_var, width=6
        )
        self.rate_spin.pack(side="left", padx=(4, 12))
        self.start_button = ttk.Button(controls, text="启动", command=self.start)
        self.start_button.pack(side="left", padx=4)
        self.stop_button = ttk.Button(controls, text="停止", command=self.stop)
        self.stop_button.pack(side="left", padx=4)
        ttk.Label(controls, textvariable=self.status_var).pack(side="right")

        self.content = ttk.Frame(self.root, padding=(8, 0, 8, 8))
        self.content.pack(fill="both", expand=True)

    def start(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        try:
            device_id = int(self.device_var.get())
            rate = float(self.rate_var.get())
            if not 1 <= device_id <= 15 or rate <= 0:
                raise ValueError
        except (tk.TclError, ValueError):
            self.status_var.set("设备 ID 或频率无效")
            return
        self._stop_event.clear()
        self._set_controls_running(True)
        self.status_var.set(f"正在连接 {self.port_var.get()}…")
        self._worker = threading.Thread(
            target=self._read_loop,
            args=(self.port_var.get(), device_id, rate),
            daemon=True,
        )
        self._worker.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._set_controls_running(False)
        self.status_var.set("已停止")

    def close(self) -> None:
        self._stop_event.set()
        self.root.destroy()

    def _set_controls_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.port_entry.configure(state=state)
        self.device_spin.configure(state=state)
        self.rate_spin.configure(state=state)
        self.start_button.configure(state="disabled" if running else "normal")
        self.stop_button.configure(state="normal" if running else "disabled")

    def _publish(self, message: PressureReading | ViewerError) -> None:
        try:
            self._messages.get_nowait()
        except queue.Empty:
            pass
        self._messages.put_nowait(message)

    def _read_loop(self, port: str, device_id: int, rate: float) -> None:
        period = 1.0 / rate
        try:
            with TactileSensorBus(port, response_timeout=self.timeout) as bus:
                while not self._stop_event.is_set():
                    started = monotonic()
                    try:
                        self._publish(bus.poll_device(device_id))
                    except TactileError as error:
                        self._publish(ViewerError(str(error)))
                    remaining = period - (monotonic() - started)
                    if remaining > 0:
                        self._stop_event.wait(remaining)
        except (OSError, RuntimeError) as error:
            self._publish(ViewerError(str(error)))

    def _process_messages(self) -> None:
        try:
            message = self._messages.get_nowait()
        except queue.Empty:
            message = None
        if isinstance(message, ViewerError):
            self.status_var.set(f"错误：{message.message}")
        elif isinstance(message, PressureReading):
            self.status_var.set(
                f"COM 正常 · ID {message.device_id} · {self.rate_var.get():g} Hz"
            )
            self._update_panels(message)
        self.root.after(40, self._process_messages)

    def _update_panels(self, reading: PressureReading) -> None:
        while len(self._panels) < len(reading.packets):
            self._panels.append(HeatmapPanel(self.content))
        for index, panel in enumerate(self._panels):
            if index < len(reading.packets):
                panel.pack(side="left", fill="both", expand=True, padx=4)
                panel.update_packet(reading.packets[index])
            else:
                panel.pack_forget()


def run_viewer(port: str, device_id: int, rate: float, timeout: float) -> None:
    root = tk.Tk()
    LiveViewer(root, port, device_id, rate, timeout)
    root.mainloop()
