# TinyOS应用实践

[←MOC](MOC.md) | [←主页](../../../index.md)

[←返回NesC组件编程](NesC组件编程.md)

---

## 往年双色灯：配置与模块

目标：黄色灭10秒亮1秒，绿色灭2秒亮5秒。以下为TinyOS 2.x标准Timer／Leds接口示例：**约定led0代表黄色、led1代表绿色**，实际平台需调整映射；定时器参数1000按课堂常用毫秒近似1秒，精确墙钟周期需按平台TMilli时基校准。

完整配置文件TimerBlinkAppC.nc：

```nesc
configuration TimerBlinkAppC { }
implementation {
    components MainC, TimerBlinkP, LedsC;
    components new TimerMilliC() as YellowTimer;
    components new TimerMilliC() as GreenTimer;
    TimerBlinkP.Boot -> MainC.Boot;
    TimerBlinkP.Leds -> LedsC.Leds;
    TimerBlinkP.YellowTimer -> YellowTimer.Timer;
    TimerBlinkP.GreenTimer -> GreenTimer.Timer;
}
```

完整模块文件TimerBlinkP.nc：

```nesc
module TimerBlinkP {
    uses interface Boot;
    uses interface Leds;
    uses interface Timer<TMilli> as YellowTimer;
    uses interface Timer<TMilli> as GreenTimer;
}
implementation {
    bool yellowOn = FALSE;
    bool greenOn = FALSE;

    event void Boot.booted() {
        call Leds.led0Off();
        call Leds.led1Off();
        call YellowTimer.startOneShot(10000);
        call GreenTimer.startOneShot(2000);
    }
    event void YellowTimer.fired() {
        yellowOn = !yellowOn;
        if (yellowOn) {
            call Leds.led0On();
            call YellowTimer.startOneShot(1000);
        } else {
            call Leds.led0Off();
            call YellowTimer.startOneShot(10000);
        }
    }
    event void GreenTimer.fired() {
        greenOn = !greenOn;
        if (greenOn) {
            call Leds.led1On();
            call GreenTimer.startOneShot(5000);
        } else {
            call Leds.led1Off();
            call GreenTimer.startOneShot(2000);
        }
    }
}
```

这两个文件构成应用逻辑，仍需TinyOS构建环境、目标平台和Makefile。未在本环境编译，不能声称任意板卡直接运行。单次计时允许每次切换后安排不同持续时间；固定周期调用toggle只能直接表示等长亮灭。摩尔斯灯也是定时状态切换，编码表按实际规范使用，不照抄提纲中疑似有误的字母示例。

## 采集上报与通信接口

```text
Boot.booted → 启动无线服务 → startDone成功
→ 启动采样定时器 → 发采样请求 → readDone
→ 取消息载荷、写采集值 → 提交发送 → sendDone后再复用缓冲
```

单次请求和周期触发用Timer的startOneShot／startPeriodic区分，完成事件是fired。驱动原理参考[ADC](../../Cortex-M4内核原理/ADC.md)、[ADC模块库](../../../库中车马多如簇/ADC/MOC.md)和[定时器实现](../../../库中车马多如簇/TIME/MOC.md)，但TinyOS接口不能直接替换成HAL函数。

| 接口／组件 | 用途 |
| --- | --- |
| message_t | 公共消息缓冲抽象，不直接假设其内部布局 |
| Packet | 获取载荷指针、最大载荷长度等 |
| Send／Receive | 发起发送、接收回调等基本通信服务 |
| PacketAcknowledgements | 请求或查询相关链路确认 |
| RadioTimeStamping | 与无线收发时间戳相关的服务 |
| AMPacket／AMSend | 活动消息地址、类型以及向目的地址发送 |
| AMSenderC／AMReceiverC | 按消息类型配置发送和接收组件 |
| AMSnooperC／AMSnoopingReceiverC | 旁听或组合接收相关组件 |
| ActiveMessageC／ActiveMessageAddressC | 通信控制、相关地址服务 |
| SerialActiveMessageC | 串口活动消息通信 |

AMSend.send返回SUCCESS只表示请求被接受；最终完成通过sendDone报告。发送前检查长度和getPayload结果，等待sendDone前不修改仍由通信栈使用的消息缓冲；多个生产者还需序列化或使用独立缓冲。

提纲BasicMAC是一跳邻居应用，不自动实现路由。消息中的seq识别数据序号，SenderID表示来源，data[0]可放照度；TTL是多跳传播控制字段，案例未使用时不能声称它已经实现了洪泛。缓冲思想可参考[缓冲区库](../../../库中车马多如簇/缓冲区/MOC.md)，不直接把其C实现当NesC消息类型。

## 往年串口网关代码分析

原卷还原稿中的三个函数可按触发条件、输入、状态修改、后续动作分析：

| 函数 | 工作 |
| --- | --- |
| UartStream.receivedByte | 接收字符，按当前输入地址／数据状态追加；检查长度，遇结束标志或满长后提交处理任务 |
| Boot.booted | 初始化业务变量并请求启动无线服务；仍需启动完成处理和失败路径 |
| task sendData | 读取目的地址、载荷与长度，提交无线发送，更新指示灯等 |

`call AMSend.send(dest_address, &m_msg, m_len)`表示向目的节点提交m_len字节的消息发送请求，使用m_msg缓冲；不是同步等到对方收到。题目程序忽略返回值、缓冲占用和异步访问安全，工程实现应补相应检查。

还原稿判断结束字符是`'*'`，注释却说回车，应以实际条件和原图核实，不把注释当执行逻辑。异步串口事件内调用哪些接口必须检查async声明；不能据还原稿就断言它符合TinyOS并发规则。字节接收原理参考[UART模块库](../../../库中车马多如簇/UART/MOC.md)，ISR轻量处理、post后再执行较长工作。

## 工程分析题

成本考虑节点、网关、维护和电池更换；环境考虑平均能耗、电池寿命与回收；社会影响考虑监测覆盖和误报漏报；伦理考虑隐私、授权、数据准确性和安全失效处理。按具体监测场景说明措施，不能仅罗列“经济环境社会伦理”四个词。

来源：复习提纲第27～29页、现有往年双色灯与网关代码题。平台LED颜色、Timer时基、接口版本需按课程环境确认；标准示例不是对OCR缺失代码的盲目补全。
