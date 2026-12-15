# 代码阅读指南

建议先跑一次完整演示，然后对照事件编号读下列路径。

| 想解释的现象 | 相关代码 |
| --- | --- |
| 入口启动哪些程序 | `scripts/station.py` 的 launch 和 `scripts/service.py` 的 serve、Broker、ensure_database |
| 为什么启动不清空数据 | `scripts/mysql_lab.py` 的 verify_instance、prepare 和 `config/schema.sql` |
| 网页怎样发请求 | `app/static/lab.js` 的 post、refresh、render，`app/web.py` 的 action、snapshot |
| 谁决定是否保留 | `app/lab.py` 的 _publish 与 `app/device.py` 的 publish_once、clear_retained、_publish |
| 同一条关为什么出现两次 | `app/observer.py` 的 _on_subscribe、_on_message 与 `app/lab.py` 的 _collect |
| 演示为什么能检查结果 | `app/scenarios.py` 描述预期，Lab._advance 核对真实接收队列中的值、标志与数量 |
| 事件写入与回查 | `app/events.py` 的 event、Journal.record、Journal.flush、Store.append、Store.read |
| 如何从接收结果追查原文 | `app/static/lab.js` 的 details 与 `app/web.py` 的 export |
| 串口如何接入 | `scripts/gateway.py` 把 ON/OFF 送入当前实验，使用同一发布实现 |

先区分三个信号。PUBACK 确认发布端与代理之间的一次交付。SUBACK 需要检查返回等级。监控端的实际接收事件必须来自该端的 PUBLISH 回调。补发与实时交付都能有相同的设备上报时间。

浏览器拿到的 JSON 快照包含发布汇总、各端最近一条接收记录和当前筛选下的事件明细。面板上的“保留操作记录”是应用观察到的最近一次保留请求，代理内存中的真实状态要用全新订阅验证。
