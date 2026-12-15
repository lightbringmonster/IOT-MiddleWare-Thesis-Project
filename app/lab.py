"""单进程实验站。网页只发指令，接收记录来自保持在线的 Paho 客户端。"""
import logging
from dataclasses import dataclass
from pathlib import Path
from string import ascii_uppercase
from threading import Event, RLock, Thread
from time import monotonic

from app import device
from app.events import Journal, STORE_ERRORS, Store, decode, event, label
from app.observer import Observer, WINDOW
from app.scenarios import SCENES

LOG = logging.getLogger(__name__)
STEP_SECONDS = 2.4
MAX_ACTIVE = 8
TRANSPORT_ERRORS = (OSError, RuntimeError)


class LabError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@dataclass
class Watch:
    client: Observer
    received: int = 0
    window: bool = False
    latest: tuple = (None, None)


class Lab:
    def __init__(self, pending_dir: Path, port=device.DEFAULT_PORT, store=None,
                 *, clock=monotonic, pace=STEP_SECONDS):
        self.store = store or Store()
        self.journal = Journal(self.store, pending_dir)
        self.port, self.clock, self.pace = port, clock, pace
        self.lock = RLock()
        self.stop_event = Event()
        self.watches = {}
        self.demo = None
        self.last_problem = ""
        self.next_retry = 0
        self.journal.flush()
        self.active = self.store.last() or self.store.create("manual")
        # 重启后可查已有记录，原 TCP 连接不再存在，原监控端编号不能复用。
        self.next_index = len(self.store.read(self.active)["observers"])
        self.thread = Thread(target=self._pump, name="mqtt-lab", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=8)
        with self.lock:
            self._detach_all()
            self.journal.flush()

    def _pump(self):
        while not self.stop_event.wait(0.04):
            try:
                self.tick()
            except Exception:
                LOG.exception("后台采集出错")
                with self.lock:
                    self.last_problem = "采集异常，请查看运行日志。"
                    self._fail_demo(self.last_problem)
                self.stop_event.wait(1)

    def tick(self):
        # 同一把锁串行化操作和收包入库，Paho 的网络线程只负责接收并入队。
        with self.lock:
            if self.journal.pending and self.clock() >= self.next_retry:
                self.journal.flush()
                self.next_retry = self.clock() + 2
            for name in list(self.watches):
                self._collect(name)
            if self.running and not self.demo["paused"]:
                self._advance()

    def _record(self, kind, **parts):
        self.journal.record(event(self.active, kind, **parts))

    def _collect(self, name):
        watch = self.watches[name]
        client = watch.client
        try:
            # 限制单次处理量，给其他监控端和浏览器请求留出时间。
            for _ in range(64):
                packet = client.receive(0)
                if packet is None:
                    break
                if packet.topic != client.topic or len(packet.payload) > 4096:
                    self._record("error", who=name, detail="主题不符或载荷过大")
                    continue
                watch.received += 1
                watch.latest = (decode(packet.payload)[0], int(packet.retain))
                self._record("receive", who=name, client_id=client.client_id,
                             payload=packet.payload, flag=packet.retain, qos=packet.qos,
                             stamp=packet.received_at)
        except ConnectionError:
            self.last_problem = f"监控端 {name} 连接中断，恢复代理后请重新加入。"
            self._record("error", who=name, client_id=client.client_id, detail=self.last_problem)
            self._fail_demo(self.last_problem)
            self.watches.pop(name).client.close()
            return
        if (not watch.received and not watch.window
                and self.clock() - client.subscribed_at >= WINDOW):
            watch.window = True
            self._record("window", who=name, client_id=client.client_id,
                         detail=f"获准订阅后 {WINDOW:g} 秒内未收到消息，继续监听")

    def _detach_all(self):
        for name in list(self.watches):
            self._collect(name)
            if name in self.watches:
                self.watches.pop(name).client.close()

    def _new(self, scenario):
        number = self.store.create(scenario)
        self._detach_all()
        self.active, self.next_index = number, 0
        self.demo, self.last_problem = None, ""
        if scenario in SCENES:
            self.demo = {"name": scenario, "index": 0, "phase": "ready",
                         "paused": False, "reason": ""}
            self.next_action = self.clock() + 0.45

    def _join(self):
        if self.next_index >= len(ascii_uppercase) or len(self.watches) >= MAX_ACTIVE:
            raise LabError("每轮最多 26 个编号、8 个同时在线的监控端，请退出部分监控或新建实验。", 409)
        name = ascii_uppercase[self.next_index]
        client = Observer(label(self.active), port=self.port)
        client.__enter__()
        self.watches[name] = Watch(client)
        self.next_index += 1
        self._record("subscribe", who=name, client_id=client.client_id, qos=1)
        return f"监控端 {name} 已获准订阅，正在等待消息。"

    def _publish(self, state, keep, source):
        if state == "CLEAR":
            device.clear_retained(label(self.active), port=self.port)
            payload = b""
        else:
            raw = device.publish_once(label(self.active), state, retain=keep,
                                      source=source, port=self.port)
            payload = raw.encode("utf-8")
        self._record("publish", flag=keep, qos=1, payload=payload)
        return "代理已确认清除请求。" if not payload else "代理已确认本次发布。"

    def _action(self, op, data):
        if op == "join":
            return self._join()
        if op == "leave":
            name = data.get("who")
            if not isinstance(name, str) or name not in self.watches:
                raise LabError("监控端未连接。", 409)
            self._collect(name)
            if name not in self.watches:
                raise LabError("监控端已断开。", 409)
            client = self.watches.pop(name).client
            client.close()
            self._record("leave", who=name, client_id=client.client_id, detail="主动退出监控")
            return f"监控端 {name} 已退出，历史记录已保留。"
        if op == "clear":
            return self._publish("CLEAR", True, "simulator")
        if op in ("publish", "serial"):
            state = data.get("state")
            keep = True if op == "serial" else data.get("retain")
            if state not in ("ON", "OFF") or type(keep) is not bool:
                raise LabError("状态仅支持 ON、OFF，保留选项必须为布尔值。")
            return self._publish(state, keep, "serial" if op == "serial" else "simulator")
        raise LabError("未知的实验操作。")

    def _perform(self, op, data):
        try:
            message = self._action(op, data)
        except TRANSPORT_ERRORS as exc:
            if op == "join":
                message = "订阅未获确认，无法判断是否有保留值。请检查消息代理。"
            elif isinstance(exc, TimeoutError):
                message = "发布确认超时，结果未知。请先核对收包记录。"
            else:
                message = "发布未获确认，请检查 Mosquitto 连接和收包记录。"
            LOG.warning("MQTT 操作 %s 失败 (%s)", op, type(exc).__name__)
            self.last_problem = message
            self._record("error", detail=message)
            raise LabError(message, 503) from exc
        self.last_problem = ""
        if self.journal.blocked or self.journal.pending:
            raise LabError(message + " 记录尚未写入 MySQL，请勿重复操作。", 503)
        return message

    @property
    def running(self):
        return self.demo is not None and self.demo["phase"] in ("ready", "checking", "hold")

    def _fail_demo(self, message):
        if self.running:
            self.demo.update(phase="failed", reason=message, paused=False)

    def _advance(self):
        demo = self.demo
        scene = SCENES[demo["name"]]
        if self.journal.pending or self.journal.blocked:
            self._fail_demo("历史暂不可用，已停止自动演示。")
            return
        if demo["phase"] == "hold":
            if self.clock() < self.next_action:
                return
            demo["index"] += 1
            demo["phase"] = "ready"
        step = scene[demo["index"]]
        if demo["phase"] == "ready":
            if self.clock() < self.next_action:
                return
            op, data = step.action, {}
            if "_" in op:
                mode, state = op.split("_")
                op, data = "publish", {"state": state.upper(), "retain": mode == "keep"}
            try:
                self._perform(op, data)
            except LabError as exc:
                self._fail_demo(str(exc))
                return
            demo["phase"] = "checking"
            self.deadline = self.clock() + WINDOW + 3
        for name, count, value, flag in step.checks:
            watch = self.watches.get(name)
            if not watch or watch.received > count:
                self._fail_demo(f"{name} 的实际记录与预期不符，请检查事件明细。")
                return
            if watch.received < count or (count == 0 and not watch.window):
                if self.clock() >= self.deadline:
                    self._fail_demo(f"{name} 未在观察期内收到预期消息。")
                return
            if count and watch.latest != (value, flag):
                self._fail_demo(f"{name} 的状态或 RETAIN 与预期不符。")
                return
        demo["phase"] = "done" if demo["index"]+1 == len(scene) else "hold"
        self.next_action = self.clock() + self.pace

    def execute(self, data):
        with self.lock:
            run = data.get("run")
            if type(run) is not int or run != self.active:
                raise LabError("实验已切换。请刷新后再操作。", 409)
            op = data.get("op")
            if self.running:
                if op == "stop":
                    self.demo.update(phase="stopped", paused=False)
                    return "已结束演示，可以继续手动实验。"
                if op == "pause":
                    self.demo["paused"] = not self.demo["paused"]
                    return "已暂停自动操作，监控继续接收。" if self.demo["paused"] else "继续演示。"
                raise LabError("演示正在运行，请先结束演示。", 409)
            if self.journal.pending or self.journal.blocked:
                raise LabError("存在待写入记录，暂时停止操作。请检查 MySQL。", 503)
            if op == "new":
                name = data.get("scenario", "manual")
                if not isinstance(name, str) or name not in ("manual", *SCENES):
                    raise LabError("未知的实验类型。")
                self._new(name)
                return f"已创建 {label(self.active)}，使用独立主题。"
            message = self._perform(op, data)
            self.demo = None
            return message

    def status(self):
        with self.lock:
            return {"active": self.active, "live": list(self.watches),
                    "demo": dict(self.demo) if self.demo else None, "error": self.last_problem,
                    "pending": len(self.journal.pending), "blocked": self.journal.blocked,
                    "window_seconds": WINDOW, "port": self.port}
