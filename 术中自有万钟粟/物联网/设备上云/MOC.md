# 设备上云

[←MOC](../MOC.md) | [←主页](../../../index.md)

---

> 嵌入式物联网分层学习索引：消息封装 → MQTT → TLS → TCP/IP → 网络接入。

## 第 1 层：物模型与消息封装层

- 1.1 [物模型](./物模型.md)：属性 / 事件 / 服务的规范定义。
- 1.2 [JSON 序列化与 payload 构造](./JSON序列化.md)：结构化数据 → payload 字节串。
- 1.3 [Topic 设计与 QoS 选择](./Topic与QoS.md)：分级命名、QoS 0/1/2 怎么挑。

## 第 2 层：应用协议层（MQTT）

- 2.1 [MQTT 控制报文](./MQTT控制报文.md)：CONNECT / PUBLISH / SUBSCRIBE / PINGREQ 帧格式。
- 2.2 [会话与保活](./会话与保活.md)：Clean Session、Keep Alive、Will 遗嘱。
- 2.3 [QoS 与确认机制](./QoS与确认机制.md)：QoS 0/1/2 的报文流程、重传与去重。

## 第 3 层：安全传输层（TLS）

- 3.1 [TLS 握手](./TLS握手.md)：ClientHello、证书校验、密钥协商、SNI / ALPN。
- 3.2 [对称加密与完整性](./对称加密与完整性.md)：AES-GCM、HMAC 及版本差异。
- 3.3 [证书与信任链](./证书与信任链.md)：CA、自签、单向 / 双向认证。

## 第 4 层：传输与网络层（TCP/IP）

- 4.1 [DNS 解析](./DNS解析.md)：域名 → IP。
- 4.2 [TCP 连接管理](./TCP连接管理.md)：三次握手、分段、重传、TCP Keepalive。
- 4.3 [Socket 与 LwIP](./Socket与LwIP.md)：嵌入式 TCP/IP 栈 API。

## 第 5 层：物理接入层

- 5.1 [Wi-Fi 接入](./WiFi接入.md)：STA / AP、SSID / PSK、连接状态机。
- 5.2 [Wi-Fi 配网](./WiFi配网.md)：SmartConfig / BLE 配网 / SoftAP。
- 5.3 [蜂窝接入](./蜂窝接入.md)：4G Cat.1 / NB-IoT、AT 指令、PDP 激活。
- 5.4 [以太网接入](./以太网接入.md)：MAC / PHY、RMII。

## 横向：跨层能力

- [连接生命周期](./连接生命周期.md)：状态机、指数退避重连、离线缓存补传。
- [设备身份与认证](./设备身份与认证.md)：三元组、X.509、一机一密。
- [测试与实践](./测试与实践.md)：MQTTX、Wireshark 抓包、弱网注入。
