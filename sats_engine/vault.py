"""Write the signal feed into the BTC Master Oracle vault (Obsidian), read-only.

The Oracle vault (Psyndica-Labs/BTC-ORACLE) keeps one folder per actor and
uses note frontmatter as actor state. This module is the bridge from the
feed to the vault's market actor: it turns feed records into one
`engine_feed` note per UTC day in `02_Market/`, so the vault's Dataview
boards can show the engine's regime, on-chain heat and shadow signals
next to the hand-written A+B snapshot.

Guarantees:
- It reads the feed and writes markdown. It never places, prepares or
  suggests orders; signals stay `would_*` and the note says so.
- It refuses a broken hash chain (unless the caller opts out).
- It writes only `02_Market/YYYY-MM-DD_BTC_engine_feed.md` files inside a
  directory that already looks like the vault, atomically.
- Same feed in, same notes out.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from . import feed as signal_feed

MARKET_DIR = "02_Market"
SUFFIX = "_BTC_engine_feed.md"

# Feed regime -> the vault's regime vocabulary (12_Data_Dictionary/field_standards.md).
REGIME_MAP = {
    "trending_up": "trend_up",
    "trending_down": "trend_down",
    "choppy": "range",
    "warming_up": "unclear",
}

# Postures under which the vault should not use the engine as input at all.
IGNORE_POSTURES = {"halted", "stale_data"}


class VaultError(Exception):
    pass


def _day(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def _stamp(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def _hhmm(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%H:%M")


def _y(v) -> str:
    """One YAML scalar. JSON is valid YAML, so strings and numbers go through json."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return json.dumps(v, ensure_ascii=False)


def signal_line(rec: dict, s: dict) -> str:
    """A short, plain description of one shadow signal."""
    t = _hhmm(rec["ts"])
    if s.get("action") == "would_sell":
        extra = " (blocked by higher timeframe)" if s.get("blocked_by_htf") else ""
        return (f"{t} UTC would_sell {s.get('leg')} target {s.get('target')} "
                f"stop {s.get('stop')}{extra}")
    return (f"{t} UTC would_rebuy {s.get('leg')} at {s.get('price')} "
            f"({s.get('exit')}, {s.get('sats_delta')} sats)")


def render(day_records: list[dict]) -> str:
    """Markdown note for one UTC day. The last record sets the state fields."""
    if not day_records:
        raise VaultError("no records for this day")
    last = day_records[-1]
    m, oc = last.get("market") or {}, last.get("onchain") or {}
    stack, val = last.get("stack") or {}, last.get("validation") or {}
    gov = last.get("governance") or {}
    posture = last.get("posture")
    raw_regime = m.get("regime")
    signals = [signal_line(r, s) for r in day_records for s in r.get("signals") or []]
    oracle_input = "ignore" if posture in IGNORE_POSTURES else "cross_check"
    claim = "Draft" if val.get("verdict") == "PASS" else "Unverified"

    fm = [
        "---",
        "type: engine_feed",
        "asset: BTC",
        f"timestamp: {_y(_stamp(last['ts']))}",
        f"date: {_day(last['ts'])}",
        "status: active",
        "source: sats_engine",
        f"base_timeframe: {_y(last.get('base_timeframe'))}",
        f"posture: {_y(posture)}",
        f"oracle_input: {oracle_input}",
        f"engine_regime: {_y(REGIME_MAP.get(raw_regime, 'unclear'))}",
        f"engine_regime_raw: {_y(raw_regime)}",
        f"close: {_y(m.get('close'))}",
        f"efficiency: {_y(m.get('efficiency'))}",
        f"rsi: {_y(m.get('rsi'))}",
        f"onchain_fresh: {_y(oc.get('fresh'))}",
        f"onchain_heat: {_y(oc.get('heat'))}",
        f"miner_stress: {_y(oc.get('miner_stress'))}",
        f"dca_multiplier: {_y(last.get('dca_multiplier'))}",
        f"edge_vs_hodl: {_y(stack.get('edge_vs_hodl'))}",
        f"engine_halted: {_y(stack.get('engine_halted'))}",
        f"governance_halted: {_y(gov.get('halted'))}",
        f"walk_forward: {_y(val.get('verdict'))}",
        "would_signals:" + ("" if signals else " []"),
        *[f"  - {_y(s)}" for s in signals],
        f"bars_today: {len(day_records)}",
        f"feed_seq: {_y(last.get('seq'))}",
        f"feed_trace_id: {_y(last.get('trace_id'))}",
        f"claim_state: {claim}",
        "tags:",
        "  - market",
        "  - engine_feed",
        "---",
    ]
    body = [
        f"# Sats engine feed — {_day(last['ts'])}",
        "",
        "> Shadow mode. These are `would_*` signals from the sats engine. They are not",
        "> orders and they do not authorize a trade. Use them as a cross-check on the",
        "> A+B snapshot, never as the trigger.",
        "",
        f"- posture: **{posture}**" + (" (do not use as input today)" if oracle_input == "ignore" else ""),
        f"- engine regime: {raw_regime} → {REGIME_MAP.get(raw_regime, 'unclear')}",
        f"- efficiency ratio: {m.get('efficiency')} · RSI: {m.get('rsi')} · close: {m.get('close')}",
        f"- on-chain heat: {oc.get('heat')} (fresh: {oc.get('fresh')})",
        f"- walk-forward verdict: {val.get('verdict') or 'none'}",
        f"- last record: seq {last.get('seq')}, trace {last.get('trace_id')}",
        "",
        "## Shadow signals today",
        *([f"- {s}" for s in signals] or ["- none"]),
        "",
    ]
    return "\n".join(fm + body)


def group_by_day(records: Iterable[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in records:
        out.setdefault(_day(r["ts"]), []).append(r)
    return out


def read_records(path: str | Path) -> list[dict]:
    with open(path, "rb") as f:
        return [json.loads(ln) for ln in f if ln.strip()]


def check_vault(vault: str | Path) -> Path:
    v = Path(vault).expanduser()
    market = v / MARKET_DIR
    if not market.is_dir():
        raise VaultError(f"{v} does not look like the Oracle vault (no {MARKET_DIR}/ folder)")
    return market


def write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".engine_feed.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def export(feed_path: str | Path, vault: str | Path, days: int = 1,
           verify: bool = True) -> list[Path]:
    """Write the last `days` UTC days of the feed as engine_feed notes. Returns the paths."""
    if days < 1:
        raise VaultError("days must be at least 1")
    market = check_vault(vault)
    if verify:
        signal_feed.verify(feed_path)  # raises FeedError on any gap or edit
    grouped = group_by_day(read_records(feed_path))
    written = []
    for day in sorted(grouped)[-days:]:
        path = market / f"{day}{SUFFIX}"
        text = render(grouped[day])
        if path.exists() and path.read_text(encoding="utf-8") == text:
            continue
        write_atomic(path, text)
        written.append(path)
    return written


def run(feed_path: str, vault: str, days: int, verify: bool) -> int:
    try:
        written = export(feed_path, vault, days, verify)
    except VaultError as e:
        print(f"ERROR: {e}")
        return 2
    for p in written:
        print(f"wrote {p}")
    if not written:
        print("vault already up to date")
    return 0
