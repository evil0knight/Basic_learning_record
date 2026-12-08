# FreeRTOS 知识地图

[← 返回 RTOS 知识地图](../MOC.md) | [← 技术知识地图](../../MOC.md) | [← 代码架构库](../../../库中车马多如簇/代码架构/MOC.md) | [← 操作系统知识地图](../../../书中自有黄金屋/操作系统/MOC.md) | [← 主页](../../../index.md)

[←返回TinyOS运行机制](../TinyOS/TinyOS运行机制.md)

> [freertos 官方网站 interface 查询](https://freertoskernel.asicfans.com/freertos-de-fa-hang)

## 使用 CubeMX 配置

1. CubeMX 初始配置注意事项：[快捷配置笔记](freertos快捷配置.md)

## 代码移植（无快捷配置）

1. 向裸机工程添加 FreeRTOS 源码：[移植所有文件](移植所有文件.md)
2. 配置 [FreeRTOSConfig.h](FreeRTOSConfig.h.md)

## 使用 FreeRTOS

1. [添加任务](添加任务.md)
2. [任务优先级管理](任务优先级管理.md)
3. [队列](队列.md)
4. [互斥量](互斥量.md)
5. [信号量](信号量.md)
6. [软件定时器](软件定时器.md)
7. [堆内存](堆内存.md)

## FreeRTOS 内核

![FreeRTOS 内核实现与应用开发实战指南](image/MOC/1785892238751.png)

1. [文件组成](Freertos文件组成.md)
2. [编程风格、命名规则解析](FreeRTOS编程风格.md)
3. [任务（线程）的定义](任务(线程)的定义.md)
4. [FreeRTOS 启动](freertos启动.md)
5. [链表和调度](链表和调度.md)
6. [时间片调度](时间片调度.md)
7. [临界段保护（关中断）](临界段保护.md)
8. [空闲任务与阻塞延时](空闲任务与阻塞延时.md)
9. [SVC](SVC.md)
10. [互斥量原理与优先级继承](互斥量原理.md)
