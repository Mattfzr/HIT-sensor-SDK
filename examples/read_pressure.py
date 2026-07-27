"""最小 API 示例；把 COM3 改成 Windows 设备管理器中看到的端口。"""

from hwk_tactile import TactileSensorBus


with TactileSensorBus("COM3") as hand:
    for reading in hand.iter_readings(device_ids=range(1, 7)):
        for packet in reading.packets:
            print(
                f"ID={packet.device_id}, shape={packet.rows}x{packet.columns}, "
                f"unit={packet.unit}, "
                f"matrix={packet.matrix}"
            )
