"""Diana 的任期、行情及提醒规则。所有计算均使用传入的时间和样本。"""
import math
import re
from datetime import datetime, timedelta, timezone
from statistics import median

H = 3600
TERM = 124 * H
BJ = timezone(timedelta(hours=8))
RITUAL = "Mythological Ritual"
PRODUCT = "FAKE_SHURIKEN"


def fmt(t):
    return datetime.fromtimestamp(t, BJ).strftime("%Y-%m-%d %H:%M")


def start(year):
    # Hypixel election.year is the year voting started, not the year of inauguration.
    return 1560275700 + int(year) * TERM + 88 * 1200


def active(mayor):
    if mayor.get("name") == "Diana" and any(
        p.get("name") == RITUAL for p in mayor.get("perks") or []
    ):
        return "市长"
    deputy = mayor.get("minister") or {}
    if deputy.get("name") == "Diana" and (deputy.get("perk") or {}).get("name") == RITUAL:
        return "部长"
    return None


def likely(current):
    # Require a visible lead over the next candidate and the correct minister perk.
    rows = sorted((current or {}).get("candidates") or [],
                  key=lambda r: r.get("votes") or 0, reverse=True)
    if len(rows) < 3 or sum(r.get("votes") or 0 for r in rows) < 10000:
        return None
    for i, r in enumerate(rows[:2]):
        if r.get("name") != "Diana":
            continue
        if i and rows[0].get("name") in ("Scorpius", "Jerry", "Derpy", "Aura", "Dante"):
            continue
        if (r.get("votes") or 0) < 1.10 * (rows[i + 1].get("votes") or 0):
            continue
        if any(p.get("name") == RITUAL and (not i or p.get("minister") is True)
               for p in r.get("perks") or []):
            return "市长" if not i else "部长"
    return None


def jerry_windows(year, raw):
    """Use only the rotation published for this particular SkyBlock year."""
    if not re.search(r"\|\s*year\s*=\s*" + str(year + 1) + r"\b", raw, re.I):
        return []
    slots = {int(k): v for k, v in re.findall(r"\|\s*mayor(\d+)\s*=\s*(\w+)", raw, re.I)}
    n = len(slots)
    if not (4 <= n <= 15 and set(slots) == set(range(1, n + 1))
            and len(set(slots.values())) == n and "Diana" in slots.values()):
        return []
    skip = set()
    strike = re.search(r"\|\s*strike\s*=\s*([^|}\n]*)", raw, re.I)
    if strike:
        for part in strike.group(1).split(","):
            part = part.strip()
            if not part:
                continue
            if not re.fullmatch(r"\d{1,2}(?:\s*-\s*\d{1,2})?", part):
                return []
            values = list(map(int, part.split("-")))
            skip.update(range(values[0], values[-1] + 1))
    t = start(year)
    return [(t+i*6*H, min(t+(i+1)*6*H, t+TERM)) for i in range(21)
            if i+1 not in skip and slots[i % n + 1] == "Diana"]


def quote(product, n):
    """Public API: sell_summary contains existing bids, buy_summary contains asks."""
    def read(key, reverse):
        rows = sorted([(float(r["pricePerUnit"]), int(r["amount"]))
                       for r in product[key] if int(r["amount"]) > 0], reverse=reverse)
        if not rows or not all(math.isfinite(p) and p > 0 for p, _ in rows):
            raise ValueError("盘口缺失或价格无效")
        return rows
    bids, asks = read("sell_summary", True), read("buy_summary", False)
    bid, ask = bids[0][0], asks[0][0]
    if bid >= ask:
        raise ValueError("买卖盘交叉，稍后重试")
    left, total = n, 0
    for p, size in bids:
        take = min(left, size)
        total += p * take
        left -= take
        if not left:
            break
    return dict(bid=bid, ask=ask, avg=total/n if not left else None, n=n,
                depth=sum(size for p, size in bids if p >= bid*.99),
                wall=sum(size for p, size in asks if p <= ask*1.005),
                top=bids[0][1])


def summary(q):
    sample = (f"{q['n']} 枚即卖均价约 {q['avg']:,.1f}" if q["avg"] is not None
              else f"可见深度不足 {q['n']} 枚")
    return (f"买一/即卖 {q['bid']:,.1f}（{q['top']:,} 枚），卖一/即买 {q['ask']:,.1f}。"
            f"\n\n买一往下 1% 有 {q['depth']:,} 枚，卖一往上 0.5% 有 {q['wall']:,} 枚。{sample}。")


def baseline(cfg, history, t):
    # Price before candidates were public. Never infer a cost from the player's net worth.
    a = [ask for ts, bid, ask in history if t-168*H <= ts < t-93*H]
    return (median(a), "选前即买中位") if len(a) >= 6 else (cfg["fallback_rebuy"], "配置假设")


def money(sell, rate, buy):
    return f"{(sell*(1-rate)-buy)/1000:+.2f}M"


def filled(cfg, state, y):
    """Weighted gross fill for one uninterrupted run, including consecutive terms."""
    cost = count = 0
    while True:
        order = cfg["sales"].get(str(y))
        if order:
            cost += order["price"] * order["quantity"]
            count += order["quantity"]
        if not state["cycles"].get(str(y), {}).get("continued"):
            break
        y -= 1
    return {"quantity": count, "price": cost/count} if count else {}


def sell_plan(cfg, state, q, y, who, now, t, end, rate, short=False):
    key = str(y) if not short else f"{y}-J{int((t-start(y))/H)}"
    record = state["cycles"].setdefault(key, {})
    hist = state["history"]
    if "base" not in record:
        record["base"], record["source"] = baseline(cfg, hist, t)
    base = record["base"]
    remaining = (end-now)/H
    ref = round(q["ask"]-.1, 1)
    floor = math.ceil((base+cfg["min_gap"])/(1-rate))
    edge = ref*(1-rate)-base
    feasible = q["avg"] is not None and q["avg"] >= q["bid"]*.98 and ref > q["bid"]
    held = cfg["position_units"]
    qty = int(held*cfg["rotation_pct"]/100)
    sale = filled(cfg, state, y)
    left = max(0, qty-sale.get("quantity", 0))
    batch = min(q["n"], left) if held else q["n"]
    size = (f"轮换上限 {qty:,} 枚，按已录入数量还可卖 {left:,} 枚" if held
            else f"轮换不超过总持仓 {cfg['rotation_pct']:g}%")
    first = record.get("sell")
    eligible = edge >= cfg["min_gap"] and feasible and batch > 0
    if short:
        # Historical Jerry rotations rarely cover even the spread. Require net immediate edge.
        eligible = eligible and q["avg"]*(1-rate)-base >= cfg["min_gap"]
        if not eligible:
            return None
        stage, label = "short", "Jerry 短时机会"
        batch = min(batch, 100)
    elif remaining <= 24:
        stage, label = "tail", "尾段复核"
    elif first and ref >= first*1.12 and eligible:
        stage, label = "rise", "卖价较首个信号上涨至少 12%"
    elif first and ref <= first*.88:
        stage, label = "risk", "卖价较首个信号下跌至少 12%"
        eligible = False
    elif not first and eligible:
        stage, label = "sell", "分批挂卖窗口"
    else:
        return None
    if eligible:
        record.setdefault("sell", ref)
        action = f"可先挂 {batch:,} 枚，参考 {ref:,.1f}，成交再挂。{size}。"
    else:
        action = "暂停加挂，保留底仓。价差不足、轮换额度用完或深度不足时不追单。"
    cap = math.floor(ref*(1-rate)-cfg["min_gap"])
    body = (f"第 {y} 届 {who}，预计 {fmt(end)} 结束。{action}\n\n"
            f"假设挂卖 {ref:,.1f}，按{record['source']} {base:,.0f} 接回，每千枚净差 "
            f"{money(ref, rate, base)}。保留每枚 {cfg['min_gap']:,} 净差需卖到 {floor:,}。"
            f"若按该挂价成交，接回上限 {cap:,}。")
    return key+"-"+stage, label, body


def evaluate(cfg, state, election, q, now, windows=None):
    """Return (deduplication key, title, body) or None. No selling or buying."""
    mayor = election["mayor"]
    y = int(mayor["election"]["year"])
    t, end = start(y), start(y+1)
    if not t <= now < end:
        raise ValueError("任期与系统时钟不一致，请核对 ECS 时间或等待官方数据刷新")
    who = active(mayor)
    rate = cfg["tax_pct"]/100
    if any("QUAD TAX" in p["name"].upper() for p in mayor.get("perks") or []):
        rate *= 4
    cycles, hist = state["cycles"], state["history"]
    current = election.get("current") or {}
    prospect = likely(current) if current.get("year") == y+1 else None
    event = None
    if who:
        rec = cycles.setdefault(str(y), {})
        rec["active"] = True
        if (cycles.get(str(y-1)) or {}).get("active"):
            rec["continued"] = True
            for k in ("base", "source", "sell"):
                if k not in rec and k in cycles[str(y-1)]:
                    rec[k] = cycles[str(y-1)][k]
        if not (prospect and end-now <= 24*H):
            event = sell_plan(cfg, state, q, y, "Diana "+who, now, t, end, rate)
    else:
        for a,b in windows or []:
            if a <= now < b:
                event = sell_plan(cfg, state, q, y, "Jerry 轮换", now, a, b, rate, True)
                break
        prev = str(y-1)
        prior = cycles.get(prev, {})
        sale = filled(cfg, state, y-1)
        hours = (now-t)/H
        if (not event and (prior.get("active") or sale) and 6 <= hours < 72
                and prev+"-rebuy" not in state["sent"]):
            # Use the trader's own stated fill, otherwise label the sale as hypothetical.
            seen = [ask for ts,bid,ask in hist if t-76*H <= ts < t-28*H]
            price = sale["price"] if sale else prior.get("sell") or (median(seen) if seen else None)
            if price:
                cap = math.floor(price*(1-rate)-cfg["min_gap"])
                net = price*(1-rate)-q["ask"]
                ok = q["ask"] <= cap and (hours >= 12 or net >= 2*cfg["min_gap"])
                if ok or (hours >= 48 and prev+"-wait" not in state["sent"]):
                    saved = "录入卖价" if sale else "假设卖价（未确认成交）"
                    act = ("仅对已售数量分批接回，先试不超过已售数量的 1/3。" if ok
                           else "暂不追价，保留现金，等待下一次机会。")
                    text = (f"第 {prev} 届结束 {hours:.0f} 小时。{saved} {price:,.1f}，接回上限 "
                            f"{cap:,}。按即买 {q['ask']:,.1f}，每千枚净差 "
                            f"{money(price, rate, q['ask'])}。{act}\n\n"
                            "先核对实际卖出均价与可买数量。上限按实际均价扣税后再减最低净差计算。")
                    event = (prev+("-rebuy" if ok else "-wait"), "节后可接回" if ok else "节后暂缓接回", text)
        if not event and prospect and 6*H <= end-now <= 87*H:
            # Alert only for a below-baseline entry, never on candidacy alone.
            base, source = baseline(cfg, hist, end)
            if q["ask"] <= base:
                price = round(q["bid"]+.1, 1)
                floor = math.ceil((price+cfg["min_gap"])/(1-rate))
                event = (f"{y+1}-pre", "选前低价窗口",
                         f"第 {y+1} 届 Diana 暂列{prospect}，有神话节特权，选举尚未结束。"
                         f"预计 {fmt(end)} 揭晓。{source} {base:,.0f}，仅有缺仓时才考虑挂买 "
                         f"{price:,.1f}。目标卖价至少 {floor:,}，每千枚净差 "
                         f"{money(floor, rate, price)}。选情反转即撤未成交单。")
        if not event and not prospect and f"{y+1}-pre" in state.get("sent", {}) and current.get("candidates"):
            event = (f"{y+1}-reverse","选情出现变化","此前的选前机会失效，撤销基于本届神话节预期的未成交买单。")
        if not event and f"{y}-pre" in state.get("sent", {}) and hours < 12:
            event = (f"{y}-cancel","神话节未开启","正式任期没有激活神话节，暂停按本届预期收货。")
    if not event:
        return None
    key, title, text = event
    if key in state.get("sent", {}):
        return None
    return key, f"Diana 飞镖 · {title}", (f"Extremely Real Shuriken · {fmt(q['time'])} 北京时间\n\n"
            f"{summary(q)}\n\n{text}\n\n按 {100*rate:g}% 卖出税估算，未计滑点。仅提示，不自动交易。")
