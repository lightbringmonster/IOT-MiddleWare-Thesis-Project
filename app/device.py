"""模拟排风扇。每次只发布一个状态或一条清除消息，等待 QoS 1 发布确认。"""

import argparse
import json
import re
import sys
from datetime import datetime
from threading import Event

import paho.mqtt.client as mqtt

HOST = "127.0.0.1"
DEFAULT_PORT = 1883
TIMEOUT = 3.0


def fan_topic(experiment: str) -> str:
    """限制实验编号为一个主题层级，防止误发到其他实验。"""
    if not isinstance(experiment, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", experiment):
        raise ValueError("实验编号限 1 至 48 个英文字母、数字、下划线或短横线")
    return f"lab/{experiment}/fan/state"


def publish_once(
    experiment: str, state: str, *, retain: bool = False, port: int = DEFAULT_PORT,
    source: str = "simulator",
) -> str:
    """收到 PUBACK 后返回实际发送的 JSON 文本。未确认时抛出异常。"""
    if state not in ("ON", "OFF"):
        raise ValueError("风扇状态只接受 ON 或 OFF")
    if not isinstance(retain, bool):
        raise ValueError("retain 必须是布尔值")
    if source not in ("simulator", "serial"):
        raise ValueError("来源必须是模拟设备或串口网关")
    return _publish(fan_topic(experiment), state, retain, port, source)


def clear_retained(experiment: str, *, port: int = DEFAULT_PORT) -> None:
    """清除同一主题的保留值。该操作不改变风扇的开关状态。"""
    _publish(fan_topic(experiment), None, True, port)


def _publish(
    topic: str, state: str | None, retain: bool, port: int, source: str = "simulator",
) -> str:
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("端口范围为 1 至 65535")

    # TCP 接通后，还要等代理用 CONNACK 同意本次 MQTT 连接。
    ready = Event()
    refusal = None

    def on_connect(client, userdata, flags, reason_code, properties):
        nonlocal refusal
        if reason_code.is_failure:
            refusal = str(reason_code)
        ready.set()

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        protocol=mqtt.MQTTv311,
        clean_session=True,
        reconnect_on_failure=False,
    )
    client.connect_timeout = TIMEOUT
    client.on_connect = on_connect
    try:
        if client.connect(HOST, port) != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionError("未能发送连接请求")
        if client.loop_start() != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError("未能启动 MQTT 收发循环")
        if not ready.wait(TIMEOUT):
            raise TimeoutError("未收到连接确认 CONNACK，未上报")
        if refusal:
            raise ConnectionRefusedError(f"代理拒绝连接，未上报（{refusal}）")

        # 只有显式清除才走这一分支。JSON 中的 null 或空字符串都有字节。
        if state is None:
            payload = b""
        else:
            reported_at = datetime.now().astimezone().isoformat(timespec="milliseconds")
            payload = json.dumps(
                {"state": state, "reported_at": reported_at, "source": source},
                separators=(",", ":"),
            ).encode("utf-8")
        info = client.publish(topic, payload, qos=1, retain=retain)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionError(f"无法发送消息（{mqtt.error_string(info.rc)}）")
        # 等待也可能因超时结束。只有确认成功，才向调用者返回本次上报。
        info.wait_for_publish(timeout=TIMEOUT)
        if not info.is_published():
            raise TimeoutError("未收到 PUBACK，发布结果未知，请先检查主题上的实际消息")
        return payload.decode("utf-8")
    finally:
        client.disconnect()
        client.loop_stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("experiment", help="实验编号，例如 day4-01")
    parser.add_argument("state", nargs="?", choices=("OFF", "ON"), help="风扇开关值")
    parser.add_argument("--retain", action="store_true", help="请求代理保留本次上报")
    parser.add_argument("--clear", action="store_true", help="单独发送零字节保留消息")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="本机代理端口")
    args = parser.parse_args()
    if args.clear and (args.state or args.retain):
        parser.error("--clear 单独使用，不能搭配开关值或 --retain")
    if not args.clear and args.state is None:
        parser.error("请指定 ON、OFF 或 --clear")
    try:
        if args.clear:
            clear_retained(args.experiment, port=args.port)
            payload = "清除请求 bytes=0"
        else:
            payload = publish_once(
                args.experiment, args.state, retain=args.retain, port=args.port
            )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"发布未确认（{HOST}:{args.port}） {exc}", file=sys.stderr)
        return 1
    print(f"topic={fan_topic(args.experiment)} qos=1 retain={int(args.clear or args.retain)}")
    print(payload)
    print(f"收到 PUBACK，代理 {HOST}:{args.port} 已确认本次发布")
    return 0


if __name__ == "__main__":
    sys.exit(main())
