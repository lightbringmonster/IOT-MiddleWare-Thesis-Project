"""每次启动一个全新监控端，分开记录订阅确认和实际收包。"""

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime
from queue import Empty, Queue
from threading import Event
from time import monotonic
from uuid import uuid4

import paho.mqtt.client as mqtt

from app.device import DEFAULT_PORT, HOST, TIMEOUT, fan_topic

WINDOW = 3.0


@dataclass(frozen=True)
class Receipt:
    received_at: str
    topic: str
    payload: bytes
    qos: int
    retain: bool


class Observer:
    """一个实例只用于一次订阅。收包队列中允许出现零字节消息。"""

    def __init__(self, experiment: str, *, port: int = DEFAULT_PORT):
        self.topic = fan_topic(experiment)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("端口范围为 1 至 65535")
        self.port = port
        self.client_id = "obs" + uuid4().hex[:20]
        self._inbox: Queue[Receipt | ConnectionError] = Queue()
        self._ready = Event()
        self._failure = None
        self._mid = None
        self.subscribed_at = None
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=self.client_id,
            protocol=mqtt.MQTTv311,
            clean_session=True,
            reconnect_on_failure=False,
        )
        self._client.connect_timeout = TIMEOUT
        self._client.on_connect = self._on_connect
        self._client.on_subscribe = self._on_subscribe
        self._client.on_message = self._on_message
        self._client.on_disconnect = self._on_disconnect

    def _fail(self, message):
        self._failure = ConnectionError(message)
        self._inbox.put(self._failure)
        self._ready.set()

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self._fail(f"CONNACK 拒绝连接（{reason_code}）")
            return
        result, self._mid = client.subscribe(self.topic, qos=1)
        if result != mqtt.MQTT_ERR_SUCCESS:
            self._fail(f"发送订阅请求失败（{mqtt.error_string(result)}）")

    def _on_subscribe(self, client, userdata, mid, reasons, properties):
        if mid != self._mid or len(reasons) != 1 or reasons[0].value != 1:
            self._fail(f"SUBACK 未确认本次 QoS 1 订阅（mid={mid}，{reasons}）")
            return
        self.subscribed_at = monotonic()
        self._ready.set()

    def _on_message(self, client, userdata, message):
        # MQTT 3.1.1 允许 PUBLISH 先于 SUBACK 到达，不能等订阅确认后才开始收包。
        received_at = datetime.now().astimezone().isoformat(timespec="milliseconds")
        self._inbox.put(Receipt(
            received_at, message.topic, message.payload, message.qos, message.retain
        ))

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self._fail(f"与代理的连接中断（{reason_code}）")

    def __enter__(self):
        if self._ready.is_set() or self._mid is not None:
            raise RuntimeError("请创建新的监控端")
        try:
            if self._client.connect(HOST, self.port) != mqtt.MQTT_ERR_SUCCESS:
                raise ConnectionError("未能发送连接请求")
            if self._client.loop_start() != mqtt.MQTT_ERR_SUCCESS:
                raise RuntimeError("未能启动 MQTT 收发循环")
            if not self._ready.wait(TIMEOUT):
                expected = "CONNACK" if self._mid is None else "SUBACK"
                raise TimeoutError(f"未收到 {expected}，不能判断有无保留值")
            if self._failure:
                raise self._failure
            return self
        except BaseException:
            self.close()
            raise

    def receive(self, timeout: float) -> Receipt | None:
        """超时返回 None，收到空消息仍返回 Receipt。断线时单独报错。"""
        try:
            item = self._inbox.get(timeout=timeout)
        except Empty:
            if self._failure:
                raise self._failure
            return None
        if isinstance(item, ConnectionError):
            raise item
        return item

    def close(self):
        self._client.disconnect()
        self._client.loop_stop()

    def __exit__(self, exc_type, exc, traceback):
        self.close()


def monitor(observer: Observer, count: int) -> None:
    print(f"client={observer.client_id} topic={observer.topic}", flush=True)
    print("SUBACK qos=1 已获准订阅，按 Ctrl+C 可停止", flush=True)
    received = 0
    deadline = observer.subscribed_at + WINDOW
    while not count or received < count:
        # 短等待使 Windows 上的 Ctrl+C 也能及时结束观察。
        timeout = 0.25 if deadline is None else min(0.25, max(0, deadline - monotonic()))
        item = observer.receive(timeout)
        if item is not None:
            received += 1
            body = ascii(item.payload.decode("utf-8", errors="backslashreplace"))
            print(
                f"{item.received_at} PUBLISH qos={item.qos} retain={int(item.retain)} "
                f"bytes={len(item.payload)} payload={body}", flush=True
            )
        if count and received >= count:
            return
        if deadline is not None and monotonic() >= deadline:
            print(f"SUBACK 后已满 {WINDOW:g} 秒，累计收包 {received} 条，继续监听", flush=True)
            deadline = None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", help="与发布端一致的实验编号")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="本机代理端口")
    parser.add_argument("--count", type=int, default=0, help="收满指定条数后退出，默认一直监听")
    args = parser.parse_args()
    if args.count < 0:
        parser.error("--count 不能为负数")
    try:
        with Observer(args.experiment, port=args.port) as observer:
            monitor(observer, args.count)
    except KeyboardInterrupt:
        print("已停止监控")
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"监控失败（{HOST}:{args.port}） {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
