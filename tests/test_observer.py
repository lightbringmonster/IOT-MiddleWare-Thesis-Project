"""验证失败路径、订阅时序和 E4 的 MQTT 部分。实测只使用独立随机主题。"""

import os
import unittest
from contextlib import redirect_stderr
from datetime import datetime
from io import StringIO
from time import monotonic
from unittest.mock import Mock, patch
from uuid import uuid4

import paho.mqtt.client as mqtt

from app import device, observer


class ObserverTests(unittest.TestCase):
    def test_invalid_arguments(self):
        with patch.object(mqtt, "Client") as factory:
            for port in (0, True, 65536):
                with self.assertRaises(ValueError):
                    observer.Observer("demo", port=port)
                with self.assertRaises(ValueError):
                    device.clear_retained("demo", port=port)
            with self.assertRaises(ValueError):
                device.clear_retained("test/+")
            with self.assertRaises(ValueError):
                device.publish_once("demo", None)
            for args in ([], ["--cl"], ["OFF", "--clear"], ["--retain", "--clear"]):
                with patch("sys.argv", ["device", "demo", *args]), redirect_stderr(StringIO()):
                    with self.assertRaises(SystemExit) as raised:
                        device.main()
                    self.assertEqual(raised.exception.code, 2)
            factory.assert_not_called()

    def mock_connection(self, on_request):
        client = Mock()
        client.connect.return_value = mqtt.MQTT_ERR_SUCCESS
        client.subscribe.return_value = (mqtt.MQTT_ERR_SUCCESS, 7)

        def start():
            client.on_connect(client, None, None, Mock(is_failure=False), None)
            on_request(client)
            return mqtt.MQTT_ERR_SUCCESS

        client.loop_start.side_effect = start
        return client

    def test_early_message_and_disconnect(self):
        def reply(client):
            msg = Mock(topic=device.fan_topic("test"), payload=b"", qos=1, retain=False)
            client.on_message(client, None, msg)
            client.on_subscribe(client, None, 7, [Mock(value=1)], None)

        client = self.mock_connection(reply)
        with patch.object(mqtt, "Client", return_value=client), observer.Observer("test") as obs:
            self.assertEqual(obs.receive(0).payload, b"")
            self.assertIsNone(obs.receive(0))
            client.on_disconnect(client, None, None, Mock(is_failure=True), None)
            with self.assertRaisesRegex(ConnectionError, "中断"):
                obs.receive(0)
        client.loop_stop.assert_called_once()

    def test_rejected_downgraded_or_unmatched_suback(self):
        for mid, qos in ((7, 128), (7, 0), (8, 1)):
            client = self.mock_connection(
                lambda c: c.on_subscribe(c, None, mid, [Mock(value=qos)], None)
            )
            with self.subTest(mid=mid, qos=qos), patch.object(mqtt, "Client", return_value=client):
                with self.assertRaisesRegex(ConnectionError, "SUBACK"), observer.Observer("test"):
                    self.fail("订阅未获准")
                client.disconnect.assert_called_once()
                client.loop_stop.assert_called_once()

    def test_no_suback(self):
        client = self.mock_connection(lambda c: None)
        with patch.object(mqtt, "Client", return_value=client), patch.object(observer, "TIMEOUT", 0.02):
            with self.assertRaisesRegex(TimeoutError, "SUBACK"), observer.Observer("test"):
                self.fail("缺少订阅确认")
            client.loop_stop.assert_called_once()


@unittest.skipUnless(os.environ.get("MQTT_LIVE") == "1", "需要本机 Mosquitto")
class ClearTests(unittest.TestCase):
    def test_clear_then_live_control(self):
        run = "check-" + uuid4().hex
        print("E4", device.fan_topic(run))

        def expect(obs, body, retain):
            item = obs.receive(3)
            print(obs.client_id, item)
            self.assertIsNotNone(item)
            self.assertEqual(item.topic, obs.topic)
            self.assertEqual((item.payload, item.retain, item.qos), (body, retain, 1))
            self.assertIsNotNone(datetime.fromisoformat(item.received_at).utcoffset())

        on = device.publish_once(run, "ON", retain=True)
        self.addCleanup(device.clear_retained, run)
        with observer.Observer(run) as a:
            expect(a, on.encode(), True)
            device.clear_retained(run)
            expect(a, b"", False)
        with observer.Observer(run) as b:
            self.assertNotEqual(a.client_id, b.client_id)
            self.assertIsNone(b.receive(observer.WINDOW))
            elapsed = monotonic() - b.subscribed_at
            print(b.client_id, "SUBACK 后无收包，秒数", elapsed)
            self.assertGreaterEqual(elapsed, observer.WINDOW - 0.01)
            off = device.publish_once(run, "OFF")
            expect(b, off.encode(), False)


if __name__ == "__main__":
    unittest.main()
