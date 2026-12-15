"""One-shot public REST cross-section. No private endpoints, no orders."""
import csv
import json
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

UA = {
    "User-Agent": "ondo-reward-mm/0.1 (public market data)",
    "Accept": "application/json",
}
REST = "https://api.ondoperps.xyz"
ELIGIBLE = {
    "BTC-USD.P", "ETH-USD.P", "NVDA-USD.P", "TSLA-USD.P", "META-USD.P",
    "AMD-USD.P", "INTC-USD.P", "MU-USD.P", "SNDK-USD.P", "COIN-USD.P",
    "MSTR-USD.P", "CRCL-USD.P", "SPCX-USD.P", "US500-USD.P", "US100-USD.P",
    "DRAM-USD.P", "SOXL-USD.P", "XAU-USD.P", "XAG-USD.P", "WTI-USD.P",
}


def get(path: str) -> dict:
    request = urllib.request.Request(REST + path, headers=UA)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def spread_bps(bid, ask):
    try:
        b, a = Decimal(str(bid)), Decimal(str(ask))
    except Exception:
        return None
    if b <= 0 or a <= 0:
        return None
    return str((a - b) / ((a + b) / 2) * Decimal(10000))


def main():
    now = datetime.now(timezone.utc).isoformat()
    pairs = {p["market"]: p for p in get("/v1/markets")["result"]["perps"]["tradingPairs"]}
    contracts = get("/v1/perps/contracts")["result"]
    out = Path(__file__).resolve().parents[2] / "ondo_public_snapshot_2026-12-09"
    out.mkdir(parents=True, exist_ok=True)
    fields = [
        "snapshot_utc", "market", "tags", "eligible_reward_market", "disabled",
        "trading_state", "quote_increment", "base_increment", "maker_fee", "taker_fee",
        "default_leverage", "max_position_base_size", "funding_rate_cap", "listed_at",
        "bid", "ask", "spread_bps", "last_price", "index_price", "funding_rate",
        "next_funding_rate", "next_funding_rate_timestamp", "open_interest_base",
        "open_interest_usd", "usd_volume_24h", "base_volume_24h", "quote_volume_24h",
        "price_change_percent", "is_closed", "reduce_only", "high_24h", "low_24h",
    ]
    rows = []
    for contract in contracts:
        spec = pairs.get(contract["market"], {})
        tags = spec.get("tags") or contract.get("tags") or []
        rows.append({
            "snapshot_utc": now,
            "market": contract["market"],
            "tags": "|".join(tags),
            "eligible_reward_market": contract["market"] in ELIGIBLE,
            "disabled": spec.get("disabled"),
            "trading_state": spec.get("tradingState"),
            "quote_increment": spec.get("quoteIncrement"),
            "base_increment": spec.get("baseIncrement"),
            "maker_fee": spec.get("makerFee"),
            "taker_fee": spec.get("takerFee"),
            "default_leverage": spec.get("defaultLeverage"),
            "max_position_base_size": spec.get("maxPositionBaseSize"),
            "funding_rate_cap": spec.get("fundingRateCap"),
            "listed_at": spec.get("listedAt"),
            "bid": contract.get("bid"),
            "ask": contract.get("ask"),
            "spread_bps": spread_bps(contract.get("bid"), contract.get("ask")),
            "last_price": contract.get("lastPrice"),
            "index_price": contract.get("indexPrice"),
            "funding_rate": contract.get("fundingRate"),
            "next_funding_rate": contract.get("nextFundingRate"),
            "next_funding_rate_timestamp": contract.get("nextFundingRateTimestamp"),
            "open_interest_base": contract.get("openInterest"),
            "open_interest_usd": contract.get("openInterestUsd"),
            "usd_volume_24h": contract.get("usdVolume"),
            "base_volume_24h": contract.get("baseVolume"),
            "quote_volume_24h": contract.get("quoteVolume"),
            "price_change_percent": contract.get("priceChangePercent"),
            "is_closed": contract.get("isClosed"),
            "reduce_only": contract.get("reduceOnly"),
            "high_24h": contract.get("high"),
            "low_24h": contract.get("low"),
        })
    rows.sort(key=lambda row: -float(row["usd_volume_24h"] or 0))
    path = out / "contracts_snapshot.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    meta = {
        "source": "Ondo Perps public REST",
        "endpoints": [
            "GET https://api.ondoperps.xyz/v1/markets",
            "GET https://api.ondoperps.xyz/v1/perps/contracts",
        ],
        "snapshot_utc": now,
        "n_markets": len(rows),
        "n_eligible_in_repo_rewards_yaml": sum(row["eligible_reward_market"] for row in rows),
        "note": "Cross-section only. No order-book history, trade tape, account, or rewards ledger.",
    }
    (out / "README.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    total = sum(float(row["usd_volume_24h"] or 0) for row in rows)
    eligible_volume = sum(float(row["usd_volume_24h"] or 0) for row in rows if row["eligible_reward_market"])
    print("WROTE", path)
    print("rows", len(rows), "utc", now)
    print("eligible_volume_share", eligible_volume / total if total else None)
    print("--- top 12 by 24h usd volume ---")
    for row in rows[:12]:
        print(
            row["market"],
            "vol", round(float(row["usd_volume_24h"] or 0)),
            "oi_usd", round(float(row["open_interest_usd"] or 0)),
            "spread_bps", round(float(row["spread_bps"] or 0), 3),
            "funding", row["funding_rate"],
            "closed", row["is_closed"],
            "eligible", row["eligible_reward_market"],
        )


if __name__ == "__main__":
    main()
