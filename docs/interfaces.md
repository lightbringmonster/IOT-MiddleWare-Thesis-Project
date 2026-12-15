# 本机 HTTP 接口与串口接入口

浏览器只访问本机 Flask。发布端、监控端都在电脑上使用 Paho，Mosquitto 按主题交付。网页按短间隔读取快照，查询不触发新的 MQTT 订阅。

| 请求 | 参数或作用 |
| --- | --- |
| GET /api/session | 取得本次服务临时令牌、场景说明和当前轮次，不把临时令牌写进代码或截图 |
| GET /api/status | 检查网页、代理进程和项目库的可用性 |
| GET /api/runs | 最近 30 轮。以 before 传入上一页的最后编号 |
| GET /api/snapshot | 读取 active 或指定 run，返回统计、监控端最近收包和 40 条事件。可选 who、kind、before |
| GET /api/export | 对 run、who、kind 筛选后的全部事件按正序导出 CSV，含 RETAIN、QoS、原始正文和时刻 |
| POST /api/action | JSON 含 run（当前实验的数字编号）和 op。请求头 X-Lab-Token 使用本次 session 的 token |

| op | 额外参数 | 结果 |
| --- | --- | --- |
| new | scenario 为 manual、ordinary、cycle 或 stale | 结束原有监听，保留历史并建立独立轮次 |
| publish | state 为 ON 或 OFF，retain 为布尔值 | Paho 在独立连接中发布并等待 PUBACK |
| clear | 无 | 同一主题保留发布零字节，不代表关机 |
| join、leave | leave 需传 who，如 A | 每次加入创建全新客户端，退出只结束对应的订阅 |
| pause、stop | 无 | 暂停或继续自动步骤，或结束演示。已有监控端仍能收包 |
| serial | state 为 ON 或 OFF | 网关输入，固定保留发布，记录来源 serial |

轮次不匹配或自动演示进行中，冲突操作返回 409。无效输入返回 400，令牌或来源不符返回 403，通信无法确认或数据库不可用返回 503。已获发布确认但暂未写入时，错误信息会区分这两件事。请核对接收结果，不要盲目重发。

## STM32 预留输入

STM32 可把采集、判定后的状态通过 USB 串口发送给电脑，每行一个大写 ON 或 OFF，换行分隔。本版本提供电脑端输入协议和标准输入桥接，不需要开发板和网络模块。设备侧固件、串口驱动与实物信号尚未验证。

```powershell
# 先在网页新建自由实验。单条输入与标准输入都能使用。
.\.venv\Scripts\python.exe -m scripts.gateway ON
'OFF', 'ON' | .\.venv\Scripts\python.exe -m scripts.gateway
```

把实际串口读取程序的文本输出接到同一入口即可。网关始终绑定启动时的实验，切换轮次后必须重新启动。网页中接收详情标注串口网关，上报时间由电脑在发布前写入，不能当成 STM32 的采样时刻。实测仅覆盖以标准输入模拟串口行。

## 记录与边界

- 实验名例如 R11，主题为 lab/R11/fan/state。每轮最多同时保留 8 个监控连接，最多分配 A 至 Z 共 26 个身份。
- 上报正文保存 state、reported_at 和 source。接收事件单独保存实际正文、接收时刻、客户端标识、主题、QoS 与保留标志。无法识别的载荷依然保留证据，不推断开关状态。
- 控制脚本使用单独的本地管理密钥。网页不接收任意主机、端口、主题或程序路径。服务限本机，不用于对外开放或多用户共享。
