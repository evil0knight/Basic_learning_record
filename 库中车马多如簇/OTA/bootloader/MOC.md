# Bootloader

[← 返回 OTA MOC](../MOC.md) | [← 返回模块总览](../../MOC.md) | [← 主页](../../../index.md)
[← 返回 OTA 升级](../../../术中自有万钟粟/OTA/MOC.md) |

---

Bootloader 在上电后读取 App 共享标志，根据升级状态决定下载镜像、从外部 Flash 搬运镜像、执行回滚或跳转到 App。片内 Flash 擦写通过弱挂载函数交给具体芯片工程实现，Bootloader 模板本身不绑定芯片 Driver。

![1792315590739](image/MOC/1792315590739.png)

需要注意的是,他需要复制一分ymodem和app区分出来的,用来所有app都损毁的时候兜底下载

 [Boot_Manager.h](./Boot_Manager.h) / [Boot_Manager.c](./Boot_Manager.c)：
  Boot_Manager_State主要负责函数,负责搬运镜像等工作
  把当前的加密文件解密到运行区app,然后重置

- app里的看门狗不通过就回滚
  看门狗通过,app就会写APP_AreaAToAreaB把运行区备份一下
  看门狗和回滚都不通过就进入兜底ymodem下载
  上面的__weak函数是目前缺失的,直接填写就好
- [ota_config.h](../ota_config.h)：
  定义 Bootloader、App、应用标志区和外部 Flash A/B 区地址及容量。

## 启动流程

```text
Boot_Manager_State
  -> 读取 App_RunState
  -> APP_WAIT_UPDATE
       -> 读取外部 Flash A 区镜像
       -> 写入 App 区
       -> 检查 App 向量表
       -> 设置 APP_Check_NewApp
       -> 复位
  -> APP_Check_NewApp
       -> 检查升级结果
       -> 设置 APP_Valid 或执行回滚
       -> 复位
  -> APP_Valid / 默认状态
       -> BootManager_JumpToApp
  -> 标志无效
       -> BootManager_BootDownload
       -> Ymodem_Receive
```

## 底层挂载

- `Flash_erase()`：挂载片内 Flash 擦除实现。
- `Flash_Write()`：挂载片内 Flash 写入实现。
- `Flash_Read()`：挂载片内 Flash 读取实现。
- `boot_system_reset()`：挂载芯片复位接口。
- `boot_jump_to_app()`：挂载向量表、MSP 和复位向量跳转实现。
- `boot_aes_init()`：挂载产品的升级校验环境初始化。
- `extern_flash_read()`：按 A/B 分区绝对地址读取外部 Flash 镜像。
- `Flash_erase()`、`Flash_Write()`、`Flash_Read()`：挂载片内 Flash 的阻塞式擦除、写入和读取。
- `AES`、`MD5`：解密镜像并校验应用数据完整性。

Ymodem 保持现有实现，Bootloader 只调用 `Ymodem_Receive()`，不修改协议模块。

## bootloader原理

### 一、Bootloader 整体架构

先看整个工程的结构。

```text
smartwatchbootloader
│
├── Core
│   ├── Src
│   │   ├── main.c                  程序入口
│   │   └── Flash.c                 STM32内部Flash操作
│   └── Inc
│       └── Flash.h
│
├── Tasks
│   └── Boot_Manager
│       ├── Boot_Manager.c          Bootloader核心逻辑
│       └── Boot_Manager.h          地址、状态、数据结构
│
├── Bsp
│   └── W25Qxx
│       ├── w25qxx_Handler.c        外部Flash管理
│       └── w25qxx_Handler.h
│
└── Middlewares
    └── Ymodem
        └── ymodem.c                串口固件下载
```

这个 Bootloader 使用的是裸机程序，没有使用 FreeRTOS 多线程。

核心逻辑集中在一个文件：

`Boot_Manager.c`

整个执行架构如下：

```text
                   STM32上电/复位
                         │
                         ▼
                       main()
                         │
                         ▼
              BootManager_JumpToApp()
                         │
                 是否可以直接跳转？
                    /
                  可以          不可以
                   │              │
                   ▼              ▼
                运行APP       初始化外设
                                  │
                                  ▼
                         Boot_Manager_State()
                                  │
             ┌────────────┬───────┴────────┬─────────────┐
             │            │                │             │
             ▼            ▼                ▼             ▼
         等待升级      新APP检查        A区备份到B区    异常恢复
             │            │                │             │
             ▼            ▼                ▼             ▼
         A区搬运      B区回滚          保存新备份      串口下载等
             │            │                │
             └────────────┴────────────────┘
                          │
                          ▼
                     修改运行标志
                          │
                          ▼
                       系统复位
```

---

### 二、先搞清楚 Flash 的分区

看 Bootloader 之前，一定要先搞清楚它的存储布局。

否则后面看 A 区、B 区、APP 区，很容易混乱。

核心文件：

`Boot_Manager.h`

```c
#define ApplicationAddress         0x800C000
#define AppFlagAddress             0x8008000
#define BOOT_MANAGER_APP_INFO_ADDR 0x08008000

#define MAXAPP_SIZE                464 * 1024
```

#### 2.1 STM32 内部 Flash

根据这些地址定义，可以整理出下面的分区。

```text
          STM32内部Flash
       ┌──────────────────────────┐
0x08000000                        │
       │                          │
       │       Bootloader         │
       │          32KB            │
       │                          │
       ├──────────────────────────┤
0x08008000                        │
       │       APP信息区          │
       │          16KB            │
       │                          │
       │   升级标志、固件大小等   │
       ├──────────────────────────┤
0x0800C000                        │
       │                          │
       │                          │
       │       APP运行区          │
       │         464KB            │
       │                          │
       │                          │
       └──────────────────────────┘
0x08080000
```

| 分区       | 起始地址       | 分配空间 | 作用             |
| ---------- | -------------- | -------: | ---------------- |
| Bootloader | `0x08000000` |     32KB | 启动、升级、跳转 |
| APP 信息区 | `0x08008000` |     16KB | 保存升级状态     |
| APP 运行区 | `0x0800C000` |    464KB | 运行手表应用程序 |

#### 2.2 外部 W25Q Flash

看这个文件：

`w25qxx_Handler.h` 第52行

```c
#define EXTERN_FlashBstartAddr 0x00080000

#define BLOCKA      0
#define BLOCKB      1

#define BLOCK_SIZE  4096
```

外部 Flash 前面的空间用于固件存储。

```text
            外部W25Q Flash

       ┌──────────────────────────┐
0x000000                          │
       │                          │
       │         A区              │
       │                          │
       │    OTA下载的新固件       │
       │                          │
       ├──────────────────────────┤
0x080000                          │
       │                          │
       │         B区              │
       │                          │
       │    已确认的备份固件      │
       │                          │
       ├──────────────────────────┤
       │                          │
       │       其他存储空间       │
       │                          │
       └──────────────────────────┘
```

所以整个项目中，有三个需要重点关注的固件存储位置。

| 名称       | 位置             | 用途               |
| ---------- | ---------------- | ------------------ |
| APP 运行区 | STM32 内部 Flash | 实际运行的程序     |
| A区        | 外部 Flash       | 等待安装的新固件   |
| B区        | 外部 Flash       | 用于回滚的备份固件 |

假设当前手表运行 V1.0，准备升级 V2.0。

设计上的状态变化如下：

| 阶段                     | 内部 APP 区 | 外部 A 区 | 外部 B 区 |
| ------------------------ | ----------- | --------- | --------- |
| 正常运行                 | V1.0        | V1.0      | V1.0      |
| OTA 下载完成             | V1.0        | V2.0      | V1.0      |
| Bootloader 安装          | V2.0        | V2.0      | V1.0      |
| 新 APP 首次启动确认      | V2.0        | V2.0      | V1.0      |
| 备份完成                 | V2.0        | V2.0      | V2.0      |
| 若首次启动失败并成功回滚 | V1.0        | V2.0      | V1.0      |

注意，这是设计目标。当前源码的 B 区备份函数存在问题，后面会具体分析。

---

### 三、Bootloader 和 APP 怎么通信？

两个程序是独立编译的工程，系统复位后，之前的任务、消息队列等都不存在了。

那么 Bootloader 怎么知道 APP 已经下载好了新固件？

答案就在这个地址：

`0x08008000`

也就是前面提到的 APP 信息区。

#### 3.1 APP 信息结构体

`Boot_Manager.h`

```c
typedef struct
{
    uint32_t u32_App_RunState;
    uint32_t u32_App_RunState_Anti;

    uint32_t u32_App_AreaASize;
    uint32_t u32_App_AreaASize_Anti;

    uint32_t u32_App_AreaBState;
    uint32_t u32_App_AreaBState_Anti;

    uint32_t u32_App_AreaBSize;
    uint32_t u32_App_AreaBSize_Anti;

} st_App_Info_t;
```

一共 32 字节。

| 成员                   | 含义                 |
| ---------------------- | -------------------- |
| `u32_App_RunState`   | APP 当前运行状态     |
| `u32_App_AreaASize`  | A 区固件大小         |
| `u32_App_AreaBState` | B 区是否有效         |
| `u32_App_AreaBSize`  | B 区固件大小         |
| `xxx_Anti`           | 对应数据的按位取反值 |

为什么每个变量都要保存一份取反值？

例如：

```c
AppInfo.u32_App_RunState = 0x11111111;

AppInfo.u32_App_RunState_Anti = 0xEEEEEEEE;
```

读取的时候进行判断：

```c
if (AppInfo.u32_App_RunState ==
    ~AppInfo.u32_App_RunState_Anti)
{
    // 数据通过一致性检查
}
```

这是一个简单的数据一致性检查机制，可以发现部分 Flash 数据损坏问题。

#### 3.2 APP 升级状态枚举

```c
typedef enum
{
    APP_WAIT_UPDATE      = 0x11111111,
    APP_Check_NewApp     = 0x22222222,
    APP_AreaAToAreaB     = 0x33333333,
    APP_Valid            = 0x44444444,
    APP_AreaBState_Valid = 0x55555555,

} en_App_State_t;
```

这几个状态是整个 Bootloader 的灵魂。

| 状态                     | 数值           | 含义                            |
| ------------------------ | -------------- | ------------------------------- |
| `APP_WAIT_UPDATE`      | `0x11111111` | 新固件已下载，等待安装          |
| `APP_Check_NewApp`     | `0x22222222` | 新固件已安装，等待首次启动确认  |
| `APP_AreaAToAreaB`     | `0x33333333` | 新 APP 已执行确认代码，等待备份 |
| `APP_Valid`            | `0x44444444` | APP 有效，可以正常启动          |
| `APP_AreaBState_Valid` | `0x55555555` | B 区备份有效标志                |

最后一个属于 B 区状态字段，前四个属于 APP 运行状态字段。

正常升级的状态变化为：

```text
APP_Valid
    │
    │ OTA下载完成
    ▼
APP_WAIT_UPDATE
    │
    │ Bootloader完成固件安装
    ▼
APP_Check_NewApp
    │
    │ 新APP首次进入main()
    ▼
APP_AreaAToAreaB
    │
    │ Bootloader执行备份
    ▼
APP_Valid
```

---

### 四、Bootloader 从 main() 开始怎么运行

核心文件：

`main.c` 第55行

简化后的代码如下：

```c
int main(void)
{
    BootManager_JumpToApp();

    RCC_ClockSecuritySystemCmd(ENABLE);

    SystemCoreClockUpdate();

    RCC_GetClocksFreq(&RCC_Clocks);

    SysTick_Config(
        RCC_Clocks.HCLK_Frequency / 1000
    );

    Key_IO_Init();

    Led_IO_Init();

    USART1_Init();

    SPI1_Init();

    W25Q64_Init();

    backlight_init();

    app_elog_init();

    app_brightness_set_percent(8);

    Boot_Manager_State();

    while (1)
    {
        if (Key_Scan())
        {
            BootManager_BootDownload();
        }

        Delay(50);
    }
}
```

这里有三个核心函数：

```c
BootManager_JumpToApp();

Boot_Manager_State();

BootManager_BootDownload();
```

分别负责：

| 函数                           | 职责                       |
| ------------------------------ | -------------------------- |
| `BootManager_JumpToApp()`    | 判断是否可以直接跳转 APP   |
| `Boot_Manager_State()`       | 处理升级、备份、回滚状态机 |
| `BootManager_BootDownload()` | 通过串口重新下载固件       |

你会发现，作者把 APP 跳转放在了外设初始化之前。

```c
BootManager_JumpToApp();
```

这样正常开机时，如果 APP 有效，就可以直接进入 APP，无须执行后面的串口、SPI、外部 Flash 等初始化。

---

### 五、第一个核心函数 BootManager_JumpToApp()

`Boot_Manager.c` 第138行

```c
void BootManager_JumpToApp(void)
```

这个函数里面有两条跳转路径。

```text
BootManager_JumpToApp()
          │
          ▼
读取APP信息区
          │
          ▼
g_JumpInit == 0x55AA55AA？
       /
      是              否
      │               │
      ▼               ▼
  新APP试运行      判断APP_Valid
      │               │
  启动看门狗          │
      │               │
      └───────┬───────┘
              ▼
          检查栈顶地址
              │
              ▼
           跳转APP
```

#### 5.1 一个特殊的全局变量 g_JumpInit

文件开头有这么一个定义：

```c
uint32_t g_JumpInit
    __attribute__((at(0x2001FFF0)));
```

它被放在固定的 SRAM 地址：

`0x2001FFF0`

作者希望通过这个固定 RAM 地址，在软件复位前后传递一个临时标志。

```c
g_JumpInit = 0x55AA55AA;

NVIC_SystemReset();
```

复位后，Bootloader 再检查：

```c
if (0x55AA55AA == g_JumpInit)
```

这个标志有一个非常重要的作用：

允许刚刚安装的新 APP 获得一次试运行机会。

它与内部 Flash 保存的 `APP_Check_NewApp` 状态配合使用。

| 变量             | 存储位置      | 用途                    |
| ---------------- | ------------- | ----------------------- |
| `App_RunState` | 内部 Flash    | 持久化保存升级状态      |
| `g_JumpInit`   | SRAM 固定地址 | 临时允许新 APP 启动一次 |

这里依赖软件复位后该 SRAM 内容仍存在，并且启动代码没有将它清零。固定地址声明本身无法完全保证这一点，需要结合链接配置和实际运行验证。

#### 5.2 新 APP 首次跳转

```c
if (0x55AA55AA == g_JumpInit)
{
    g_JumpInit = 0xFFFFFFFF;

    IWDG_Init(IWDG_Prescaler_64, 3000);

    ...
}
```

先清除跳转标志，再开启独立看门狗。

为什么要先清除？

因为这次试运行机会只能使用一次。

假设新固件有问题，跳过去之后程序卡死：

```text
Bootloader
    │
    ├── 清除g_JumpInit
    ├── 启动看门狗
    └── 跳转新APP
             │
             ▼
          APP卡死
             │
             ▼
          看门狗复位
             │
             ▼
          Bootloader
             │
             ├── g_JumpInit已经被清除
             ├── APP状态仍是APP_Check_NewApp
             │
             └── 执行回滚
```

这就是作者设计的一次试运行机制。

#### 5.3 正常 APP 跳转

如果没有特殊跳转标志，就进入第二个分支。

```c
else if (
    (ReadAppFlagValue(
        App_RunState,
        &app_flagvalue
    ) == 0)
    &&
    (app_flagvalue == APP_Valid)
)
```

只有 APP 状态有效，才走正常启动流程。

#### 5.4 具体如何跳转到 APP？

这部分是学习 STM32 Bootloader 必须理解的代码。

首先读取 APP 的栈顶地址：

```c
stack_top_address =
    (*(__IO uint32_t *)ApplicationAddress);
```

其中：

```c
ApplicationAddress = 0x0800C000
```

STM32 Cortex-M 的程序向量表开头为：

```text
地址              存储内容

0x0800C000      APP初始MSP栈顶地址
0x0800C004      APP Reset_Handler地址
0x0800C008      NMI_Handler地址
0x0800C00C      HardFault_Handler地址
     ...
```

##### 第一步，检查栈顶地址

```c
if ((stack_top_address & 0x2FFE0000U)
    == 0x20000000U)
```

用于粗略判断栈顶地址是否落在预期的 SRAM 地址范围内。

##### 第二步，关闭中断

```c
__disable_irq();
```

##### 第三步，重定位中断向量表

```c
NVIC_SetVectorTable(
    NVIC_VectTab_FLASH,
    0xC000U
);
```

将中断向量表定位到：

```text
0x08000000 + 0xC000
= 0x0800C000
```

##### 第四步，复位时钟配置

```c
RCC_DeInit();
```

##### 第五步，读取 APP 的复位入口

```c
local_jump_address =
    *(__IO uint32_t *)(ApplicationAddress + 4U);
```

实际读取：

`0x0800C004`

##### 第六步，设置主栈指针

```c
__set_MSP(
    *(__IO uint32_t *)ApplicationAddress
);
```

##### 第七步，通过函数指针跳转

```c
jump_to_application =
    (pFunction)local_jump_address;

jump_to_application();
```

整个过程为：

```text
Bootloader
    │
    ├── 读取APP栈顶地址
    ├── 检查栈顶地址
    ├── 关闭中断
    ├── 重定位向量表
    ├── 恢复时钟配置
    ├── 读取APP复位入口
    ├── 设置MSP
    │
    └── 跳转APP的Reset_Handler
              │
              ├── 启动文件初始化
              ├── C运行环境初始化
              └── APP main()
```

注意，Bootloader 跳转的是 APP 的 `Reset_Handler`，之后才会进入 APP 的 `main()`。

---

### 六、第二个核心函数 Boot_Manager_State()

假设现在 OTA 已经下载完成。

APP 之前执行了：

```c
set_app_flag_value(
    App_AreaASize,
    appDataLength
);

set_app_flag_value(
    App_RunState,
    APP_WAIT_UPDATE
);

SoftReset();
```

复位后：

```text
Bootloader main()
    │
    └── BootManager_JumpToApp()
              │
              ├── 没有特殊跳转标志
              ├── 当前状态是APP_WAIT_UPDATE
              └── 返回
    │
    ├── 初始化串口
    ├── 初始化SPI
    ├── 初始化W25Q
    │
    └── Boot_Manager_State()
```

核心源码：

`Boot_Manager.c` 第590行

```c
void Boot_Manager_State(void)
{
    uint32_t t_u32_App_RunState = 0;

    ReadAppFlagValue(
        App_RunState,
        &t_u32_App_RunState
    );

    if (InitAESKeyAndIV() != 0)
    {
        return;
    }

    switch (t_u32_App_RunState)
    {
        case APP_WAIT_UPDATE:
            ...
            break;

        case APP_Check_NewApp:
            ...
            break;

        case APP_AreaAToAreaB:
            ...
            break;

        case APP_Valid:

        default:
            ...
            break;
    }
}
```

这个函数就是 Bootloader 的状态机。

### 七、状态一 APP_WAIT_UPDATE，安装新固件

`Boot_Manager.c` 第606行

```c
case APP_WAIT_UPDATE:

    if (1 == Boot_Manager_AppWaitUpdate())
    {
        if (1 == Boot_Manager_Rollback_Backup_Area())
        {
            SetAppFlagValue(App_RunState, 0);
            SetAppFlagValue(App_AreaBSize, 0);
            SetAppFlagValue(App_AreaBState, 0);
            SetAppFlagValue(App_AreaASize, 0);

            NVIC_SystemReset();
        }

        return;
    }
    else
    {
        SetAppFlagValue(
            App_RunState,
            APP_Check_NewApp
        );

        g_JumpInit = 0x55AA55AA;

        NVIC_SystemReset();
    }

    break;
```

这里实际调用了：

```c
Boot_Manager_AppWaitUpdate();
```

进入这个函数。

#### 7.1 Boot_Manager_AppWaitUpdate()

`Boot_Manager.c` 第522行

核心流程为：

```text
Boot_Manager_AppWaitUpdate()
    │
    ├── ReadAppFlagValue(App_AreaASize)
    │        读取A区固件大小
    │
    ├── SetBlockParmeter(BLOCKA, size)
    │        配置A区读取参数
    │
    ├── BootManager_BackToApp(BLOCKA)
    │        从A区安装固件
    │
    └── CheckAppValid(size)
             检查APP有效性
```

注意这里的返回值约定：

```text
0 = 成功
1 = 失败
```

#### 7.2 SetBlockParmeter()

`w25qxx_Handler.c` 第46行

```c
SetBlockParmeter(BLOCKA, t_u32_tmp_size);
```

这个函数根据固件大小配置外部 Flash 的读取参数。

例如固件大小为 100KB：

```text
100 × 1024 = 102400字节

102400 / 4096 = 25个扇区
```

这样后续 `W25Q64_ReadData()` 就知道需要读取多少数据。

---

### 八、整个 Bootloader 最核心的函数 BootManager_BackToApp()

`Boot_Manager.c` 第268行

```c
int8_t BootManager_BackToApp(
    uint8_t u8_block_index
)
```

这个函数既用于升级，也用于回滚。

```c
BootManager_BackToApp(BLOCKA);
```

表示从 A 区安装新固件。

```c
BootManager_BackToApp(BLOCKB);
```

表示从 B 区恢复备份固件。

```text
外部Flash A区 ─────┐
                   │
                   ├── BootManager_BackToApp()
                   │              │
外部Flash B区 ─────┘              │
                                  ▼
                         STM32内部APP区
                           0x0800C000
```

这个函数包含了整个固件解密、搬运以及完整性检查流程。

#### 8.1 第一步，读取外部 Flash 数据

```c
W25Q64_ReadData(
    u8_block_index,
    read_buffer,
    &read_memory_size
);
```

其中：

```c
uint8_t read_buffer[4096];
```

每次最多读取 4096 字节到 RAM。

```text
外部Flash
    │
    │ SPI读取
    ▼
read_buffer[4096]
```

底层读取函数：

`w25qxx_Handler.c` 第226行

#### 8.2 第二步，解析固件头

```c
memcpy(temp_block, read_buffer, 16);

Aes_IV_key256bit_Decode(
    aes_iv,
    temp_block,
    aes_key
);
```

先取前 16 个字节进行解密。

然后读取长度：

```c
app_size =
    (temp_block[15] << 24)
    + (temp_block[14] << 16)
    + (temp_block[13] << 8)
    + temp_block[12];
```

从当前接收端解析逻辑来看，固件解密后的结构如下：

```text
┌──────────────────────────────┐
│          文件头              │
│          16字节              │
│                              │
│ 最后4字节保存app_size        │
├──────────────────────────────┤
│                              │
│          APP程序             │
│                              │
│       实际可执行固件         │
│                              │
├──────────────────────────────┤
│          MD5值               │
│          16字节              │
├──────────────────────────────┤
│      可能存在的对齐填充      │
└──────────────────────────────┘
```

代码中计算实际 APP 数据长度：

```c
uint32_t app_data_size = app_size - 16;
```

这里减去的是末尾的 16 字节 MD5。

此时文件头已经单独读取。

因此需要区分三个大小：

| 变量              | 含义                                     |
| ----------------- | ---------------------------------------- |
| `App_AreaASize` | OTA 下载的整个固件包大小                 |
| `app_size`      | 从解密头中解析出的 APP 数据和 MD5 总长度 |
| `app_data_size` | 实际需要写入 STM32 内部 Flash 的程序长度 |

#### 8.3 第三步，擦除内部 APP 区域

```c
uint8_t flash_erase_state =
    Flash_erase(
        ApplicationAddress,
        app_size - 16
    );
```

也就是从：

`0x0800C000`

开始擦除新程序所需的内部 Flash 扇区。

对应源码：

`Flash.c`

此时内部旧 APP 开始被覆盖，升级失败后的恢复就依赖外部 B 区的备份固件。

#### 8.4 第四步，每16字节解密一次

```c
for (read_time = 0;
     read_time < read_data_count;
     read_time++)
{
    if (read_memory_index == read_memory_size)
    {
        W25Q64_ReadData(
            u8_block_index,
            read_buffer,
            &read_memory_size
        );

        read_memory_index = 0;
    }

    memcpy(
        temp_block,
        read_buffer + read_memory_index,
        16
    );

    read_memory_index += 16;

    Aes_IV_key256bit_Decode(
        aes_iv,
        temp_block,
        aes_key
    );

    ...
}
```

这里有三种不同的数据处理粒度。

| 操作                  | 每次处理大小 |
| --------------------- | -----------: |
| 外部 Flash 读取       | 最多4096字节 |
| AES 解密              |       16字节 |
| STM32 内部 Flash 编程 |        4字节 |

可以理解为：

```text
          外部Flash
              │
              │ 每次最多读取4096B
              ▼
       read_buffer[4096]
              │
              │ 每次取出16B
              ▼
        temp_block[16]
              │
              ▼
           AES解密
              │
       ┌──────┴──────┐
       │             │
       ▼             ▼
    MD5计算      Flash编程
                     │
                     │ 每次4B
                     ▼
               内部APP运行区
```

#### 8.5 第五步，计算 MD5

首先初始化：

```c
MD5Init(&md5_ctx);
```

每次解密出真正的 APP 数据后：

```c
MD5Update(
    &md5_ctx,
    temp_block,
    feed_len
);
```

最后：

```c
MD5Final(
    &md5_ctx,
    g_computed_md5
);
```

读取固件附带的 MD5，进行比较：

```c
if (memcmp(
        g_computed_md5,
        expected_md5,
        16
    ) != 0)
{
    return 1;
}
```

这个操作用于检查解密后的 APP 数据完整性。

需要注意，当前代码计算的是解密后 RAM 中的数据摘要，并没有在写入后重新读取整个内部 Flash 计算摘要。

#### 8.6 第六步，写入 STM32 内部 Flash

写入起始地址：

```c
uint32_t app_run_flash_destination =
    APP_START_ADDRESS;
```

也就是：

`0x0800C000`

写入操作：

```c
FLASH_Status status =
    FLASH_ProgramWord(
        app_run_flash_destination,
        word_data
    );
```

每次写完：

```c
app_run_flash_destination += 4;
```

因此内部 Flash 写入顺序为：

```text
0x0800C000    第一个32位数据
0x0800C004    第二个32位数据
0x0800C008    第三个32位数据
0x0800C00C    第四个32位数据
...
```

整个函数的完整调用流程可以归纳为：

```text
BootManager_BackToApp(BLOCKA)
    │
    ├── W25Q64_ReadData()
    │
    ├── 解密文件头
    │
    ├── 解析APP长度
    │
    ├── 检查APP长度
    │
    ├── MD5Init()
    │
    ├── Flash_erase()
    │
    ├── for循环
    │     │
    │     ├── 缓冲区用完则继续读取W25Q
    │     ├── 取出16字节
    │     ├── AES解密
    │     ├── MD5Update()
    │     ├── 提取文件尾部MD5
    │     ├── FLASH_Unlock()
    │     ├── FLASH_ProgramWord()
    │     └── FLASH_Lock()
    │
    ├── MD5Final()
    │
    ├── memcmp()
    │
    └── 返回成功或失败
```

---

### 九、固件安装完之后，怎么进入新 APP？

安装完成之后回到：

```c
Boot_Manager_AppWaitUpdate();
```

继续执行：

```c
CheckAppValid(t_u32_tmp_size);
```

`Boot_Manager.c` 第214行

这里检查文件大小和 APP 栈顶地址。

通过之后回到 `Boot_Manager_State()`：

```c
SetAppFlagValue(
    App_RunState,
    APP_Check_NewApp
);

g_JumpInit = 0x55AA55AA;

NVIC_SystemReset();
```

注意，现在同时设置了两个标志。

内部Flash：

```c
App_RunState = APP_Check_NewApp
```

SRAM：

```c
g_JumpInit = 0x55AA55AA
```

然后系统复位。

再次进入 Bootloader：

```text
main()
    │
    └── BootManager_JumpToApp()
              │
              ├── 检测到0x55AA55AA
              ├── 清除g_JumpInit
              ├── 开启独立看门狗
              ├── 设置向量表
              ├── 设置MSP
              │
              └── 跳转新APP
```

到这里，新 APP 获得第一次运行机会。

---

### 十、新 APP 如何告诉 Bootloader 自己启动成功了？

这里需要回到前面的手表 APP 工程。

非常关键的代码在：

APP `main.c` 第90行

```c
int main(void)
{
    memcpy(
        &AppInfo,
        (uint8_t *)BOOT_MANAGER_APP_INFO_ADDR,
        sizeof(st_App_Info_t)
    );

    if (AppInfo.u32_App_RunState == APP_Check_NewApp)
    {
        AppInfo.u32_App_RunState =
            APP_AreaAToAreaB;

        set_app_flag_value(
            App_RunState,
            APP_AreaAToAreaB
        );

        SoftReset();
    }

    HAL_Init();

    ...
}
```

你会发现，这段代码甚至放在了 `HAL_Init()` 前面。

新 APP 进入 `main()` 后立即检查：

`APP_Check_NewApp`

如果发现自己是刚刚升级的新固件，就把状态修改为：

`APP_AreaAToAreaB`

然后再次软件复位。

```text
新APP首次运行
      │
      ▼
    main()
      │
      ▼
读取APP状态
      │
      ▼
APP_Check_NewApp？
      │ 是
      ▼
修改为APP_AreaAToAreaB
      │
      ▼
   SoftReset()
      │
      ▼
重新进入Bootloader
```

这个项目中，APP 首次运行确认的条件比较简单，只要能运行到 `main()` 中的这段代码即可。

此时还没有完成外设初始化、FreeRTOS 调度器启动、传感器初始化等操作。

所以它能确认新固件进入了 `main()`，无法证明整个应用已经正常运行。

---

### 十一、状态二 APP_AreaAToAreaB，备份新固件

重新复位之后：

```text
Flash中的状态 = APP_AreaAToAreaB
g_JumpInit    = 已被清除
```

因此不会直接跳转 APP，而是重新进入：

```c
Boot_Manager_State();
```

执行：

`Boot_Manager.c` 第652行

```c
case APP_AreaAToAreaB:

    if (0 == Boot_Manager_AareaToBarea())
    {
        SetAppFlagValue(
            App_AreaBState,
            APP_AreaBState_Valid
        );

        SetAppFlagValue(
            App_RunState,
            APP_Valid
        );

        NVIC_SystemReset();
    }
    else
    {
        SetAppFlagValue(
            App_AreaBState,
            0
        );
    }

    break;
```

核心函数：

```c
Boot_Manager_AareaToBarea();
```

`Boot_Manager.c` 第482行

作者希望执行的流程是：

```text
外部Flash A区
      │
      │ W25Q64_ReadData(BLOCKA)
      ▼
  au8_test[4096]
      │
      │ W25Q64_WriteData(BLOCKB)
      ▼
外部Flash B区
```

完成之后：

```c
SetAppFlagValue(
    App_AreaBSize,
    fil_size
);
```

接着：

```c
App_AreaBState = APP_AreaBState_Valid;

App_RunState = APP_Valid;
```

再次复位，之后就可以正常进入 APP。

不过这里存在一个比较严重的源码问题，后面单独分析。

---

### 十二、状态三 APP_Check_NewApp，升级失败回滚

假设升级的新固件有问题，连 APP 的 `main()` 都无法正常进入。

那么就会发生：

```text
Bootloader安装新固件
       │
       ▼
设置APP_Check_NewApp
       │
       ▼
设置g_JumpInit
       │
       ▼
系统复位
       │
       ▼
清除g_JumpInit
       │
       ▼
启动看门狗
       │
       ▼
跳转新APP
       │
       ▼
新APP运行异常
       │
       ▼
看门狗复位
```

此时两个标志为：

```c
App_RunState = APP_Check_NewApp

g_JumpInit   = 0xFFFFFFFF
```

Bootloader 没有特殊跳转标志，也不是正常 APP 状态。

因此进入：

`Boot_Manager.c` 第632行

```c
case APP_Check_NewApp:

    if (1 == Boot_Manager_Rollback_Backup_Area())
    {
        SetAppFlagValue(App_RunState, 0);

        SetAppFlagValue(App_AreaBSize, 0);

        SetAppFlagValue(App_AreaBState, 0);

        SetAppFlagValue(App_AreaASize, 0);

        NVIC_SystemReset();
    }
    else
    {
        SetAppFlagValue(
            App_RunState,
            APP_Valid
        );

        NVIC_SystemReset();
    }

    break;
```

进入回滚函数：

#### Boot_Manager_Rollback_Backup_Area()

`Boot_Manager.c` 第566行

其主要调用流程如下：

```text
Boot_Manager_Rollback_Backup_Area()
    │
    ├── ReadAppFlagValue(App_AreaBSize)
    │
    ├── SetBlockParmeter(BLOCKB, size)
    │
    └── BootManager_BackToApp(BLOCKB)
              │
              ├── 读取B区固件
              ├── 解密
              ├── 擦除内部APP
              ├── 写入备份固件
              └── MD5校验
```

你会发现，正常升级和回滚使用的是同一个函数。

```c
BootManager_BackToApp(BLOCKA);  // 安装新固件

BootManager_BackToApp(BLOCKB);  // 恢复备份固件
```

唯一区别是读取的外部 Flash 区域不同。

这是整个工程中一个比较好的代码复用设计。

---

### 十三、如果 APP 和备份都坏了怎么办？

这个工程还提供了 Bootloader 独立串口下载功能。

回到 `main()`：

```c
while (1)
{
    if (Key_Scan())
    {
        BootManager_BootDownload();
    }

    Delay(50);
}
```

当 Bootloader 没有成功跳转 APP，状态处理函数返回后，就会进入这个循环。

按键触发：

`Boot_Manager.c` 第441行

```c
void BootManager_BootDownload(void)
{
    fil_size = Ymodem_Receive(au8_test);

    if ((0 == BootManager_BackToApp(BLOCKA))
        && (fil_size > 0))
    {
        if (0 == CheckAppValid(fil_size))
        {
            ...

            SetAppFlagValue(
                App_RunState,
                APP_Check_NewApp
            );

            g_JumpInit = 0x55AA55AA;

            NVIC_SystemReset();
        }
    }
}
```

其调用流程为：

```text
按键
  │
  ▼
BootManager_BootDownload()
  │
  ├── Ymodem_Receive()
  │      │
  │      ├── 串口接收固件
  │      ├── W25Q64_WriteData(BLOCKA)
  │      └── W25Q64_WriteData_End(BLOCKA)
  │
  ├── BootManager_BackToApp(BLOCKA)
  │      │
  │      ├── 解密
  │      ├── 搬运到内部Flash
  │      └── MD5校验
  │
  ├── CheckAppValid()
  │
  ├── 设置升级状态
  │
  └── NVIC_SystemReset()
```

所以这个项目实际上有两套固件下载入口。

| 对比项     | APP 端 OTA            | Bootloader 串口下载 |
| ---------- | --------------------- | ------------------- |
| 运行环境   | FreeRTOS              | 裸机                |
| 触发方式   | 升级命令、UI确认      | 按键或异常恢复分支  |
| 传输协议   | Ymodem                | Ymodem              |
| 下载目标   | 外部 Flash A区        | 外部 Flash A区      |
| Flash 操作 | 多线程管理            | 直接调用驱动        |
| 固件安装   | 复位后交给 Bootloader | Bootloader 直接安装 |
| 主要用途   | 正常版本升级          | 首次烧录、异常恢复  |

---

### 十四、把 OTA 和 Bootloader 完整串起来

这是整个项目最重要的流程图。

<!-- This Mermaid diagram exceeds the terminal renderer's size limits. -->

```mermaid
flowchart TD
    A[旧APP正常运行] --> B[OTA_task接收固件]
    B --> C[DwAppData_task拼包]
    C --> D[Flash线程写入A区]
    D --> E[设置APP_WAIT_UPDATE]
    E --> F[第一次复位]

    F --> G[Bootloader main]
    G --> H[Boot_Manager_State]
    H --> I[Boot_Manager_AppWaitUpdate]
    I --> J[BootManager_BackToApp BLOCKA]
    J --> K[AES解密并写入内部Flash]
    K --> L{校验是否成功}

    L -->|失败| M[尝试B区回滚]
    L -->|成功| N[设置APP_Check_NewApp]
    N --> O[设置g_JumpInit]
    O --> P[第二次复位]

    P --> Q[BootManager_JumpToApp]
    Q --> R[清除临时标志并启动看门狗]
    R --> S[跳转新APP]
    S --> T{新APP进入确认代码}

    T -->|失败并复位| U[Bootloader检测APP_Check_NewApp]
    U --> V[Boot_Manager_Rollback_Backup_Area]
    V --> W[从B区恢复旧APP]

    T -->|成功| X[设置APP_AreaAToAreaB]
    X --> Y[第三次复位]

    Y --> Z[Boot_Manager_AareaToBarea]
    Z --> AA[尝试将A区备份到B区]
    AA --> AB[设置APP_Valid]
    AB --> AC[第四次复位]

    AC --> AD[正常跳转新APP]
```

你可以看到，按照当前代码的正常成功分支，一次完整升级需要经历四次软件复位。

| 复位次数 | 在哪里复位 | 复位目的                       |
| -------- | ---------- | ------------------------------ |
| 第一次   | 旧 APP     | 通知 Bootloader 安装固件       |
| 第二次   | Bootloader | 允许新 APP 首次试运行          |
| 第三次   | 新 APP     | 通知 Bootloader 首次启动已确认 |
| 第四次   | Bootloader | 备份流程结束，正式进入新 APP   |

---

### 十五、这个 Bootloader 中存在的几个问题

我在跟踪源码时发现了一些比较重要的问题。如果你后面打算参考这个工程自己写 Bootloader，建议重点注意。

#### 15.1 A区备份到B区只复制了一次

这是我认为当前最严重的问题。

`Boot_Manager.c` 第493行

原始代码：

```c
do
{
    ret = W25Q64_ReadData(
        BLOCKA,
        (uint8_t *)&au8_test,
        &tmp_buffer
    );

    if (0 == ret)
    {
        W25Q64_WriteData(
            BLOCKB,
            (uint8_t *)&au8_test,
            tmp_buffer
        );

        break;
    }
    else if (1 == ret)
    {
        break;
    }
    else
    {
        return 1;
    }

} while (1);
```

注意这个位置：

```c
W25Q64_WriteData(...);

break;

W25Q64_ReadData() 每次最多读取 4096 字节。
```

第一次读取成功之后就直接 break 了。

假设固件有 100KB：

```text
A区                         B区

第1个4KB  ───────────────►  第1个4KB

第2个4KB                    未复制
第3个4KB                    未复制
第4个4KB                    未复制
...
第25个4KB                   未复制
```

另外，它也没有调用：

```c
W25Q64_WriteData_End(BLOCKB);
```

处理最后不足 4KB 的数据。

更严重的是，函数后面仍然执行：

```c
SetAppFlagValue(App_AreaBSize, fil_size);

return 0;
```

上层还会将 B 区标记为有效。

这意味着当前工程的 B 区虽然可能显示有效，实际上却没有完整备份固件。发生回滚时，很可能恢复失败。

---

#### 15.2 固件大小判断条件存在问题

在 `Boot_Manager_AppWaitUpdate()` 中：

```c
if (1 == ReadAppFlagValue(
        App_AreaASize,
        &t_u32_tmp_size
    )
    &&
    (t_u32_tmp_size > MAXAPP_SIZE))
{
    return ret;
}
```

这里使用了：

```c
&&
```

意味着读取失败，并且长度超出限制，才进入错误处理。

按照此处的检查目的，应该分别拒绝读取失败和长度非法的情况。同时需要区分固件包长度限制与实际 APP 运行区长度限制。

回滚函数中也有类似问题。

#### 15.3 安装失败后的回滚成功路径没有闭环

在 `APP_WAIT_UPDATE` 分支中：

```c
if (1 == Boot_Manager_AppWaitUpdate())
{
    if (1 == Boot_Manager_Rollback_Backup_Area())
    {
        ...
        NVIC_SystemReset();
    }

    return;
}
```

如果安装失败，但回滚成功，就直接 return。

这里没有执行：

```c
SetAppFlagValue(App_RunState, APP_Valid);

NVIC_SystemReset();
```

程序会返回 Bootloader 的按键等待循环，升级状态也没有正常恢复。

而另一个 `APP_Check_NewApp` 分支中，回滚成功则有正确的状态修改和复位操作。

#### 15.4 默认分支的B区有效性判断疑似写反

`Boot_Manager.c` 第677行

```c
if ((1 == ReadAppFlagValue(
        App_AreaBState,
        &t_u32_App_AreaBState
    ))
    ||
    (t_u32_App_AreaBState == APP_AreaBState_Valid))
{
    BootManager_BootDownload();
}
```

当前逻辑中，B 区标记为有效时，反而进入串口下载流程。

这与附近注释描述的恢复意图相反。

#### 15.5 新 APP 确认成功的时间太早

新 APP 在：

```c
HAL_Init();
```

之前就确认升级成功。

假设新固件能够进入 `main()`，但是后面：

- 时钟初始化失败
- 外设初始化异常
- FreeRTOS 启动失败
- LVGL 初始化卡死

当前的确认机制无法覆盖这些问题。

更完善的做法是让 APP 完成关键初始化，并稳定运行一段时间后，再确认新版本有效。
