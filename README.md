# MQTT 保留消息实验站

一台排风扇只在开关变化时上报，监控端晚几分钟才加入，会看到哪条消息？实验站把同一主题上的发布确认、订阅确认和实际接收分别展示。网站只访问本机，投屏演示无需云服务器。

![本机实验站的三端接收与事件记录](docs/station.png)

## 日常使用

在已准备好的 Windows 电脑上双击 **启动实验站.cmd**。浏览器会打开 [本机实验台](http://127.0.0.1/)。若 80 端口已占用，启动器按顺序尝试 5050、5051 并打开实际地址。双击 **检查实验站.cmd** 查看地址和服务状态。结束时双击 **停止实验站.cmd**。

1. 点击右上角“投屏”，再选“流程演示”中的“保留、更新与清除”。每个场景都建立独立主题，能暂停和结束。暂停期间监控仍接收消息。
2. 三个监控端按不同顺序加入。A 收到 4 条，B 收到 3 条，C 收到 1 条。清除时两条空消息也计入接收数。
3. 点 A、B 或 C 筛选该端的实际收包。打开“详情”核对原始正文、上报时间、接收时间、标志和客户端标识。历史记录可按实验回查并导出 UTF-8 CSV。
4. 选择“旧状态误判”，观察 A 已收到关机状态而 B 仍收到先前的开启状态。每次切换都保留发布，才能让下一位订阅者拿到更新的状态。

可手动新建实验，选择是否保留，再分别上报开启、上报关闭、清除保留值和加入监控。刷新只读数据。应用按单台电脑、一个在用实验设计，多标签页共享同一轮。

## 新电脑首次安装

环境为 Windows 10/11 x64、带 Python 启动器的 64 位 Python 3.12（3.12.8 或更高补丁版本）。无需管理员权限注册数据库服务。

1. 安装 [Eclipse Mosquitto 2.x](https://mosquitto.org/download/) 或将其完整程序目录放在 `resources/tools/mosquitto`。也可以把 `MOSQUITTO_EXE` 设为可信的 mosquitto.exe 完整路径。启动器会单独启动仅监听回环地址的进程，不接管已有代理。
2. 在仓库目录运行下列命令。第一次下载 MySQL 8.4.13.1 Windows ZIP（约 268 MiB）并校验 SHA-256，同时为本项目创建虚拟环境并安装锁定的依赖。已备有同版压缩包时直接放入 `resources/tools/`，可省略下载参数。

```powershell
.\setup.cmd --fetch-mysql
.\.venv\Scripts\python.exe -m scripts.station start --open
```

3. 第一次启动会初始化专用数据目录，需要稍等。启动器通过实例编号核对数据库后，执行 `config/schema.sql`。只在表不存在时建表，不清库。已经在运行的项目 MySQL 会继续沿用，其他占用 33316 的实例不会被覆盖。

如需离线重装，把已锁定的 Python wheels 和上述 ZIP 一起放入 `resources/tools/`，运行 `.\setup.cmd --offline`。日常启动不需要下载。配置、运行日志、账号、待写记录和数据库数据保存在忽略目录 `instance/`，不要分享或随意删除。

## 数据路径

| 组件 | 职责 |
| --- | --- |
| Python 模拟排风扇 | 每次发布一次开关状态，或发出一次零字节清除请求 |
| MQTT 3.1.1、QoS 1 | 约定主题、确认方式和保留标志 |
| Mosquitto | 按主题转发、保留、补发或清除消息，默认只监听 127.0.0.1:1883 |
| Paho MQTT | 发布与订阅使用独立客户端。接收回调记录实际到达的消息 |
| Flask、Waitress | 校验本地请求、调度演示、查询快照和导出数据 |
| MySQL 8.4 | 在 127.0.0.1:33316 保存实验及事件。断库期间遇到的未写入事件排队，恢复后按顺序重试 |
| 原生 HTML、CSS、JavaScript | 本机呈现状态、实际接收与历史，无外部脚本和字体 |

模拟输入来自浏览器。另留 [STM32 串口行接入口](docs/interfaces.md)，电脑读入 ON 或 OFF 后仍使用同一条 Paho 发布路径。未连接实物时即可完成全部实验。不同设备上的 127.0.0.1 指向各自本机。

## 运行与验证

```powershell
.\.venv\Scripts\python.exe -m scripts.station status
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m scripts.station stop
```

- [演示顺序和故障处理](docs/demo-guide.md)
- [系统架构和消息语义](docs/architecture.md) · [HTTP 接口与 STM32 预留输入](docs/interfaces.md)
- [七项验收](docs/requirements.md) · [测试方法和结果](docs/test-report.md) · [代码阅读](docs/code-guide.md)
- [学习路线](docs/route.md) · [答辩练习](docs/defense.md) · [资料索引](resources/资料索引.md) · [修改记录](CHANGELOG.md)

本版本面向可信单机教学。MQTT 代理只在内存保留消息，重启后需重新保留发布。MySQL 的接收历史独立保存。页面显示上次保留操作和监控端收包，判断风扇此刻是否在转仍需新的设备反馈。
