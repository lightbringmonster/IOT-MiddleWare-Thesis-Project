"""预期只用于核对实测结果；事件和统计必须来自 MQTT 客户端。"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    title: str
    description: str
    action: str
    # 观察者、累计条数、最后接收的值和接收标志。0 条时必须等完整观察窗。
    checks: tuple = ()


SCENES = {
    "ordinary": (
        Step("普通发布「开」", "发布端得到确认后退出。现在还没有监控端。", "plain_on"),
        Step("监控端 A 订阅", "订阅获准后观察 3 秒，检查能否收到先前的「开」。",
             "join", (("A", 0, None, None),)),
        Step("普通发布「关」", "A 实时收到「关」，确认这条订阅确实可用。",
             "plain_off", (("A", 1, "OFF", 0),)),
    ),
    "cycle": (
        Step("保留发布「开」", "风扇上报后退出，代理为这个主题保留一条状态。", "keep_on"),
        Step("监控端 A 订阅", "A 在发布后才加入，由代理补发「开」。",
             "join", (("A", 1, "ON", 1),)),
        Step("保留发布「关」", "已订阅的 A 实时收到「关」。",
             "keep_off", (("A", 2, "OFF", 0),)),
        Step("监控端 B 订阅", "B 只收到更新后的「关」，不会重放更早的「开」。",
             "join", (("B", 1, "OFF", 1),)),
        Step("清除保留值", "向同一主题发送保留的零字节消息，A、B 各收一条空消息。",
             "clear", (("A", 3, "CLEAR", 0), ("B", 2, "CLEAR", 0))),
        Step("监控端 C 订阅", "等待 3 秒。C 没有旧值可收，历史仍保留前 5 条接收记录。",
             "join", (("C", 0, None, None),)),
        Step("普通发布「开」", "A、B、C 都能实时收到新状态。本轮共发布 4 次，接收 8 条。",
             "plain_on", (("A", 4, "ON", 0), ("B", 3, "ON", 0), ("C", 1, "ON", 0))),
    ),
    "stale": (
        Step("保留发布「开」", "先让代理保留风扇开启时的上报。", "keep_on"),
        Step("监控端 A 订阅", "A 得到「开」，并保持订阅。", "join", (("A", 1, "ON", 1),)),
        Step("普通发布「关」", "A 已收到「关」，普通发布没有覆盖旧的保留值。",
             "plain_off", (("A", 2, "OFF", 0),)),
        Step("监控端 B 订阅", "B 收到旧的「开」。对比两端上报时间，检查误判原因。",
             "join", (("B", 1, "ON", 1),)),
        Step("保留发布「关」", "重新上报真实状态并请求保留，A 和 B 都实时收到「关」。",
             "keep_off", (("A", 3, "OFF", 0), ("B", 2, "OFF", 0))),
        Step("监控端 C 订阅", "新加入的 C 获得「关」，验证保留值已纠正。",
             "join", (("C", 1, "OFF", 1),)),
    ),
}


def guide():
    return {name: [dict(title=s.title, description=s.description) for s in sequence]
            for name, sequence in SCENES.items()}
