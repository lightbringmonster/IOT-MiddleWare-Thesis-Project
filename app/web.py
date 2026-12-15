"""实验站 HTTP 入口。所有 GET 均为只读，写操作只接受来自本机的 JSON。"""
import csv
import io
import logging
import re
import secrets

import mysql.connector
from flask import Flask, Response, jsonify, render_template, request, stream_with_context
from werkzeug.exceptions import HTTPException

from app.events import KINDS, SCENARIOS, STORE_ERRORS, label, now
from app.lab import LabError
from app.scenarios import guide

LOG = logging.getLogger(__name__)


def positive_id(name, default=None):
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    if not re.fullmatch(r"[1-9][0-9]{0,16}", raw):
        raise LabError("编号格式无效。")
    return int(raw)


def filters():
    who = request.args.get("who", "")
    kind = request.args.get("kind", "")
    if who and not re.fullmatch("[A-Z]", who):
        raise LabError("监控端编号无效。")
    if kind and kind not in KINDS:
        raise LabError("事件类型无效。")
    return who, kind


def csv_line(values):
    text = io.StringIO()
    safe = []
    for value in values:
        item = "" if value is None else str(value)
        if item.lstrip().startswith(("=", "+", "-", "@")):
            item = "'" + item
        safe.append(item)
    csv.writer(text).writerow(safe)
    return text.getvalue()


def create_app(lab, broker_ready, *, control=None, service_id="test"):
    app = Flask(__name__)
    app.config.update(TRUSTED_HOSTS=["127.0.0.1", "localhost"], MAX_CONTENT_LENGTH=2048)
    token = secrets.token_hex(24)

    @app.before_request
    def local_only():
        if request.remote_addr != "127.0.0.1":
            raise LabError("仅供本机使用。", 403)
        if request.method == "POST":
            if request.headers.get("Origin") not in (None, request.host_url.rstrip("/")):
                raise LabError("请求来源无效。", 403)
            if request.path != "/_control" and not secrets.compare_digest(
                request.headers.get("X-Lab-Token", "").encode(), token.encode()
            ):
                raise LabError("页面已过期，请刷新后再操作。", 403)
            if not request.is_json:
                raise LabError("请使用 JSON 提交数据。", 415)

    @app.after_request
    def local_headers(response):
        response.headers.update({
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            ),
        })
        return response

    def system():
        return dict(lab.status(), broker=broker_ready(), clock=now(), service_id=service_id)

    @app.get("/")
    def index():
        return render_template("index.html", token=token)

    @app.get("/api/session")
    def session_info():
        return jsonify(token=token, scenes=guide(), names=SCENARIOS, kinds=KINDS, **system())

    @app.get("/api/status")
    def status():
        info = system()
        try:
            lab.store.last()
        except STORE_ERRORS:
            return jsonify(**info, database=False), 503
        return jsonify(**info, database=True)

    @app.get("/api/runs")
    def runs():
        return jsonify(**lab.store.runs(positive_id("before")), active=lab.active)

    @app.get("/api/snapshot")
    def snapshot():
        who, kind = filters()
        with lab.lock:
            run = positive_id("run", lab.active)
            try:
                data = lab.store.read(run, who, kind, positive_id("before"))
            except LookupError as exc:
                raise LabError("未找到该实验。", 404) from exc
            return jsonify(**data, system=system(), database=True)

    @app.post("/api/action")
    def action():
        data = request.get_json()
        if not isinstance(data, dict):
            raise LabError("请求格式无效。")
        with lab.lock:
            message = lab.execute(data)
            return jsonify(message=message, active=lab.active)

    @app.get("/api/export")
    def export():
        if set(request.args) - {"run", "who", "kind"}:
            raise LabError("导出仅支持实验编号、监控端和事件类型。")
        run = positive_id("run", lab.active)
        who, kind = filters()
        if run > lab.active:
            raise LabError("未找到该实验。", 404)
        rows = lab.store.export(run, who, kind)
        first = next(rows, None)  # 在返回 HTTP 头之前检查连接。
        def output():
            yield "\ufeff" + csv_line(["事件编号", "实验", "类型", "监控端", "客户端标识", "主题",
                                        "状态", "来源", "设备上报时间", "记录时间", "RETAIN", "QoS",
                                        "字节数", "消息正文", "说明"])
            try:
                current = first
                while current is not None:
                    e = current
                    yield csv_line([e["id"], label(run), KINDS[e["kind"]], e["who"], e["client_id"],
                                    e["topic"], e["state"], e["source"], e["reported_at"], e["stamp"],
                                    e["flag"], e["qos"], e["size"], e["body"], e["detail"]])
                    current = next(rows, None)
            finally:
                rows.close()
        return Response(stream_with_context(output()), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename={label(run)}-events.csv"})

    if control is not None:
        @app.post("/_control")
        def system_control():
            if request.headers.get("Origin") is not None:
                raise LabError("仅接受启动脚本的管理请求。", 403)
            return jsonify(message=control(request.headers.get("X-Control-Key", ""), request.get_json()))

    @app.errorhandler(LabError)
    def lab_error(exc):
        return jsonify(message=str(exc)), exc.status

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return jsonify(message="请求地址、方法或数据格式不正确。"), exc.code

    def store_error(exc):
        LOG.warning("数据库请求失败（%s）", type(exc).__name__)
        return jsonify(message="MySQL 暂不可用，无法查询历史。请检查本机数据库。", database=False,
                       system=system()), 503

    for error in (mysql.connector.Error, OSError):
        app.register_error_handler(error, store_error)

    @app.errorhandler(Exception)
    def error(exc):
        LOG.exception("处理请求失败")
        return jsonify(message="服务处理出错，请检查本地运行日志。"), 500

    return app
