"""Send one Diana alert. The caller handles storage, deduplication and retries."""

import http.client
import json
import re
import ssl


class RateLimited(RuntimeError):
    """Pause automated sends until the service's 24-hour cooldown elapses."""


def _target(key):
    # Only the two documented HTTPS destinations can receive a SendKey.
    # https://sct.ftqq.com/docs/integrations/python/
    if isinstance(key, str):
        if re.fullmatch(r"SCT[A-Za-z0-9_-]+", key):
            return "sctapi.ftqq.com", f"/{key}.send"
        match = re.fullmatch(r"sctp([0-9]+)t[A-Za-z0-9_-]+", key)
        if match:
            return f"{match[1]}.push.ft07.com", f"/send/{key}.send"
    raise ValueError("notify.sendkey 格式错误。微信请填写 Server酱 Turbo 的 SCT 密钥。")


def validate(cfg: dict) -> None:
    if not isinstance(cfg, dict) or cfg.get("kind") not in ("log", "serverchan"):
        raise ValueError("notify.kind 只能为 log 或 serverchan。")
    if cfg["kind"] == "serverchan":
        _target(cfg.get("sendkey"))


def send(cfg: dict, title: str, body: str) -> None:
    """Return on local-only mode or API acceptance. Never echo a secret URL."""
    validate(cfg)
    if cfg["kind"] == "log":
        return
    host, path = _target(cfg["sendkey"])
    title = " ".join(title.split())[:32]
    if not title:
        raise ValueError("推送标题不能为空。")
    data = json.dumps({"title": title, "desp": body}, ensure_ascii=False).encode("utf-8")
    # http.client verifies TLS, does not follow redirects and performs no retries.
    try:
        conn = http.client.HTTPSConnection(host, timeout=15, context=ssl.create_default_context())
        try:
            conn.request("POST", path, data, {"Content-Type": "application/json; charset=utf-8"})
            response = conn.getresponse()
            status = response.status
            raw = response.read(65537)
        finally:
            conn.close()
    except (OSError, ValueError, http.client.HTTPException):
        raise RuntimeError("连接 Server酱失败，请检查网络、系统时间和 CA 证书。") from None

    if status == 429:
        raise RateLimited("Server酱 HTTP 429。请停止推送 24 小时以解除 IP 限流。")
    if status != 200:
        raise RuntimeError(f"Server酱 HTTP {status}，请检查服务状态或调用额度。")
    try:
        reply = json.loads(raw) if len(raw) <= 65536 else None
    except (ValueError, RecursionError):
        reply = None
    code = reply.get("code") if isinstance(reply, dict) else None
    if type(code) is not int:
        raise RuntimeError("Server酱未返回有效的推送结果。")
    if code == 429:
        raise RateLimited("Server酱 错误码 429。请停止推送 24 小时以解除 IP 限流。")
    if code != 0:
        raise RuntimeError(f"Server酱拒绝推送（错误码 {code}），请检查密钥、额度和推送日志。")
