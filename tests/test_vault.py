import tempfile
import unittest
from pathlib import Path

from sats_engine import cli, feed, vault
from sats_engine.config import EngineConfig
from sats_engine.data import synthetic

BARS, SNAPS = synthetic.generate(n_bars=200, seed=5)


def write_feed(path: Path, validation=None) -> None:
    w = feed.FeedWriter(path)
    sf = feed.SignalFeed(EngineConfig(), 0.01, validation=validation)
    for body in feed.run(sf, BARS, SNAPS):
        w.write(body)


class VaultExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.feed = root / "feed.jsonl"
        self.vault = root / "BTC_Master_Oracle"
        (self.vault / "02_Market").mkdir(parents=True)
        write_feed(self.feed, {"verdict": "FAIL"})

    def tearDown(self):
        self.tmp.cleanup()

    def notes(self):
        return sorted((self.vault / "02_Market").glob("*_BTC_engine_feed.md"))

    def test_writes_one_note_per_day_with_trace(self):
        written = vault.export(self.feed, self.vault, days=3)
        self.assertEqual(len(written), 3)
        self.assertEqual(self.notes(), sorted(written))
        last = feed.verify(self.feed)
        text = self.notes()[-1].read_text()
        tail = vault.read_records(self.feed)[-1]
        self.assertEqual(tail["seq"], last)
        for needle in ("type: engine_feed", f'feed_trace_id: "{tail["trace_id"]}"',
                       "walk_forward: \"FAIL\"", "claim_state: Unverified", "not\n> orders"):
            self.assertIn(needle, text)

    def test_never_writes_order_language(self):
        vault.export(self.feed, self.vault, days=10)
        for note in self.notes():
            body = note.read_text().lower()
            for banned in ("buy now", "sell now", "place order", "execute"):
                self.assertNotIn(banned, body)

    def test_is_idempotent(self):
        vault.export(self.feed, self.vault, days=2)
        before = [p.read_text() for p in self.notes()]
        self.assertEqual(vault.export(self.feed, self.vault, days=2), [])
        self.assertEqual(before, [p.read_text() for p in self.notes()])

    def test_refuses_a_folder_that_is_not_the_vault(self):
        with self.assertRaises(vault.VaultError):
            vault.export(self.feed, Path(self.tmp.name) / "elsewhere")

    def test_refuses_a_broken_chain(self):
        lines = self.feed.read_bytes().splitlines(keepends=True)
        self.feed.write_bytes(b"".join(lines[:5] + lines[6:]))
        with self.assertRaises(feed.FeedError):
            vault.export(self.feed, self.vault)
        self.assertEqual(self.notes(), [])

    def test_writes_nothing_outside_02_market(self):
        vault.export(self.feed, self.vault, days=5)
        files = [p for p in self.vault.rglob("*") if p.is_file()]
        self.assertTrue(all(p.parent.name == "02_Market" for p in files))

    def test_cli_runs(self):
        self.assertEqual(cli.main(["vault", str(self.feed), "--vault", str(self.vault)]), 0)
        self.assertEqual(len(self.notes()), 1)


class RenderTests(unittest.TestCase):
    def rec(self, **kw):
        base = {"ts": 1_700_000_000, "seq": 1, "trace_id": "abcd", "posture": "unvalidated_shadow",
                "market": {"regime": "choppy", "close": 1.0, "efficiency": 0.2, "rsi": 50},
                "onchain": {"fresh": True, "heat": 0.1}, "signals": [], "stack": {},
                "validation": None, "governance": None}
        base.update(kw)
        return base

    def test_regime_mapping(self):
        for raw, mapped in vault.REGIME_MAP.items():
            r = self.rec(market={"regime": raw})
            self.assertIn(f'engine_regime: "{mapped}"', vault.render([r]))

    def test_halted_and_stale_mean_ignore(self):
        for posture in ("halted", "stale_data"):
            self.assertIn("oracle_input: ignore", vault.render([self.rec(posture=posture)]))
        self.assertIn("oracle_input: cross_check", vault.render([self.rec()]))

    def test_signals_from_every_bar_of_the_day_are_kept(self):
        a = self.rec(signals=[{"action": "would_sell", "leg": "swing", "target": 1, "stop": 2}])
        b = self.rec(ts=1_700_003_600, seq=2, signals=[])
        text = vault.render([a, b])
        self.assertIn("would_sell swing target 1 stop 2", text)
        self.assertIn("bars_today: 2", text)
