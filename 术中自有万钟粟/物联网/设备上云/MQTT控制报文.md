# MQTT控制报文

[←MOC](./MOC.md) | [←主页](../../../index.md)

---

## 报文结构

MQTT 报文由固定报头、按类型存在的可变报头和 payload 组成。固定报头包含类型、类型相关标志与 Remaining Length；长度字段采用变长编码，不能假定只有一个字节。

| 报文 | 作用 |
| --- | --- |
| CONNECT / CONNACK | 请求建立 MQTT 连接并返回结果 |
| PUBLISH | 携带 Topic 和消息，QoS 大于 0 时包含 Packet Identifier |
| SUBSCRIBE / SUBACK | 请求订阅并返回各项结果 |
| PINGREQ / PINGRESP | 检查空闲连接活性 |
| DISCONNECT | 主动结束协议连接 |

## 解析边界

TCP 是字节流，单次接收可能只有半帧或包含多帧。先解析固定报头和剩余长度，再积累完整报文；检查最大报文大小、字段长度和非法标志。

MQTT 3.1.1 与 MQTT 5 的属性、原因码和部分字段不同，组包与解析都必须遵守协商版本。

