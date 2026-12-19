# Feeding the BTC Master Oracle vault

The BTC Master Oracle is an Obsidian vault (planned home: `Psyndica-Labs/BTC-ORACLE`)
that runs a human research-and-decision loop: snapshot → research → regime → strategy →
trade plan → risk gate → human yes/no → journal → review. Its folders are the actors,
note frontmatter is actor state, and Dataview is the supervisor.

This repo's signal feed can act as one of its inputs, read-only.

```bash
python3 -m sats_engine vault feed.jsonl --vault ~/BTC_Master_Oracle            # today (UTC)
python3 -m sats_engine vault feed.jsonl --vault ~/BTC_Master_Oracle --days 7   # backfill a week
```

What it does:
- verifies the feed's hash chain first and refuses a broken one
- writes one `02_Market/YYYY-MM-DD_BTC_engine_feed.md` per UTC day, from that day's records
  (state from the last bar, shadow signals from every bar)
- refuses any folder without `02_Market/`; writes nowhere else; atomic writes; idempotent

What it never does: place, prepare or recommend orders. Signals stay `would_*`, the note
says so, and `oracle_input` is `ignore` whenever the posture is `halted` or `stale_data`.
`claim_state` stays `Unverified` until the walk-forward verdict is PASS.

Regime mapping to the vault's vocabulary: `trending_up → trend_up`, `trending_down →
trend_down`, `choppy → range`, `warming_up → unclear`.

Moon's objection: putting engine output next to a discretionary read can lend it more
weight than its evidence earns. The synthetic walk-forward FAILS and no real-data run
exists yet. The vault treats this feed as a cross-check, never as a vote or a trigger.
