# Socket与LwIP

[←MOC](./MOC.md) | [←主页](../../../index.md)

---

## API 与协议栈

Socket 是应用访问网络的接口；LwIP 是嵌入式 TCP/IP 栈，提供 raw、netconn、socket 等 API，能否使用由系统模式与编译配置决定。

Socket 常见流程为 `getaddrinfo → socket → connect → send/recv → close`。启用 TLS 后由 TLS 库通过底层读写回调访问 Socket。

## 线程与资源

raw API 的回调通常运行在协议栈上下文，不能阻塞；跨线程调用必须遵守 LwIP 的线程模型，不能认为所有 API 都可从任意任务或中断调用。

连接应有明确的资源所有者，处理部分发送、接收组帧、超时与关闭竞态。排障时检查 pbuf、TCP 控制块、堆、邮箱和任务栈，不只增大应用缓冲区。

