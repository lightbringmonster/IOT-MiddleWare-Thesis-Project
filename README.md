# IOT-MiddleWare-Thesis-Project

XYNY's

## MQTT 保留消息实验站

一台模拟排风扇在 14:00 上报“开”，随后退出。十分钟后，监控端才第一次订阅这个主题。它能收到什么？收到的值又能说明设备此刻的状态吗？

本项目通过普通发布和保留发布两组实验回答这两个问题。观察时同时记录设备上报时间、订阅时刻、接收时间和消息标志。讲解时可以据此追踪每条消息的来源。

**当前阶段为设计与实验规划。** 仓库收录技术路线、验收用例、学习材料和答辩计划。应用代码、安装步骤和实测结果将在对应模块完成后补入。

| 组件 | 实验中的职责 |
| --- | --- |
| Python 3.12 与 Paho MQTT | 模拟风扇上报，并创建独立的监控客户端 |
| Eclipse Mosquitto | 按 MQTT 3.1.1 转发消息，管理每个主题最近一次保留发布的状态 |
| Flask、HTML 和 CSS | 让讲解者按步骤控制发布、订阅与清除，展示收到的记录 |
| MySQL 8.4 | 按实验与观察者编号保存收发历史，便于复查 |

## 阅读顺序

1. 从[主路线](docs/route.md)和[七项实验验收](docs/requirements.md)了解要观察的现象。
2. 对照[架构图与四步时间线](docs/architecture.md)，看一次上报如何到达监控端。
3. 阅读[入门笔记](docs/learning-notes.md)，先预测两道练习的结果，再按[学习目标](docs/learning-progress.md)复习。
4. 查看[14 天计划](docs/roadmap.md)、[当前进度](docs/progress.md)、[代码阅读指南](docs/code-guide.md)和[测试记录](docs/test-report.md)。
5. 用[报告指南](docs/report-guide.md)、[演示步骤](docs/demo-guide.md)和[答辩练习](docs/defense.md)准备小组讲解。

协议、组件与示例可查阅[公开技术资料](resources/资料索引.md)。
