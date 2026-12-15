from datetime import UTC, datetime

from ondo_mm.live_report import MISSING, assemble

NOW = datetime(2026, 12, 14, 8, tzinfo=UTC)
PREVIOUS = {
    "snapshot_utc": "2026-12-14T07:00:00+00:00",
    "markets": {"BTC-USD.P": {"unrealized": "1.00", "quantity": "0.01"}},
}


def report(payload, previous=PREVIOUS):
    return assemble(payload, NOW, previous, "未核实", "ondoKeyId_…abcd")


def test_live_pnl_ignores_equity_and_splits_components():
    payload = {
        "balance": {"totalPnL": "999", "marginBalance": "5000", "walletBalance": "4000"},
        "positions": [{
            "market": "BTC-USD.P", "direction": "long", "netQuantity": "0.02", "unrealizedPnl": "1.50",
        }],
        "fills": [{
            "market": "BTC-USD.P", "time": "2026-12-14T07:30:00Z", "side": "buy",
            "pnl": "2.00", "fee": "0.20", "feeRebate": "0.05", "filledCost": "100.00",
        }, {
            "market": "BTC-USD.P", "time": "2026-12-14T07:40:00Z", "side": "sell",
            "pnl": "0", "fee": "0", "feeRebate": "0", "filledCost": "40.00",
        }],
        "funding": [{
            "market": "BTC-USD.P", "time": "2026-12-14T07:10:00Z", "amount": "-0.01",
        }],
    }
    row = report(payload)["rows"][0]
    text = " ".join(row[key] for key in ("realized", "unrealized", "change", "funding", "fees", "rebates", "net", "buy", "sell", "total"))
    assert "999" not in text and "5000" not in text and "4000" not in text
    assert row["realized"] == "+$2.00"
    assert row["unrealized"] == "+$1.50"
    assert row["change"] == "+$0.50"
    assert row["funding"] == "-$0.01 (0.71 bp)"
    assert row["fees"] == "-$0.20 (14.29 bp)"
    assert row["rebates"] == "+$0.05 (3.57 bp)"
    assert row["net"] == "+$3.34"
    assert row["buy"] == "$100"
    assert row["sell"] == "$40"
    assert row["total"] == "$140"
    assert report(payload)["rows"][1]["market"] == "账户合计"
    assert report(payload)["rows"][1]["total"] == "$140"
    assert row["position"].startswith("多 0.02")
    assert any("仓位" in alert for alert in report(payload)["alerts"])


def test_missing_rebate_is_not_zero_and_blocks_net():
    payload = {
        "positions": [{"market": "MU-USD.P", "direction": "short", "netQuantity": "1", "unrealizedPnl": "-2"}],
        "fills": [{"market": "MU-USD.P", "time": "2026-12-14T07:30:00Z", "side": "buy", "pnl": "1", "fee": "0.1", "filledCost": "50"}],
        "funding": [],
    }
    row = report(payload, previous=None)["rows"][0]
    assert row["rebates"] == MISSING
    assert row["net"] == MISSING
    assert row["change"] == MISSING
    assert row["realized"] == "+$1.00"
    assert row["funding"] == "$0"
    assert row["fees"] == "-$0.10 (20.00 bp)"
    assert row["buy"] == "$50"
    assert row["sell"] == "$0"
    assert row["total"] == "$50"


def test_without_account_records_nothing_is_inferred():
    built = assemble({}, NOW, None, "", "未配置", ["未配置实盘只读密钥"])
    row = built["rows"][0]
    assert all(row[key] == MISSING for key in ("realized", "unrealized", "change", "funding", "fees", "rebates", "net", "position", "buy", "sell", "total"))
    assert built["strategy"] == MISSING
    assert "999" not in str(built)


def test_fill_without_side_does_not_invent_volume():
    payload = {
        "positions": [],
        "fills": [{"market": "BTC-USD.P", "time": "2026-12-14T07:30:00Z", "pnl": "1", "fee": "0.1", "feeRebate": "0", "filledCost": "80"}],
        "funding": [],
    }
    row = report(payload)["rows"][0]
    assert row["buy"] == MISSING
    assert row["sell"] == MISSING
    assert row["total"] == MISSING
    assert row["realized"] == "+$1.00"


def test_opening_fee_is_kept_when_the_window_has_no_fill():
    payload = {
        "positions": [{
            "market": "CRCL-USD.P", "direction": "long", "netQuantity": "10.7",
            "unrealizedPnl": "-32.494070", "openingFillId": "abc",
            "netFundingSinceNeutral": "-0.630825",
        }],
        "fills": [],
        "history": [{
            "id": "abc", "market": "CRCL-USD.P", "side": "buy", "time": "2026-12-10T14:18:29Z",
            "pnl": "0", "fee": "0.254928", "feeRebate": "0.050985", "filledCost": "509.855",
        }],
        "funding": [],
        "balance": {"totalPnL": "999"},
    }
    row = report(payload, previous=None)["rows"][0]
    assert row["fees"] == "-$0.25 (5.00 bp)"
    assert row["rebates"] == "+$0.05 (1.00 bp)"
    assert row["buy"] == "$510"
    assert row["sell"] == "$0"
    assert row["total"] == "$510"
    assert row["funding"] == "-$0.63 (12.37 bp)"
    assert row["net"].startswith("-$33.33")
    assert "999" not in row["net"]
