# 华威科灵巧手压力传感器 Python 接口

面向 Windows 和图片所示 USB-C 转接板的华威科压力传感器接口。当前版本按通信协议
V1.6.250303 的主从模式轮询 ID `0x01` 到 `0x06`，输出传感器内部标定后的压力矩阵。
压阻数据以小端 `uint16` 编码，每两个字节代表一个传感点区域，数值单位为克（`g`）。

## 1. Windows 安装

连接转接板后，先在“设备管理器 -> 端口 (COM 和 LPT)”中确认 COM 号。然后在 HIT 目录运行：

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e .
```

每次新开 PowerShell 都需要重新激活虚拟环境，之后才能直接使用 `hwk-tactile`。
如果不想激活，也可以始终通过完整路径运行：

```powershell
.\.venv\Scripts\hwk-tactile.exe ports
.\.venv\Scripts\hwk-tactile.exe read --port COM7 --ids 1
```

列出 pyserial 能看到的端口：

```powershell
hwk-tactile ports
```

如果 Windows 未出现新的 COM 口，需要先安装转接板所用 USB 串口芯片的官方驱动；仅凭照片无法可靠确定芯片型号。

## 2. 实时读取

终端读取默认限制为每秒 5 个完整轮询周期，避免串口和终端刷新过快：

```powershell
hwk-tactile read --port COM7 --ids 1 --rate 5 --show-matrix
```

`--rate 5` 表示 5 Hz；设为 `0` 才会取消限速。当前 COM7 只检测到 ID 1，测试时建议
使用 `--ids 1`，避免等待 ID 2～6 超时。

持续轮询五指和掌心：

```powershell
hwk-tactile read --port COM3 --ids 1-6
```

只读取一次并显示完整矩阵：

```powershell
hwk-tactile read --port COM3 --ids 1-6 --cycles 1 --show-matrix
```

输出方便程序处理的 JSON：

```powershell
hwk-tactile read --port COM3 --ids 1-6 --json
```

默认会跳过未响应的 ID。调试接线时可使用 `--strict-timeout`，让任一设备超时立即报错。

实时热力图：

```powershell
hwk-tactile visualize --port COM7 --id 1 --rate 10
```

窗口会同时显示 ID 1 返回的 `8x4 / 16-bit` 空间压力块和三个 32 位力分量，顶部可以
修改 COM 口、设备 ID 和刷新频率，并随时停止或重新启动采样。

## 3. Python API

```python
from hwk_tactile import TactileSensorBus

with TactileSensorBus("COM3", response_timeout=0.2) as hand:
    reading = hand.poll_device(1)
    packet = reading.packets[0]
    print(packet.rows, packet.columns)
    print(packet.matrix)
```

持续读取：

```python
with TactileSensorBus("COM3") as hand:
    for reading in hand.iter_readings(range(1, 7)):
        for packet in reading.packets:
            consume(packet.device_id, packet.received_at, packet.matrix)
```

归零校准：

```powershell
hwk-tactile calibrate --port COM3 --ids 1-6 --action recalibrate
```

## 4. 默认行为

- 串口为 `921600 / 8N1`，无软硬件流控。
- 使用主从模式，设备 ID 在高 4 位、通道在低 4 位。
- 数据通道为 `0x02`，轮询负载为 `0x01`。
- 动态使用响应中的行列数，不写死 `12x6`、`12x8` 或 `14x8`。
- 校验和只覆盖负载，算法为初值 0、多项式 `0xA001` 的 CRC16。
- 同时接受协议正文的 ACK `0b11` 和示例设备的 ACK `0b10`。
- 增量解析器支持拆包、粘包、前导噪声、CRC 错误和重新同步。
- `iter_readings()` 遇到串口 I/O 错误会自动重新打开端口；单个设备超时默认跳过。

## 5. 数据含义和限制

压力负载按以下方式解析：

```text
总包数 | 当前包序号 | 列数 | 行数 | rows * columns 个 uint16 小端克数值
```

COM7 实机测试表明，设备也可能把多个数据块连续放入同一个负载：

```text
总块数 | 块1序号 | 列 | 行 | 块1数据 | 块2序号 | 列 | 行 | 块2数据 | ...
```

接口同时支持协议示例的单块/多帧形式和实机的同帧复合形式。2026-07-14 的 ID 1
实机响应包含 `8x4 / uint16 / g` 空间压力块与一个力汇总包。力汇总包头部的 `03 04`
表示三个分量、每个分量四字节；随后依次为小端 IEEE-754 `float32` 类型的 `Fx`、`Fy`
和法向力总和，单位均为 `g`。不能把这 12 字节按三个 `int32` 解析，否则会得到约十亿的异常值。

`PressurePacket.values` 是一维传感器输出值，`PressurePacket.matrix` 是按行优先整理的二维矩阵，
`PressurePacket.unit` 给出已确认的单位。厂家已确认标定在传感器内部完成，主机端不应再次应用
零点或增益标定。块 1 与力汇总包的单位均为 `g`；采样点空间方向和有效量程仍待确认。

## 6. 测试

测试不需要连接硬件：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

测试覆盖协议给出的查询帧、CRC 示例、压力矩阵、坏帧重同步、ACK 兼容和模拟串口轮询。
