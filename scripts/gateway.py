"""可选的串口行接入口。仅接收 ON / OFF，固定在启动时选中的实验。"""
import argparse
import http.client
import json
import sys

from scripts.station import running


def send(port, token, run, line):
    state = line.strip()
    if state not in ("ON", "OFF"):
        raise ValueError("每行必须是 ON 或 OFF。")
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        data = json.dumps({"op": "serial", "run": run, "state": state})
        connection.request("POST", "/api/action", data,
                           {"Content-Type": "application/json", "X-Lab-Token": token})
        response = connection.getresponse()
        body = json.loads(response.read(16384))
        if response.status != 200:
            raise RuntimeError(body.get("message", "未能上报。"))
        return body["message"]
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", nargs="?", choices=["ON", "OFF"], help="省略时持续读取标准输入")
    args = parser.parse_args()
    try:
        session = running()
        if not session:
            raise RuntimeError("请先启动实验站。")
        record, status = session
        port, run = record["port"], status["active"]
        info = call_session(port)
        if info["service_id"] != record["id"]:
            raise RuntimeError("服务已切换，请重新启动接入口。")
        print(f"接入 R{run:02d}，每行一个 ON 或 OFF，Ctrl+C 结束。", flush=True)
        for line in [args.state] if args.state else sys.stdin:
            if not line.strip():
                continue
            try:
                print(send(port, info["token"], run, line), flush=True)
            except ValueError:
                print("已忽略不符合约定的输入。", file=sys.stderr)
        return 0
    except KeyboardInterrupt:
        return 0
    except (RuntimeError, OSError, ValueError, http.client.HTTPException) as exc:
        print(f"接入口已停止：{exc}", file=sys.stderr)
        return 1


def call_session(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/api/session")
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError("无法取得本机服务会话。")
        return json.loads(response.read(32768))
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
