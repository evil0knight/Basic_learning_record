# UDS

[← 返回上级 MOC](../MOC.md) | [← 返回 BMS](../BMS/MOC.md) | [← 返回主页](../../index.md)

---

UDS（Unified Diagnostic Services）为 BMS、Bootloader 和整车诊断仪提供统一的诊断服务接口。

## 输入

- CAN/CAN FD 诊断请求
- 会话控制、安全访问和例程控制请求
- BMS 实时数据、DTC、标定参数和固件版本信息

## 处理

1. 建立默认会话、扩展会话或编程会话。
2. 校验寻址、长度、服务权限、安全访问和时序超时。
3. 处理 `0x10` 会话控制、`0x11` ECU 复位、`0x14` 清除 DTC。
4. 处理 `0x19` 读取 DTC、`0x22` 读取数据、`0x2E` 写入数据。
5. 处理 `0x27` 安全访问、`0x31` 例程控制和 `0x34/0x36/0x37` 下载流程。
6. 将参数写入、故障清除和升级请求交给 BMS Service 或 OTA 模块。

## 输出

- 正响应、否定响应和 NRC 错误码
- 实时数据、DTC、标定参数和例程执行结果
- OTA 下载控制结果和 ECU 复位请求

## 服务索引

| 服务 | 用途 |
| --- | --- |
| `0x10` | DiagnosticSessionControl |
| `0x11` | ECUReset |
| `0x14` | ClearDiagnosticInformation |
| `0x19` | ReadDTCInformation |
| `0x22` | ReadDataByIdentifier |
| `0x27` | SecurityAccess |
| `0x2E` | WriteDataByIdentifier |
| `0x31` | RoutineControl |
| `0x34/0x36/0x37` | RequestDownload/TransferData/RequestTransferExit |
