"""默认只测本机输入与失败分支。MQTT_LIVE=1 时另测运行中的本机代理。"""

import json
import os
import socket
import unittest
from datetime import datetime
from queue import Empty, Queue
from unittest.mock import Mock, patch
from uuid import uuid4

import paho.mqtt.client as mqtt

from app import device


class DeviceTests(unittest.TestCase):
    def test_topic(self):
        self.assertEqual(device.fan_topic("day4-01"), "lab/day4-01/fan/state")
        for invalid in (None, "", "a/b", "+", "#", "a ", "x" * 49):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                device.fan_topic(invalid)

    def test_invalid_arguments_do_not_connect(self):
        with patch.object(mqtt, "Client") as client:
            for options in (
                {"state": "open"}, {"retain": "False"}, {"port": 0},
                {"port": 65536}, {"port": True}, {"experiment": "x/+"},
            ):
                values = {"experiment": "test", "state": "ON", **options}
                with self.subTest(options=options), self.assertRaises(ValueError):
                    device.publish_once(**values)
            client.assert_not_called()

    def test_no_connack(self):
        # 接受 TCP 排队，但没有 MQTT 代理回包。
        with socket.socket() as listener, patch.object(device, "TIMEOUT", 0.3):
            listener.bind((device.HOST, 0))
            listener.listen()
            with self.assertRaisesRegex(TimeoutError, "CONNACK"):
                device.publish_once("test", "OFF", port=listener.getsockname()[1])

    def test_no_puback(self):
        with patch.object(mqtt, "Client") as factory:
            client = factory.return_value
            client.connect.return_value = mqtt.MQTT_ERR_SUCCESS

            def accept():
                client.on_connect(client, None, None, Mock(is_failure=False), None)
                return mqtt.MQTT_ERR_SUCCESS

            client.loop_start.side_effect = accept
            message = client.publish.return_value
            message.rc = mqtt.MQTT_ERR_SUCCESS
            message.is_published.return_value = False
            with self.assertRaisesRegex(TimeoutError, "PUBACK"):
                device.publish_once("test", "OFF")
            message.wait_for_publish.assert_called_once_with(timeout=device.TIMEOUT)
            client.disconnect.assert_called_once()
            client.loop_stop.assert_called_once()


@unittest.skipUnless(os.environ.get("MQTT_LIVE") == "1", "需要本机 Mosquitto")
class LocalBrokerTests(unittest.TestCase):
    def connect(self):
        connected = Queue()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
        client.on_connect = lambda c, u, flags, reason, props: connected.put(reason)
        client.connect_timeout = 3
        client.connect(device.HOST, device.DEFAULT_PORT)
        self.addCleanup(client.loop_stop)
        self.addCleanup(client.disconnect)
        client.loop_start()
        self.assertFalse(connected.get(timeout=3).is_failure)
        return client

    def observe(self, topic):
        inbox = Queue()
        client = self.connect()
        client.on_message = lambda c, u, msg: inbox.put(
            (msg.payload.decode(), msg.retain, msg.qos)
        )
        code, _ = client.subscribe(topic, qos=1)
        self.assertEqual(code, mqtt.MQTT_ERR_SUCCESS)
        return inbox

    def test_observers_across_updates(self):
        run = "check-" + uuid4().hex
        topic = device.fan_topic(run)
        print("topic", topic)

        def send(state, retain):
            payload = device.publish_once(run, state, retain=retain)
            print("PUBACK", int(retain), payload)
            data = json.loads(payload)
            self.assertEqual((data["state"], data["source"]), (state, "simulator"))
            self.assertIsNotNone(datetime.fromisoformat(data["reported_at"]).utcoffset())
            return payload

        def expect(name, inbox, payload, retained):
            received = inbox.get(timeout=3)
            print(name, datetime.now().astimezone().isoformat(), received)
            self.assertEqual(received, (payload, retained, 1))

        cleaner = self.connect()
        try:
            off = send("OFF", True)
            online = self.observe(topic)
            expect("A", online, off, True)
            on = send("ON", True)
            expect("A", online, on, False)
            later = self.observe(topic)
            expect("B", later, on, True)
            with self.assertRaises(Empty):
                later.get(timeout=0.5)
            plain = send("OFF", False)
            expect("B", later, plain, False)
            expect("C", self.observe(topic), on, True)
        finally:
            # 只清理本测试随机生成的主题。
            cleared = cleaner.publish(topic, b"", qos=1, retain=True)
            cleared.wait_for_publish(timeout=3)
            self.assertTrue(cleared.is_published())


if __name__ == "__main__":
    unittest.main()
