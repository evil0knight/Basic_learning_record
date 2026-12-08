# NesC组件编程

[←MOC](MOC.md) | [←主页](../../../index.md)
[←返回TinyOS运行机制](TinyOS运行机制.md) | [←返回TinyOS应用实践](TinyOS应用实践.md)

---

## 模块、配置与接口

NesC源文件后缀.nc，将C式逻辑与静态组件连接结合。常规TinyOS设计采用静态资源配置，不把“没有动态分配”理解为所有C语言机制都被自动禁止；本提纲不展开动态内存设计。

- module：描述使用／提供哪些接口，并实现命令、事件、任务和内部函数。
- configuration：声明组件并连接接口；完整应用需一个顶层配置。
- interface：组件交互的契约，包含command和event，可双向交互；不是只由上层单向调用的函数列表。

以下是独立的接口定义示例，文件名为Sample.nc：

```nesc
interface Sample {
    command error_t read();
    event void readDone(error_t result, uint16_t value);
}
```

| 组件身份 | 需要实现 | 如何调用另一侧 |
| --- | --- | --- |
| provides Sample | command read | signal Sample.readDone(...) |
| uses Sample | event readDone | call Sample.read() |

口诀：使用者call命令、实现事件；提供者实现命令、signal事件。不能把signal拼成大写关键字，也不能在已经知道操作尚未完成时直接使用结果。

## 连线、别名与通用组件

以下是配置片段，不是单独完整程序：

```nesc
components MainC, AppP, LedsC;
components new TimerMilliC() as TimerA;
AppP.Boot -> MainC.Boot;
AppP.Leds -> LedsC.Leds;
AppP.Timer -> TimerA.Timer;
```

箭头从使用接口指向提供接口。as为别名；generic组件使用new生成实例，两个new TimerMilliC可得到两个独立计时实例。等号连线用于接口导出／等价连接，不把所有场景都随意替换为箭头。uses需有合法服务来源；未被使用的provides接口不表示必然编译错误。

## 任务与异步上下文

以下是模块implementation内部片段：

```nesc
task void processData() {
    /* 执行耗时处理，然后返回。 */
}
/* 在允许提交任务的处理函数中： */
/* post processData(); */
```

基本task声明为`task void name()`，post只是提交，不等于立即调用，任务函数本身不接收普通入口参数。提纲还举带参数任务接口作为扩展模型，不能把它混成所有基本task都能传参。

async标记能从异步上下文使用的命令／事件约束；不是FreeRTOS里的“新建一个线程”。atomic保护中断共享的小段操作，必要时用于取／改共享状态，不包含耗时循环和阻塞。call／signal用于接口函数，普通内部函数按C式直接调用。

## 常见边界

- event不是天然中断；需要结合声明和调用链判断上下文。
- 非抢占task仍能被硬件中断打断，不能据此省略必要同步。
- 模块配置是代码组织，不代表它必须与MCU、传感器、无线芯片一一对应。
- 接口完整性、连接关系在编译时检查；本笔记代码按TinyOS 2.x常用接口风格，具体平台的LED命名和驱动接口可能不同。

来源：复习提纲第25～29页；接口、模块／配置、call／signal列为复习填空，配置与模块完整程序对应往年编程题。
