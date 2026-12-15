"""Hourly live-account PnL. Paper fills and public tape are not used."""
import hashlib
import hmac
import json
import os
import time
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .market import D, REST

MISSING = "未核实"
BEIJING = timezone(timedelta(hours=8))
BASIS = "净 PnL = 已实现 + 未实现 + 开仓以来已结算 Funding − 开仓以来手续费 + 返佣。括号内是相对成交额的 bp。未实现变动只相对上次快照。权益变化不计入。"
HEADER = ("市场", "已实现", "未实现", "未实现变动", "已结算 Funding", "手续费", "返佣", "净 PnL", "持仓", "买入", "卖出", "双边")
VOLUME_BASIS = "买入、卖出、双边和手续费按持仓开仓以来的实盘成交计算。本窗口没有新成交时，不把开仓手续费和开仓成交额写成 0。"
SNAPSHOT = "live_account_snapshot.json"


def _money(value, signed=True, whole=False):
    if value is None:
        return MISSING
    number = D(value)
    if number == 0:
        return "$0"
    magnitude = abs(number)
    if whole:
        text = f"{magnitude:,.0f}"
    elif magnitude < D("0.01"):
        text = f"{magnitude:.3f}".rstrip("0").rstrip(".")
    else:
        text = f"{magnitude:,.2f}"
    if signed:
        return f"{'+' if number > 0 else '-'}${text}"
    return f"${text}"


def _stamp(value):
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _clock(when):
    return when.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M 北京时间")


def _mask(key_id):
    if not key_id:
        return "未配置"
    return f"ondoKeyId_…{key_id[-4:]}"


def _signed_get(path, params, key_id, secret):
    query = urlencode(params) if params else ""
    request_path = path + (("?" + query) if query else "")
    timestamp = str(int(time.time() * 1000))
    payload = timestamp + "GET" + request_path
    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    request = Request(REST + request_path, headers={
        "Accept": "application/json",
        "User-Agent": "ondo-reward-mm/0.1 (read-only account)",
        "ONDO-KEY-ID": key_id,
        "ONDO-TIMESTAMP": timestamp,
        "ONDO-SIGN": signature,
    })
    with urlopen(request, timeout=15) as response:
        data = json.load(response)
    if data.get("success") is not True:
        raise RuntimeError("ondo read rejected")
    return data


def _pages(get, path, params):
    items = []
    cursor = None
    for _ in range(30):
        query = dict(params)
        if cursor:
            query["cursor"] = cursor
        page = get(path, query)
        batch = page.get("result")
        if not isinstance(batch, list):
            return None
        items.extend(batch)
        cursor = (page.get("pageInfo") or {}).get("nextCursor")
        if not cursor:
            return items
    return None


def _credentials():
    from .notify import load_dotenv
    roots = (Path.cwd(), Path(__file__).resolve().parents[2])
    for root in roots:
        load_dotenv(root / ".env")
    key_id = os.environ.get("ONDO_KEY_ID", "").strip()
    secret = os.environ.get("ONDO_API_SECRET", "").strip()
    strategy = os.environ.get("ONDO_STRATEGY_NAME", "").strip() or MISSING
    return key_id, secret, strategy


def _read(now, get):
    start = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    params = {"startTime": str(int(start.timestamp() * 1000)), "endTime": str(int(now.timestamp() * 1000)), "limit": "200"}
    found = {}
    alerts = []
    names = (
        ("balance", "/v1/perps/balance", {}, "余额"),
        ("positions", "/v1/perps/positions", {}, "持仓"),
        ("fills", "/v1/perps/fills", params, "成交"),
        ("funding", "/v1/perps/funding_fees", params, "资金费"),
    )
    for key, path, query, label in names:
        try:
            if key in {"fills", "funding"}:
                found[key] = _pages(get, path, query)
            else:
                result = get(path, query).get("result")
                found[key] = result
        except (OSError, ValueError, RuntimeError, TypeError, KeyError):
            found[key] = None
        if found[key] is None:
            alerts.append(f"{label}读取失败，相关项目未核实")
    try:
        found["history"] = _pages(get, "/v1/perps/fills", {"limit": "200"})
    except (OSError, ValueError, RuntimeError, TypeError, KeyError):
        found["history"] = None
    if found["history"] is None:
        alerts.append("历史成交读取失败，开仓手续费未核实")
    if not isinstance(found["positions"], list):
        found["positions"] = None if found["positions"] is None else None
        if found["positions"] is None and not any(item.startswith("持仓") for item in alerts):
            alerts.append("持仓读取失败，相关项目未核实")
    if found.get("fills") == []:
        try:
            latest = get("/v1/perps/fills", {"limit": "1"}).get("result") or []
        except (OSError, ValueError, RuntimeError, TypeError, KeyError):
            latest = []
        if latest:
            fill = latest[0]
            when = _stamp(fill.get("time"))
            side = {"buy": "买入", "sell": "卖出"}.get(fill.get("side"), "方向未核实")
            market = str(fill.get("market") or "").split("-")[0]
            when_text = _clock(when) if when else "时间未核实"
            cost = fill.get("filledCost")
            cost_text = _money(D(cost), signed=False) if cost not in (None, "") else MISSING
            alerts.append(f"本窗口没有新成交。开仓成交是 {when_text} {market} {side} {cost_text}，手续费按这笔计入")
    return found, alerts


def _sum(rows, field):
    total = D(0)
    for row in rows:
        if field not in row or row[field] is None or row[field] == "":
            return None
        total += D(row[field])
    return total


def _qty(position):
    if "netQuantity" not in position or position["netQuantity"] in (None, ""):
        return None
    quantity = D(position["netQuantity"])
    direction = position.get("direction")
    if direction == "short":
        return -abs(quantity)
    if direction == "long":
        return abs(quantity)
    if direction == "neutral":
        return D(0)
    return None


def _position_text(position, previous_qty):
    if position is None:
        text = "无"
        current = D(0)
    else:
        current = _qty(position)
        if current is None:
            return MISSING, None
        side = {"long": "多", "short": "空", "neutral": "平"}.get(position.get("direction"), position.get("direction") or MISSING)
        text = f"{side} {position.get('netQuantity')}"
    if previous_qty is None:
        return text, None
    delta = current - D(previous_qty)
    if delta == 0:
        return text, D(0)
    return f"{text} ({delta:+})", delta


def _sided(fills):
    buy = sell = D(0)
    for fill in fills:
        side = fill.get("side")
        if "filledCost" not in fill or fill["filledCost"] in (None, "") or side not in {"buy", "sell"}:
            return None, None, None
        cost = D(fill["filledCost"])
        if side == "buy":
            buy += cost
        else:
            sell += cost
    return buy, sell, buy + sell


def _cost(amount, notional, signed=True):
    text = _money(amount, signed=signed)
    if amount is None or D(amount) == 0 or notional in (None, 0):
        return text
    bps = abs(D(amount)) / D(notional) * D(10000)
    return f"{text} ({bps:.2f} bp)"


def _window_fills(fills, market, start, end):
    if fills is None:
        return None
    mine = []
    for fill in fills:
        if fill.get("market") != market:
            continue
        when = _stamp(fill.get("time"))
        if when is None or not start <= when < end:
            return None
        mine.append(fill)
    return mine


def _open_fills(history, position):
    if not position or not position.get("openingFillId") or history is None:
        return None
    opening = next((fill for fill in history if fill.get("id") == position.get("openingFillId")), None)
    opened = _stamp(opening.get("time")) if opening else None
    if opened is None:
        return None
    selected = []
    for fill in history:
        if fill.get("market") != position.get("market"):
            continue
        when = _stamp(fill.get("time"))
        if when is None or when < opened:
            continue
        selected.append(fill)
    return selected


def _blank(label, values):
    realized, change, settled, fees, rebates, unrealized, buy, sell, total = values
    parts = (realized, unrealized, settled, fees, rebates)
    net = None if any(part is None for part in parts) else realized + unrealized + settled - fees + rebates
    return dict(
        market=label, symbol="", realized=_money(realized), unrealized=_money(unrealized), change=_money(change),
        funding=_cost(settled, total), fees=_cost(-fees, total) if fees is not None else MISSING,
        rebates=_cost(rebates, total),
        net=_money(net), position="各市场" if unrealized is not None else MISSING,
        buy=_money(buy, signed=False, whole=True), sell=_money(sell, signed=False, whole=True),
        total=_money(total, signed=False, whole=True), net_value=net, position_delta=None, save=None,
    )


def _row(market, fills, funding, position, positions_ok, previous, window_start, window_end, history=None):
    prior = (previous or {}).get("markets", {}).get(market, {})
    if position and position.get("openingFillId"):
        mine = _open_fills(history, position)
    else:
        mine = _window_fills(fills, market, window_start, window_end)
    if mine is None:
        realized = fees = rebates = buy = sell = total = None
    else:
        realized, fees, rebates = (_sum(mine, name) for name in ("pnl", "fee", "feeRebate"))
        buy, sell, total = _sided(mine)
    if position and position.get("netFundingSinceNeutral") not in (None, ""):
        settled = D(position["netFundingSinceNeutral"])
    elif funding is None:
        settled = None
    else:
        mine = []
        verified = True
        for item in funding:
            if item.get("market") != market:
                continue
            when = _stamp(item.get("time"))
            if when is None or not window_start <= when < window_end:
                verified = False
                break
            mine.append(item)
        settled = _sum(mine, "amount") if verified else None
    if not positions_ok:
        unrealized = None
        held, moved = MISSING, None
    else:
        unrealized = D(position["unrealizedPnl"]) if position and position.get("unrealizedPnl") not in (None, "") else (D(0) if position is None else None)
        held, moved = _position_text(position, prior.get("quantity") if "quantity" in prior else None)
    opening = prior.get("unrealized")
    change = None if unrealized is None or opening is None else unrealized - D(opening)
    parts = (realized, unrealized, settled, fees, rebates)
    net = None if any(part is None for part in parts) else realized + unrealized + settled - fees + rebates
    return dict(
        market=market.split("-")[0],
        symbol=market,
        realized=_money(realized),
        unrealized=_money(unrealized),
        change=_money(change),
        funding=_cost(settled, total),
        fees=_cost(-fees, total) if fees is not None else MISSING,
        rebates=_cost(rebates, total),
        net=_money(net),
        position=held,
        buy=_money(buy, signed=False, whole=True),
        sell=_money(sell, signed=False, whole=True),
        total=_money(total, signed=False, whole=True),
        realized_value=realized, change_value=change, funding_value=settled, fee_value=fees, rebate_value=rebates,
        unrealized_value=unrealized, buy_value=buy, sell_value=sell, total_value=total,
        net_value=net,
        position_delta=moved,
        save=None if unrealized is None or held == MISSING else {
            "unrealized": str(unrealized),
            "quantity": str(D(0) if position is None else _qty(position)),
        },
    )


def assemble(payload, now, previous, strategy, account, extra_alerts=()):
    now = now.astimezone(UTC)
    if previous and _stamp(previous.get("snapshot_utc")):
        window_start = _stamp(previous["snapshot_utc"])
        window = f"{_clock(window_start)} → {_clock(now)}"
    else:
        window_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        window = f"UTC 日初 → {_clock(now)}。尚无上次快照，未实现变动未核实"
    positions = payload.get("positions")
    positions_ok = isinstance(positions, list)
    by_market = {item.get("market"): item for item in positions or [] if item.get("market")}
    names = set(by_market)
    for key in ("fills", "funding"):
        rows = payload.get(key)
        if isinstance(rows, list):
            names.update(item.get("market") for item in rows if item.get("market"))
    built = [
        _row(name, payload.get("fills"), payload.get("funding"), by_market.get(name), positions_ok, previous, window_start, now, payload.get("history"))
        for name in sorted(names)
    ]
    alerts = list(extra_alerts)
    balance = payload.get("balance")
    if isinstance(balance, dict) and balance.get("underLiquidation") is True:
        alerts.append("账户正在强平")
    if previous and _stamp(previous.get("snapshot_utc")) and now - _stamp(previous["snapshot_utc"]) > timedelta(minutes=90):
        alerts.append("距上次快照超过 90 分钟，窗口跨度偏长")
    for row in built:
        if row["net_value"] is not None and row["net_value"] < 0:
            alerts.append(f"{row['market']} 净 PnL {row['net']}，异常亏损")
        if row["position_delta"] not in (None, D(0)):
            alerts.append(f"{row['market']} 仓位相对上次快照有变化")
    if not names and positions_ok and isinstance(payload.get("fills"), list) and isinstance(payload.get("funding"), list):
        change = D(0) if previous else None
        zero = _blank("账户", (D(0), change, D(0), D(0), D(0), D(0), D(0), D(0), D(0)))
        zero.update(symbol="__account__", position="无", save={"unrealized": "0", "quantity": "0"})
        built = [zero]
    if built and built[0].get("symbol") not in {"", "__account__"}:
        def add(name):
            values = [row[name] for row in built]
            if any(value is None for value in values):
                return None
            return sum(values, D(0))
        label = strategy if strategy and strategy != MISSING else "账户合计"
        built.append(_blank(label, tuple(add(name) for name in (
            "realized_value", "change_value", "funding_value", "fee_value", "rebate_value", "unrealized_value",
            "buy_value", "sell_value", "total_value"))))
    if not built:
        empty = _blank("账户", (None,) * 9)
        empty["position"] = MISSING
        built = [empty]
    return dict(strategy=strategy or MISSING, account=account, window=window, snapshot=_clock(now), basis=BASIS,
                volume_basis=VOLUME_BASIS, rows=built, alerts=alerts)


def render_account_report(root: Path, now, get=None):
    key_id, secret, strategy = _credentials()
    previous = None
    path = root / SNAPSHOT
    if path.is_file():
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = None
    if not key_id or not secret:
        report = assemble({}, now, previous, strategy, "未配置", ["未配置实盘只读密钥，账户、成交、资金费和费用均未核实"])
    else:
        def fetch(path_name, params):
            return (get or _signed_get)(path_name, params, key_id, secret) if get else _signed_get(path_name, params, key_id, secret)
        if get is not None:
            fetch = get
        payload, alerts = _read(now, fetch)
        report = assemble(payload, now, previous, strategy, _mask(key_id), alerts)
        saved = {row["symbol"]: row["save"] for row in report["rows"] if row.get("symbol") and row.get("save")}
        if payload.get("positions") is not None and saved:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({
                "snapshot_utc": now.astimezone(UTC).isoformat(),
                "markets": {name: item for name, item in saved.items()},
            }, ensure_ascii=False), encoding="utf-8")
    return _image(report)


def _image(report):
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont

    font_path = next(path for path in (
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\msyhbd.ttc"),
        Path(r"C:\Windows\Fonts\simhei.ttf"),
    ) if path.is_file())
    title_font = ImageFont.truetype(str(font_path), 34)
    body_font = ImageFont.truetype(str(font_path), 22)
    cell_font = ImageFont.truetype(str(font_path), 22)
    background = (18, 18, 18)
    gold = (212, 176, 109)
    line = (58, 58, 58)
    pink = (255, 107, 138)
    green = (61, 214, 140)
    white = (232, 232, 232)
    gray = (160, 160, 160)
    pad_x, pad_y = 28, 22
    meta = [
        f"策略  {report['strategy']}",
        f"账户  {report['account']}",
        f"统计窗口  {report['window']}",
        f"快照时间  {report['snapshot']}",
        report["basis"],
        report["volume_basis"],
    ]
    cells = []
    for row in report["rows"]:
        cells.append((
            (row["market"], "text"),
            (row["realized"], "pnl"),
            (row["unrealized"], "pnl"),
            (row["change"], "pnl"),
            (row["funding"], "pnl"),
            (row["fees"], "pnl"),
            (row["rebates"], "pnl"),
            (row["net"], "pnl"),
            (row["position"], "text"),
            (row["buy"], "text"),
            (row["sell"], "text"),
            (row["total"], "text"),
        ))
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))

    def width(text, font):
        return probe.textlength(text, font=font)

    columns = []
    for index, header in enumerate(HEADER):
        widest = width(header, body_font)
        for row in cells:
            widest = max(widest, width(row[index][0], cell_font))
        columns.append(int(widest) + 28)
    note_width = max(width(line_text, body_font) for line_text in meta)
    table_width = max(sum(columns), int(note_width))
    row_h = 48
    alert_h = 32 * max(1, len(report["alerts"]))
    height = pad_y + 46 + 34 * len(meta) + 16 + row_h * (len(cells) + 1) + 16 + alert_h + pad_y
    image = Image.new("RGB", (table_width + pad_x * 2, height), background)
    draw = ImageDraw.Draw(image)
    draw.text((pad_x, pad_y), "实盘 PnL", font=title_font, fill=white)
    y = pad_y + 48
    for line_text in meta:
        draw.text((pad_x, y), line_text, font=body_font, fill=gray)
        y += 34
    y += 8
    x = pad_x
    for index, header in enumerate(HEADER):
        draw.text((x + 8, y + 10), header, font=body_font, fill=gold)
        x += columns[index]
    y += row_h
    draw.line((pad_x, y, pad_x + table_width, y), fill=line, width=2)
    for row in cells:
        x = pad_x
        for index, (text, kind) in enumerate(row):
            if text == MISSING:
                color = gray
            elif kind == "pnl" and text.startswith("+"):
                color = green
            elif kind == "pnl" and text.startswith("-"):
                color = pink
            else:
                color = white
            draw.text((x + 8, y + 12), text, font=cell_font, fill=color)
            x += columns[index]
        y += row_h
        draw.line((pad_x, y, pad_x + table_width, y), fill=line, width=1)
    y += 12
    if report["alerts"]:
        for alert in report["alerts"]:
            draw.text((pad_x, y), alert, font=body_font, fill=pink)
            y += 32
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
