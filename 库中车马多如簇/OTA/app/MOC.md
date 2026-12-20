# OTA App 服务

[← 返回 OTA MOC](../MOC.md) | [← 返回模块总览](../../MOC.md) | [← 主页](../../../index.md)
[← 返回 OTA 升级](../../../术中自有万钟粟/OTA/MOC.md) |

---

OTA App 部分负责设备运行期间的镜像下载、外部 Flash 缓存和升级标志管理。它只提供服务模板，片内 Flash、外部 Flash 和复位动作通过弱函数或 Flash Service 挂载到具体工程。

## 关键文件

- [service_ota_manager.h](./service_ota_manager.h) / [service_ota_manager.c](./service_ota_manager.c)：
  上面的片内flash操作可以直接看[bsp_chipflash_driver.c](..\..\Flash\bsp_storage\driver\STM32F411\bsp_chipflash_driver.c),[bsp_chipflash_driver.h](..\..\Flash\bsp_storage\driver\STM32F411\bsp_chipflash_driver.h)
  ota_wait_download_request(void)这个函数需要写一下,用来等待和同意升级申请
  set_app_flag_value这个函数写当前进度还有app大小到flash里和bootloader隔空对话
  read_app_flag_value这个函数bootloader会用到,用来读当前步骤和app信息
- [ota_flash_handler.h](./ota_flash_handler/ota_flash_handler.h) / [ota_flash_handler.c](./ota_flash_handler/ota_flash_handler.c)：
  这里对flash再次进行了一次封装,然后写flash从这里先到ram缓存,然后再到flash里
  所以这里可以引入abbuffer,缓存池等的缓存方式
- [ota_config.h](../ota_config.h)：
  OTA 镜像容量和外部 Flash A/B 区地址配置，供服务和 Bootloader 共用。

## OTA部分思路(不包括bootloader)

### 一、先看整体架构

```text
                  上位机发送固件
                        │
                        ▼
                USART1 + DMA
                        │
               串口空闲接收回调
                        │
                 YmodemRec_Queue
                        │
                        ▼
        ┌────────────────────────────┐
        │       OTA_task             │
        │    ota_task_runnable       │
        │                            │
        │  1. 等待升级请求           │
        │  2. 等待用户确认           │
        │  3. Ymodem协议解析         │
        │  4. A/B双缓冲接收          │
        │  5. 回复ACK                │
        └─────────────┬──────────────┘
                      │
              AppDataBuffer_Queue
                  传递数据指针
                      │
                      ▼
        ┌────────────────────────────┐
        │     DwAppData_task         │
        │ download_app_data_task_    │
        │ runnable                   │
        │                            │
        │  1. 接收固件数据指针        │
        │  2. 拼接4KB数据             │
        │  3. 更新下载进度            │
        │  4. 请求写入Flash           │
        └─────────────┬──────────────┘
                      │
                 EVENT_OTA
                    事件组
                      │
                      ▼
        ┌────────────────────────────┐
        │      ExtFlashTask          │
        │    storage_manager_task    │
        │                            │
        │  1. 统一管理Flash访问      │
        │  2. 区分OTA、LVGL请求      │
        │  3. 调用底层驱动           │
        └─────────────┬──────────────┘
                      │
                Flash事件队列
                      │
                      ▼
        ┌────────────────────────────┐
        │       ExtFlashDrv          │
        │    flash_handler_thread    │
        │                            │
        │  1. 擦除Flash              │
        │  2. 写入Flash              │
        │  3. 执行完成回调           │
        └─────────────┬──────────────┘
                      │
                      ▼
                    W25Q
```

### 二、这几个线程是在哪里创建的

先看这个文件：

`user_task_reso_config.c` 第86行

这里配置了整个系统的任务表。

抽取出 OTA 相关的部分：

```c
{"ExtFlashTask",
 storage_manager_task,
 CFG_TASK_EXTFLASH_STACK_SIZE,
 PRI_SOFT_REALTIME + 1,
 NULL, NULL},

{"ExtFlashDrv",
 flash_handler_thread,
 CFG_TASK_EXTFLASH_DRV_STACK_SIZE,
 PRI_HARD_REALTIME + 1,
 NULL, &flash_handler_all_input_arg},

{"OTA_task",
 ota_task_runnable,
 CFG_TASK_OTA_STACK_SIZE,
 PRI_SOFT_REALTIME + 2,
 NULL, NULL},

{"DwAppData_task",
 download_app_data_task_runnable,
 CFG_TASK_DOWNLOAD_APP_STACK_SIZE,
 PRI_SOFT_REALTIME + 3,
 NULL, NULL},
```

根据工程里的 FreeRTOS 配置和优先级宏，整理如下。

| 线程名称           | 入口函数                              | 优先级 | 主要职责                 |
| ------------------ | ------------------------------------- | -----: | ------------------------ |
| ExtFlashDrv        | `flash_handler_thread()`            |     52 | 操作 Flash 硬件          |
| `DwAppData_task` | `download_app_data_task_runnable()` |     49 | 接收数据、拼包、请求写入 |
| `OTA_task`       | `ota_task_runnable()`               |     48 | OTA 状态机、Ymodem 接收  |
| ExtFlashTask       | `storage_manager_task()`            |     47 | Flash 访问管理           |

这里的优先级安排很关键，尤其是：

`DwAppData_task` 的优先级高于 `OTA_task`。

后面你就能看到为什么要这么设计。

整个任务创建流程为：

```text
MX_FREERTOS_Init()
    │
    └── UserAppTask_Init()
            │
            └── userTaskInitFunction()
                    │
                    ├── user_os_resources_init()
                    │     ├── 创建消息队列
                    │     ├── 创建互斥锁
                    │     └── 创建信号量
                    │
                    ├── 创建Flash事件组
                    │
                    └── for循环遍历任务配置表
                            │
                            └── osal_task_create()
                                    │
                                    └── xTaskCreate()
```

对应源码：`user_init.c` 第135行

这几个线程在系统启动时就已经创建好了，平时大部分时间处于阻塞等待状态。

---

### 三、线程之间使用了哪些通信机制

建议你先记住下面这张表，后面看函数调用就很容易理解了。

| 通信对象                 | 类型         | 用途                                |
| ------------------------ | ------------ | ----------------------------------- |
| `YmodemRec_Queue`      | 消息队列     | 串口中断通知 OTA 线程接收长度       |
| `AppDataBuffer_Queue`  | 消息队列     | OTA 线程向数据处理线程传递数据指针  |
| `ExtFlashState_Mutex`  | 互斥锁       | 协调 OTA 接收和数据处理             |
| `Flash_Mutex`          | 互斥锁       | 保护多个业务对 Flash 的访问         |
| `EVENT_OTA`            | 事件组标志位 | 通知 Flash 管理线程执行 OTA 写入    |
| `EXT_FLASH_EVENT_DONE` | 事件组标志位 | 通知请求方 Flash 操作完成           |
| ExtFlashSema             | 二值信号量   | 底层驱动通知 Flash 管理线程操作完成 |
| Flash 内部事件队列       | 消息队列     | Flash 管理线程向驱动线程提交操作    |

其中两个 OTA 消息队列的定义如下。

`user_task_reso_config.c` 第58行

```c
{"YmodemRecQueue", 5, sizeof(uint16_t), NULL},

{"AppDataBuffer",  2, sizeof(uint8_t *), NULL},
```

注意第二个队列：

```c
sizeof(uint8_t *)
```

它传递的是数据的地址，一次只传递一个指针。

即使一包固件有 1024 字节，也不需要把这 1024 字节全部复制进 FreeRTOS 消息队列。

---

### 四、第一个线程 OTA_task 是怎么运行的

核心文件：

`service_ota_manager.c` 第360行

入口函数：

```c
void ota_task_runnable(void *argument)
```

这个线程本质上是一个状态机。

```text
     WaitReqDownload
       等待下载请求
             │
             │ 收到升级命令，用户同意
             ▼
        OtaDownload
         下载固件
             │
             │ 下载成功
             ▼
       WaitReqUpdate
       等待确认升级
             │
             │ 用户同意
             ▼
          OtaEnd
          软件复位
             │
             ▼
         Bootloader
```

#### 4.1 等待上位机发送升级命令

进入 WaitReqDownload 状态。

```c
core_usart_receive_to_idle_dma(
    CORE_USART1,
    s_otaCommand,
    4
);
```

开启串口 DMA 空闲接收。

然后：

```c
osal_queue_receive(
    ymodemQueue,
    &receivedLength,
    OSAL_MAX_DELAY
);
```

此时 OTA 线程阻塞，等待串口接收到数据。

假设上位机发送：

```text
0x11 0x22 0x33
```

串口 DMA 接收完成后，进入：

`usart_port.c` 第357行

```c
void HAL_UARTEx_RxEventCallback(
    UART_HandleTypeDef *huart,
    uint16_t Size
)
{
    ...

    t_u16_rec_len = Size;

    osal_queue_send(
        ymodemQueue,
        &t_u16_rec_len,
        0U
    );
}
```

这里发生的事情是：

```text
上位机发送 11 22 33
        │
        ▼
DMA将数据写入s_otaCommand
        │
        ▼
HAL_UARTEx_RxEventCallback()
        │
        ▼
osal_queue_send()
        │
        │ 发送接收长度3
        ▼
YmodemRec_Queue
        │
        ▼
OTA_task解除阻塞
```

注意，串口回调只需要发送接收长度，因为 DMA 已经把实际数据写到了接收缓冲区。

#### 4.2 判断升级命令，等待用户确认

OTA 线程被唤醒之后执行：

```c
if ((receivedLength == 3U)
    && (s_otaCommand[0] == 0x11U)
    && (s_otaCommand[1] == 0x22U)
    && (s_otaCommand[2] == 0x33U))
```

判断成功后：

```c
lvgl_ota_screen_write(UI_STATE_OTA_REQUIRE);
```

通知 UI 显示升级请求。

然后轮询等待用户操作：

```c
while (lvgl_ota_download_requirest_state_read() == 0U)
{
    osal_task_delay(50);
    confirmCount++;

    if (confirmCount >= 2000U)
    {
        break;
    }
}
```

如果用户点击同意：

```c
s_otaState = OtaDownload;
```

进入下载状态。

#### 4.3 开始真正的固件下载

这是整个 OTA 最重要的入口。

`service_ota_manager.c` 第431行

```c
appDataLength = Ymodem_Receive(
    s_ymodemRecvBufferA,
    s_ymodemRecvBufferB
);
```

这里传入了两个缓冲区。

```c
static uint8_t s_ymodemRecvBufferA[BUFFER_SIZE];
static uint8_t s_ymodemRecvBufferB[BUFFER_SIZE];
```

也就是常说的 Ping-Pong Buffer，乒乓双缓冲。

---

### 五、进入 Ymodem_Receive()，两个 OTA 线程开始配合

核心文件：

`ymodem.c` 第149行

```c
int32_t Ymodem_Receive(uint8_t *buf1,
                       uint8_t *buf2)
```

先获取队列和互斥锁：

```c
osal_queue_handle_t appDataQueue =
    app_runtime_get_queue(AppDataBuffer_Queue);

osal_mutex_handle_t extFlashStateMutex =
    app_runtime_get_mutex(ExtFlashState_Mutex);
```

然后默认使用缓冲区 A：

```c
packet_data = buf1;
```

接下来循环接收数据包。

```c
Receive_Packet(packet_data, &packet_length, 2000);
```

接收调用链如下：

```text
Ymodem_Receive()
    │
    └── Receive_Packet()
            │
            └── Receive_Byte()
                    │
                    ├── core_usart_receive_to_idle_dma()
                    │
                    └── osal_queue_receive()
                              │
                              │ 阻塞等待
                              ▼
                    HAL_UARTEx_RxEventCallback()
                              │
                              └── osal_queue_send()
```

每次收到一包，就从 `Receive_Packet()` 返回，再进行协议处理。

#### 5.1 收到第 0 包，传递固件大小

Ymodem 第 0 包是文件信息包，里面包含文件名和文件大小。

例如：

```text
文件名：smartwatch.bin
文件大小：102400字节
```

OTA 线程解析文件大小：

```c
Str2Int(file_size, &size);

int32_t *pu32_size = &size;

osal_queue_send(
    appDataQueue,
    &pu32_size,
    0
);
```

这里第一次用到了 `AppDataBuffer_Queue`。

```text
OTA_task
    │
    │ 文件大小的地址
    ▼
AppDataBuffer_Queue
    │
    ▼
DwAppData_task
```

这个时候，第二个 OTA 线程就被唤醒了。

---

### 六、第二个线程 DwAppData_task 是怎么工作的

核心文件：

`service_ota_manager.c` 第518行

入口函数：

```c
void download_app_data_task_runnable(void *argument)
```

这个线程启动后，先执行：

```c
osal_queue_receive(
    appDataQueue,
    &pFileSize,
    OSAL_MAX_DELAY
);

if (pFileSize != NULL)
{
    fileSize = *pFileSize;
}
```

它一直阻塞在这里，等待 OTA 线程把文件大小发过来。

拿到文件大小之后，进入永久循环。

```c
while (1)
{
    osal_queue_receive(
        appDataQueue,
        &pData,
        OSAL_MAX_DELAY
    );

    if (osal_mutex_take(
            extFlashStateMutex,
            OSAL_MAX_DELAY
        ) == OSAL_SUCCESS)
    {
        if (pData != NULL)
        {
            if (w25q64_write_data(
                    pData,
                    g_u32_datalength
                ) == 0U)
            {
                downloadSize += g_u32_datalength;

                lvgl_ota_download_percentage_write(
                    downloadSize * 100 / fileSize
                );
            }
        }

        osal_mutex_give(extFlashStateMutex);
    }
}
```

上面省略了看门狗、部分条件判断和错误处理。

它的工作非常明确：

```text
等待数据指针
    │
    ▼
获取互斥锁
    │
    ▼
w25q64_write_data()
    │
    ▼
更新下载进度
    │
    ▼
释放互斥锁
    │
    ▼
继续等待下一包
```

这里有一个设计细节。

同一个消息队列，第一次收到的是文件大小指针，后面收到的全部是固件数据指针。

---

### 七、两个 OTA 线程具体是如何切换的

这是整个设计中最值得仔细看的部分。

回到 `ymodem.c` 第231行。

OTA 线程收到正常固件数据包之后：

```c
packet_data += PACKET_HEADER;

g_u32_datalength = packet_length;

osal_queue_send(
    appDataQueue,
    &packet_data,
    OSAL_MAX_DELAY
);

packet_data -= PACKET_HEADER;

osal_mutex_take(
    extFlashStateMutex,
    OSAL_MAX_DELAY
);

osal_mutex_give(extFlashStateMutex);

if (packet_data == buf1)
{
    packet_data = buf2;
}
else
{
    packet_data = buf1;
}

Send_Byte(ACK);
```

我们逐句拆开。

#### 7.1 跳过协议头

```c
packet_data += PACKET_HEADER;
```

这个工程中：

```c
#define PACKET_HEADER  (3)
```

以 1024 字节数据包为例：

```text
┌─────┬─────┬──────┬──────────────────┬──────┐
│ STX │包号 │包号反│    固件数据      │ CRC  │
│ 1B  │ 1B  │ 1B   │     1024B        │ 2B   │
└─────┴─────┴──────┴──────────────────┴──────┘
  ↑                 ↑
packet_data         packet_data + 3
```

指针向后移动三个字节，就直接指向固件的有效数据。

#### 7.2 发送数据地址

```c
g_u32_datalength = packet_length;

osal_queue_send(
    appDataQueue,
    &packet_data,
    OSAL_MAX_DELAY
);
```

此时 OTA 线程将数据地址发送给 `DwAppData_task`。

由于：

```text
DwAppData_task    优先级49
OTA_task          优先级48
```

并且工程开启了抢占式调度，所以当数据处理线程正在等待队列时，发送成功会使高优先级的数据处理线程抢占执行。

典型执行顺序如下：

```text
OTA_task                         DwAppData_task
   │                                   │
   │                              等待消息队列
   │                                   │
   ├── 接收一包数据                    │
   │                                   │
   ├── osal_queue_send() ─────────────►│
   │                                   │
   │ 被高优先级线程抢占                ├── 接收数据指针
   │                                   │
   │                                   ├── 获取互斥锁
   │                                   │
   │                                   ├── w25q64_write_data()
   │                                   │
   │                                   ├── 更新进度
   │                                   │
   │                                   ├── 释放互斥锁
   │                                   │
   │                                   └── 再次阻塞等待队列
   │
   ├── 恢复运行
   │
   ├── 获取互斥锁
   ├── 释放互斥锁
   ├── 切换A/B缓冲区
   ├── 回复ACK
   │
   └── 接收下一包
```

#### 7.3 为什么 OTA 线程获取互斥锁后立即释放？

这里你可能会觉得很奇怪：

```c
osal_mutex_take(extFlashStateMutex, OSAL_MAX_DELAY);
osal_mutex_give(extFlashStateMutex);
```

中间什么操作都没有。

作者的意图是通过这把锁，等待数据处理线程完成当前数据的处理。

因为数据处理线程内部是：

```c
osal_mutex_take(extFlashStateMutex, OSAL_MAX_DELAY);

w25q64_write_data(...);

osal_mutex_give(extFlashStateMutex);
```

所以当数据处理线程持有互斥锁，并且正在等待 Flash 写入时，OTA 线程运行到这里就会被阻塞。

直到数据处理线程释放锁，OTA 线程才能继续回复 ACK。

这也是为什么数据处理线程的优先级安排得比 OTA 接收线程高。

不过这种同步方式依赖调度顺序，后面我会讲它存在的问题。

---

### 八、每收到一包数据，就写一次 Flash 吗？

这里是另一个关键点。

看这个文件：

`ota_flash_handler.c` 第87行

```c
u8 w25q64_write_data(u8 *data, u32 length)
```

虽然函数名字叫写数据，但内部先进行 RAM 缓存。

```c
for (dataIndex = 0U; dataIndex < length; dataIndex++)
{
    u16 bufferIndex =
        s_w25qHandler.write_databuf_index;

    s_w25qHandler.databuf[bufferIndex] =
        data[dataIndex];

    s_w25qHandler.write_databuf_index++;

    if (s_w25qHandler.write_databuf_index
        == SUBSECTOR_SIZE)
    {
        ...
    }
}
```

其中：

```c
#define SUBSECTOR_SIZE (4096U)
```

也就是说，它内部维护了一个 4KB 的缓存。

假设 Ymodem 每次发送 1024 字节：

| 收到的数据包 | 缓存中的数据量 | 是否请求写入 Flash |
| ------------ | -------------: | ------------------ |
| 第1包        |          1024B | 否                 |
| 第2包        |          2048B | 否                 |
| 第3包        |          3072B | 否                 |
| 第4包        |          4096B | 是                 |
| 第5包        |          1024B | 否                 |
| 第6包        |          2048B | 否                 |
| 第7包        |          3072B | 否                 |
| 第8包        |          4096B | 是                 |

内存结构可以这样理解：

```text
 Ymodem缓冲区A ───┐
                  │
                  ├────► w25q64_write_data()
                  │              │
 Ymodem缓冲区B ───┘              ▼
                    ┌───────────────────┐
                    │ 第1包   1024字节  │
                    ├───────────────────┤
                    │ 第2包   1024字节  │
                    ├───────────────────┤
                    │ 第3包   1024字节  │
                    ├───────────────────┤
                    │ 第4包   1024字节  │
                    └─────────┬─────────┘
                              │ 4096字节
                              ▼
                       write_ota_data()
                              │
                              ▼
                        外部Flash
```

当缓存满了 4096 字节，执行：

```c
s_w25qHandler.write_databuf_index = 0U;

writeAddr =
    SUBSECTOR_SIZE *
    s_w25qHandler.write_sector_index;

flashStatus = write_ota_data(
    writeAddr,
    &s_w25qHandler.databuf[0],
    SUBSECTOR_SIZE
);
```

写入成功后：

```c
s_w25qHandler.write_sector_index++;

s_w25qHandler.write_index += SUBSECTOR_SIZE;
```

所以 Flash 中的写入地址依次为：

```text
第一个4KB    0x000000
第二个4KB    0x001000
第三个4KB    0x002000
第四个4KB    0x003000
...
```

这样做可以匹配 Flash 的 4KB 扇区擦除粒度。

---

### 九、第三个线程 ExtFlashTask 怎么参与进来

核心文件：

`service_externflash_manage.c` 第352行

刚才第二个线程调用了：

```c
write_ota_data(writeAddr, data, 4096);
```

进入这个函数后，先检查地址、长度、互斥锁等。

然后执行：

```c
s_targetAddress = writeAddr;

s_transferSize = size;

s_pOtaData = srcaddr;

ret = extern_flash_notify_and_wait(EVENT_OTA);
```

这里将三项参数保存到了共享变量。

| 变量                | 含义           |
| ------------------- | -------------- |
| `s_targetAddress` | Flash 目标地址 |
| `s_transferSize`  | 写入长度       |
| `s_pOtaData`      | 写入数据的地址 |

接着进入：

```c
extern_flash_notify_and_wait() 第165行
```

核心代码如下：

```c
xEventGroupClearBits(
    userExtFlashEveGropHandle,
    EXT_FLASH_EVENT_DONE
);

xEventGroupSetBits(
    userExtFlashEveGropHandle,
    EVENT_OTA
);

doneBits = xEventGroupWaitBits(
    userExtFlashEveGropHandle,
    EXT_FLASH_EVENT_DONE,
    pdTRUE,
    pdFALSE,
    portMAX_DELAY
);
```

这里使用的是 FreeRTOS 事件组。

执行顺序：

```text
DwAppData_task
      │
      ├── 清除上一次完成标志
      │
      ├── 设置 EVENT_OTA
      │            │
      │            └────── 唤醒ExtFlashTask
      │
      └── 等待 EXT_FLASH_EVENT_DONE
                   │
                   ▼
                 阻塞
```

此时第二个 OTA 线程阻塞了。

#### 9.1 Flash 管理线程被唤醒

`storage_manager_task()` 第395行

```c
void storage_manager_task(void *argument)
```

它平时阻塞在：

```c
activeEventBits = xEventGroupWaitBits(
    userExtFlashEveGropHandle,
    EVENT_OTA | EVENT_LVGL,
    pdTRUE,
    pdFALSE,
    portMAX_DELAY
);
```

它既负责 OTA 固件的写入，也负责 LVGL 资源的读取。

当收到 `EVENT_OTA` 时：

```c
case EVENT_OTA:

    extern_flash_drain_driver_completion();

    externflash_write(
        s_targetAddress,
        s_transferSize,
        s_pOtaData
    );

    extern_flash_signal_request_completion(
        extern_flash_wait_driver_completion()
    );

    s_pOtaData = NULL;

    break;
```

这里主要做了三件事情：

1. 清理上一次可能残留的驱动完成信号量。
2. 调用 `externflash_write()` 提交写入请求。
3. 等待底层驱动完成，再通知数据处理线程。

---

### 十、第四个线程 ExtFlashDrv 真正操作硬件

继续跟踪 `externflash_write()`。

整个调用链为：

```text
externflash_write()
    │
    └── bsp_wrapper_flash_write()
            │
            └── dev->externflash_drv_write()
                    │
                    └── externflash_drv_write()
                            │
                            └── flash_handler_event_put()
                                    │
                                    └── 发送Flash内部消息队列
```

对应源码：

- `externflash_manage_port.c` 第65行
- `bsp_wrapper_flash.c` 第98行
- `bsp_adapter_port_flash.c` 第239行

尤其注意 `externflash_drv_write()`。

它会构造一个 Flash 写入事件，其中包含地址、长度、数据指针和完成回调。

```c
.pf_callback = write_finish_callback,
```

然后：

```c
flash_handler_event_put(&writeEvent);
```

将这个事件发送给底层驱动线程。

#### 10.1 底层驱动线程接收事件

`bsp_flash_handler.c` 第477行

入口函数：

```c
flash_handler_thread()
```

执行流程：

```text
flash_handler_thread()
    │
    ├── pf_os_queue_receive()
    │          等待Flash事件
    │
    ├── flash_event_handle()
    │       │
    │       └── pf_write_erase()
    │               │
    │               └── write_data_erase()
    │                       │
    │                       └── W25Q擦除和写入
    │
    └── event.pf_callback(event.p_data)
```

真正的硬件驱动在：

`bsp_w25q64_driver.c`

这里把函数指针绑定到了 `write_data_erase()`。

#### 10.2 写完后怎么通知上层？

底层完成事件处理后，调用之前注册的回调：

```c
event.pf_callback(event.p_data);
```

也就是：

`bsp_adapter_port_flash.c` 第175行

```c
static void write_finish_callback(void *p_buff)
{
    osal_sema_handle_t extFlashSema =
        app_runtime_get_sema(ExtFlashSema);

    if (extFlashSema != NULL)
    {
        osal_sema_give(extFlashSema);
    }
}
```

它释放了一个二值信号量。

这个信号量就会唤醒 Flash 管理线程。

接下来，完成通知会一层一层往上传递：

```text
ExtFlashDrv
    │
    └── write_finish_callback()
            │
            └── osal_sema_give(ExtFlashSema)
                        │
                        ▼
ExtFlashTask
    │
    ├── extern_flash_wait_driver_completion()返回
    │
    └── extern_flash_signal_request_completion()
            │
            └── 设置 EXT_FLASH_EVENT_DONE
                        │
                        ▼
DwAppData_task
    │
    ├── write_ota_data()返回
    ├── w25q64_write_data()返回
    ├── 更新UI下载进度
    │
    └── 释放 ExtFlashState_Mutex
                        │
                        ▼
OTA_task
    │
    ├── 获取互斥锁成功
    ├── 释放互斥锁
    ├── 切换接收缓冲区
    │
    └── Send_Byte(ACK)
```

到这里，一次完整的 4KB Flash 写入流程就结束了。

---

### 十一、用第4个数据包，把四个线程完整串起来

假设现在已经收到三包，每包 1024 字节，RAM 中已经缓存了 3072 字节。

当第四包到达时，就会触发真正的 Flash 写入。

下面是按当前优先级和正常执行路径整理的时序图。

<!-- This Mermaid diagram uses features the terminal renderer doesn't support. -->

```mermaid
sequenceDiagram
    participant PC as 上位机
    participant OTA as OTA_task
    participant DATA as DwAppData_task
    participant FLASH as ExtFlashTask
    participant DRV as ExtFlashDrv

    PC->>OTA: 第4包 1024B
    OTA->>OTA: Receive_Packet()
    OTA->>DATA: AppDataBuffer_Queue发送指针

    activate DATA
    DATA->>DATA: 获取ExtFlashState_Mutex
    DATA->>DATA: w25q64_write_data()
    DATA->>DATA: 缓存达到4096B
    DATA->>DATA: write_ota_data()
    DATA->>FLASH: 设置EVENT_OTA

    Note over DATA: 等待EXT_FLASH_EVENT_DONE
    Note over OTA: 等待ExtFlashState_Mutex

    activate FLASH
    FLASH->>FLASH: externflash_write()
    FLASH->>DRV: flash_handler_event_put()

    activate DRV
    Note over FLASH: 等待ExtFlashSema

    DRV->>DRV: flash_event_handle()
    DRV->>DRV: write_data_erase()
    DRV->>DRV: write_finish_callback()
    DRV-->>FLASH: 释放ExtFlashSema
    deactivate DRV

    FLASH-->>DATA: 设置EXT_FLASH_EVENT_DONE
    deactivate FLASH

    DATA->>DATA: 更新下载进度
    DATA-->>OTA: 释放ExtFlashState_Mutex
    deactivate DATA

    OTA->>OTA: 切换A/B缓冲区
    OTA-->>PC: ACK

    PC->>OTA: 第5包
```

这个图是理解整个工程 OTA 线程调度的核心。

对比一下前三包和第四包：

| 执行环节          | 前三包 | 第四包 |
| ----------------- | ------ | ------ |
| USART DMA 接收    | 执行   | 执行   |
| Ymodem 解析       | 执行   | 执行   |
| 发送数据指针      | 执行   | 执行   |
| 拷贝到4KB缓存     | 执行   | 执行   |
| 请求 Flash 写入   | 跳过   | 执行   |
| 唤醒 ExtFlashTask | 跳过   | 执行   |
| 唤醒 ExtFlashDrv  | 跳过   | 执行   |
| 等待 Flash 完成   | 跳过   | 执行   |
| 更新下载进度      | 执行   | 执行   |
| 回复 ACK          | 执行   | 执行   |

所以第四包的 ACK 通常会比前三包晚一些。

### 十二、最后不足4KB的数据怎么办？

假设固件大小为 10KB。

```text
第1～4包      4096B     已写入Flash
第5～8包      4096B     已写入Flash
第9～10包     2048B     还在RAM缓存中
```

这时候 Ymodem 接收完成，`Ymodem_Receive()` 返回。

回到第一个 OTA 线程：

`service_ota_manager.c` 第434行

```c
if (appDataLength > 0)
{
    s_otaState = WaitReqUpdate;

    if (w25q64_write_data_end() != 0U)
    {
        s_otaState = WaitReqDownload;
        continue;
    }

    set_app_flag_value(
        App_AreaASize,
        (uint32_t)appDataLength
    );

    set_app_flag_value(
        App_RunState,
        APP_WAIT_UPDATE
    );
}
```

其中：

```c
w25q64_write_data_end();
```

就是把剩余的数据写入 Flash。

`ota_flash_handler.c` 第138行

```c
if (s_w25qHandler.write_databuf_index != 0U)
{
    writeAddr =
        SUBSECTOR_SIZE *
        s_w25qHandler.write_sector_index;

    flashStatus = write_ota_data(
        writeAddr,
        &s_w25qHandler.databuf[0],
        s_w25qHandler.write_databuf_index
    );
}
```

注意一个很容易忽略的地方：

最后不足 4KB 的数据，由 `OTA_task` 直接调用 `w25q64_write_data_end()` 提交写入。

正常满 4KB 的写入则由 `DwAppData_task` 提交。

两者最终都会通过 `write_ota_data()` 进入 Flash 管理线程。

---

### 十三、固件下载完成后，怎么进行升级？

下载完成后，OTA 线程会设置两个标志：

```c
set_app_flag_value(
    App_AreaASize,
    appDataLength
);

set_app_flag_value(
    App_RunState,
    APP_WAIT_UPDATE
);
```

| 标志              | 作用                             |
| ----------------- | -------------------------------- |
| `App_AreaASize` | 保存新固件实际大小               |
| `App_RunState`  | 告诉 Bootloader 有新固件等待升级 |

然后进入：

```c
case WaitReqUpdate:
```

通过：

```c
lvgl_ota_screen_write(UI_STATE_OTA_DONE);
```

让用户确认是否立即升级。

确认后进入：

```c
case OtaEnd:

    osal_task_delay(1000);

    SoftReset();

    break;

void SoftReset(void)
{
    __set_FAULTMASK(1);

    NVIC_SystemReset();
}
```

复位后进入另一个工程 smartwatchbootloader。

`Boot_Manager.c` 第606行

```text
Bootloader main()
    │
    ├── W25Q64_Init()
    │
    └── Boot_Manager_State()
            │
            └── case APP_WAIT_UPDATE
                    │
                    └── Boot_Manager_AppWaitUpdate()
                            │
                            ├── 升级失败，执行回滚
                            │
                            └── 升级成功
                                    │
                                    ├── APP_Check_NewApp
                                    └── NVIC_SystemReset()
```

整个升级过程分为两个阶段：

```text
APP运行阶段
    串口接收新固件
           ↓
    保存到外部Flash
           ↓
    设置升级标志
           ↓
        系统复位

Bootloader运行阶段
    读取升级标志
           ↓
    执行固件升级
           ↓
    检查新APP及处理回滚
```

---

### 十四、这个线程设计有哪些值得学习的地方？

#### 1. 协议和存储分离

`OTA_task` 主要负责：

- OTA 状态机
- 串口通信
- Ymodem 协议
- 用户确认
- 升级标志

`DwAppData_task` 主要负责：

- 接收固件数据
- 数据缓存
- 数据拼包
- 下载进度
- 发起写入

这样以后更换通信协议时，存储部分可以继续复用。

#### 2. 使用指针传递数据

```c
osal_queue_send(appDataQueue, &packet_data, ...);
```

避免频繁向消息队列复制大块数据。

#### 3. Flash 统一管理

因为这个手表的外部 Flash 还要给 LVGL 等其他模块使用，所以单独设置管理线程，统一处理来自不同业务的请求。

#### 4. 按4KB缓存写入

把通信协议的数据包大小和 Flash 的擦除粒度解耦。

---

### 十五、这个工程也有几个值得注意的问题

我看完源码之后，觉得有几个地方你在学习时一定要注意。

#### ① 双缓冲没有充分实现接收和写入并行

虽然使用了 A/B 双缓冲，但代码中存在：

```c
osal_queue_send(...);

osal_mutex_take(...);

osal_mutex_give(...);

Send_Byte(ACK);
```

因此在正常调度情况下，OTA 线程要等数据处理线程完成本包处理之后才回复 ACK。

实际效果更接近：

```text
接收A → 处理A → ACK → 接收B → 处理B → ACK
```

没有充分利用双缓冲实现以下流水线：

```text
接收线程：   接收A     接收B     接收A
处理线程：             处理A     处理B     处理A
```

#### ② 用互斥锁等待数据处理完成，存在时序依赖

这里：

```c
osal_mutex_take(extFlashStateMutex, OSAL_MAX_DELAY);
osal_mutex_give(extFlashStateMutex);
```

依赖高优先级的数据处理线程先获得互斥锁。

如果未来修改优先级，或者数据处理线程没有及时进入获取锁的代码，OTA 线程可能自己获取并释放了这把锁，提前发送 ACK。

更可靠的方式是使用独立的完成信号量或者任务通知。

#### ③ 数据长度使用全局变量

```c
g_u32_datalength = packet_length;
```

队列里面只传递数据指针，数据长度则由两个线程共享。

如果后续真正实现接收和写入并行，容易出现数据指针和长度不匹配的问题。

更推荐定义一个消息结构体：

```c
typedef struct
{
    uint8_t *data;
    uint32_t length;
} ota_packet_t;
```

让每个数据指针与自己的长度一起传递。

#### ④ 下载失败后再次下载，状态复位不够完整

这里有两个值得检查的地方。

`download_app_data_task_runnable()` 接收文件大小的代码放在 while(1) 外面，意味着它只在任务启动时专门接收一次文件大小。

另外，当前工程中我没有找到 `w25q64_init()` 的实际调用，而这个函数负责清零写入缓存状态。

因此，首次下载失败后不复位直接重试，可能出现文件大小、下载进度或写入偏移错误。

#### ⑤ 数据写入错误没有完整反馈到 OTA 线程

数据处理线程调用 `w25q64_write_data()` 失败之后，主要处理是：

```c
s_errorCount++;
```

但 OTA 接收线程没有获得这一包的明确写入失败结果，仍可能继续回复 ACK。

这些是根据当前源码静态分析发现的风险，还没有通过开发板实际运行验证。
