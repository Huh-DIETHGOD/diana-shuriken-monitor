#!/usr/bin/env python3
"""Single scheduled check of public SkyBlock markets. Uses no game credentials."""
import argparse
import fcntl
import getpass
import http.client
import json
import math
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import notify
import strategy as st

CONFIG = Path("/etc/diana-shuriken/config.json")
DATA = Path("/var/lib/diana-shuriken")
ELECTION = "https://api.hypixel.net/v2/resources/skyblock/election"
BAZAAR = "https://api.hypixel.net/v2/skyblock/bazaar"
SKYBZ = "https://api.skyblock.bz/api/all"
COFL = "https://sky.coflnet.com/api/bazaar/FAKE_SHURIKEN/history/week"
MAYOR = "https://sky.coflnet.com/api/mayor/"
JERRY = "https://hypixelskyblock.minecraft.wiki/w/Candidate_Jerry/Perkpocalypse/Year_{}?action=raw"
H = st.H


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, ValueError):
        raise ValueError(f"{path.name} 不是有效 JSON，请先检查文件") from None


def atomic(path, obj, owner=None):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
            if owner:
                os.fchown(f.fileno(), owner.st_uid, owner.st_gid)
                os.fchmod(f.fileno(), 0o640)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def check_config(cfg):
    def number(v, lo, hi, integer=False):
        return (type(v) in ((int,) if integer else (int, float))
                and lo <= v <= hi and math.isfinite(v))
    if not isinstance(cfg, dict):
        raise ValueError("配置须为 JSON 对象")
    notify.validate(cfg.get("notify"))
    for k, low, high, integer in [
        ("tax_pct", 0, 5, False), ("min_gap", 1, 10**10, False),
        ("fallback_rebuy", 1, 10**10, False), ("rotation_pct", 1, 100, False),
        ("position_units", 0, 10**9, True), ("batch_size", 1, 71680, True),
    ]:
        if not number(cfg.get(k), low, high, integer):
            raise ValueError("请检查配置字段 " + k)
    if not isinstance(cfg.get("sales"), dict):
        raise ValueError("sales 应为按届次记录的对象")
    for y, sale in cfg["sales"].items():
        if not (y.isdigit() and isinstance(sale, dict)
                and number(sale.get("price"), 0.1, 10**10)
                and number(sale.get("quantity"), 1, 10**9, True)):
            raise ValueError("sales 需包含数字届次、成交均价 price 及数量 quantity")
    return cfg


def send_test(channel):
    if channel["kind"] == "log":
        raise ValueError("目前仅记录日志，请先运行 --setup 设置方糖 SendKey")
    notify.send(channel, "Diana 飞镖监控测试",
                "Server酱通知通道测试。北京时间 " + st.fmt(time.time()) + "。本条不含交易信号。")
    print("Server酱已受理测试消息，请在手机确认收取。")


def setup(cfg):
    if os.geteuid() != 0 or not sys.stdin.isatty():
        raise RuntimeError("设置需要在 ECS 交互终端使用 sudo")
    key = getpass.getpass("输入方糖 Server酱 Turbo 的 SCT SendKey（隐藏输入，回车跳过）: ").strip()
    if not key:
        print("保留当前推送设置。")
        return
    channel = {"kind": "serverchan", "sendkey": key}
    notify.validate(channel)
    send_test(channel)
    cfg["notify"] = channel
    atomic(CONFIG, cfg, CONFIG.stat())
    print("推送设置已保存。")


def get(url, text=False, optional=False):
    # Only public market/clock data. The SendKey is never used for these requests.
    req = urllib.request.Request(url, headers={
        "User-Agent": "DianaShuriken/1.0 (personal market notifier)",
        "Accept": "text/plain" if text else "application/json"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                raw = resp.read(16*1024*1024+1)
            if len(raw) > 16*1024*1024:
                raise ValueError("响应过大")
            return raw.decode("utf-8") if text else json.loads(raw)
        except urllib.error.HTTPError as ex:
            reason = "HTTP " + str(ex.code)
            if 400 <= ex.code < 500:
                break
        except (OSError, ValueError, http.client.HTTPException) as ex:
            reason = type(ex).__name__
        if optional:
            break
        if attempt == 0:
            time.sleep(2)
    if optional:
        return None
    raise RuntimeError(f"获取 {url} 失败（{reason}），未产生买卖信号")


def fresh(d, now, age, label):
    if not isinstance(d, dict) or not d.get("success"):
        raise ValueError(label+" 响应异常")
    t = int(d["lastUpdated"])/1000
    if not -120 <= now-t <= age:
        raise ValueError(label+" 数据过期或 ECS 时钟错误，跳过")
    return int(t)


def cross_check(q, bz):
    if not isinstance(bz, list):
        return "skyblock.bz 暂不可用"
    try:
        i = next(x for x in bz if x["id"] == st.PRODUCT)
        bid, ask = float(i["sell_price"]), float(i["buy_price"])
        delta = max(abs(q["bid"]-bid)/q["bid"], abs(q["ask"]-ask)/q["ask"])
        if delta >= .05:
            return "skyblock.bz 偏差≥5%，请在游戏内复核"
        return f"skyblock.bz 交叉报价 {bid:,.1f} / {ask:,.1f}"
    except (StopIteration, ValueError, TypeError, KeyError):
        return "skyblock.bz 缺少有效报价"


def history_rows(rows, now):
    for row in rows if isinstance(rows, list) else []:
        try:
            t = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            ts = int(t.timestamp())
            bid, ask = float(row["sell"]), float(row["buy"])
            if now-8*24*H <= ts <= now and 0 < bid < ask < 10**10:
                yield [ts, bid, ask]
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            continue


def new_state():
    return {"cycles": {}, "sent": {}, "history": []}


def analyse(cfg, state, now):
    # Each two-hour interval stores at most one observation. Prefer the local book.
    with ThreadPoolExecutor(max_workers=4) as pool:
        elec, market, check, old = (
            pool.submit(get, ELECTION), pool.submit(get, BAZAAR),
            pool.submit(get, SKYBZ, optional=True), pool.submit(get, COFL, optional=True))
        e, m, bz, history = (x.result() for x in (elec, market, check, old))
    fresh(e, now, 2*H, "选举")
    ts = fresh(m, now, 10*60, "Bazaar")
    q = st.quote(m["products"][st.PRODUCT], cfg["batch_size"])
    q.update(time=ts, cross=cross_check(q, bz))
    hist = {x[0]//(2*H):x for x in history_rows(history, now)}
    hist.update({x[0]//(2*H):x for x in state["history"] if now-30*24*H < x[0] <= now})
    hist[ts//(2*H)] = [ts, q["bid"], q["ask"]]
    state["history"] = sorted(hist.values())
    state["sent"] = {k:v for k,v in state["sent"].items() if v > now-60*24*H}
    mayor = e["mayor"]
    y = int(mayor["election"]["year"])
    state["cycles"] = {k:v for k,v in state["cycles"].items() if int(k.split("-")[0]) >= y-10}
    if st.start(y) <= now < st.start(y)+72*H and str(y-1) not in state["cycles"]:
        previous = get(MAYOR+str(y-1), optional=True)
        if isinstance(previous, dict) and previous.get("year") == y-1:
            state["cycles"][str(y-1)] = {"active":bool(st.active(previous.get("winner") or {}))}
    windows = []
    phase = st.active(mayor)
    desc = "Diana "+phase if phase else "无常规神话节"
    if mayor.get("name") == "Jerry" and any(p.get("name") == "Perkpocalypse"
                                           for p in mayor.get("perks") or []):
        raw = get(JERRY.format(y+1), text=True, optional=True)
        windows = st.jerry_windows(y, raw or "")
        if not windows:
            desc = "Jerry 当届时刻未核实，不作轮换信号"
        elif any(a <= now < b for a,b in windows):
            desc = "Jerry 的 Diana 轮换"
    state["status"] = (f"第 {y} 届 · {desc} · 本届结束 {st.fmt(st.start(y+1))} 北京时间\n"
                       f"{st.fmt(ts)} 北京时间 · {st.summary(q)}\n{q['cross']}")
    event = st.evaluate(cfg, state, e, q, now, windows)
    if event:
        key, title, body = event
        return key, title, body+"\n\n"+q["cross"]+"。"
    return None


def run(cfg, folder, now, preview=False):
    path = folder/"state.json"
    state = load_json(path) if path.exists() else new_state()
    channel = cfg["notify"]["kind"]
    if state.get("channel") != channel:
        # Log-only alerts should not silence the first real phone notification.
        state["sent"] = {}
        for cycle in state["cycles"].values():
            cycle.pop("sell", None)
        state["channel"] = channel
    signal = analyse(cfg, state, now)
    print(state["status"])
    if preview:
        print("仅预览，未发送或写入交易状态。")
        if signal:
            print(signal[1], signal[2])
        else:
            print("当前无新信号。")
        return
    if signal:
        key, title, body = signal
        # Do not commit a new signal or dedup marker on API failure.
        until = folder/"cooldown.json"
        if channel == "serverchan" and until.exists():
            pause = load_json(until)["until"]
            if pause > now:
                print("Server酱限流，推送暂停至北京时间", st.fmt(pause))
                return
        try:
            notify.send(cfg["notify"], title, body)
        except notify.RateLimited:
            atomic(until, {"until": max(now, int(time.time())) + 24*H})
            raise
        state["sent"][key] = now
        state["last_signal"] = f"{st.fmt(now)} {key} · {title} ({channel})"
        atomic(path, state)
        with (folder/"alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(time=now,key=key,title=title,body=body,channel=channel),
                               ensure_ascii=False)+"\n")
        print(title, body)
    else:
        atomic(path, state)
        print("当前无新信号。")


def main():
    p = argparse.ArgumentParser(description="Diana 飞镖监控，默认执行一次正式检查")
    mode = p.add_mutually_exclusive_group()
    for name, help_text in (("check","仅预览一次"),("status","最近一次成功检查"),
                            ("setup","设置并测试 Server酱"),("test-notify","测试现有通知")):
        mode.add_argument("--"+name, action="store_true", help=help_text)
    args = p.parse_args()
    os.umask(0o077)
    raw = load_json(CONFIG)
    if args.setup:
        if not isinstance(raw, dict):
            raise ValueError("配置须为 JSON 对象")
        return setup(check_config(dict(raw, notify={"kind": "log"})))
    cfg = check_config(raw)
    if args.test_notify:
        return send_test(cfg["notify"])
    if args.status:
        print("当前通知通道",cfg["notify"]["kind"])
        if not (DATA/"state.json").exists():
            print("暂无成功检查记录，请检查 journalctl。")
            return
        state = load_json(DATA/"state.json")
        print(state["status"], "\n最近提醒",state.get("last_signal","无"))
        return
    with (DATA/".lock").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("另一次检查正在执行，跳过本次。")
            return
        run(cfg, DATA, int(time.time()), args.check)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit("检查失败 · "+str(exc))
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError):
        sys.exit("数据结构异常，请核对配置、状态和上游接口。")
