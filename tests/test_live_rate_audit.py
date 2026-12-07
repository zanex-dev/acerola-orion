# -*- coding: utf-8 -*-
"""按模型实时费率审计的隔离数据库回归。"""

from datetime import UTC, datetime
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from acerola_orion.ledger import ModelRateAudit, ModelUsageRow, OrionLedger, RateAuditReport


class LiveRateAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="orion_live_rate_")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.book = OrionLedger(root / "ledger.db", root / "brain", root / "annotations")
        sync = patch.object(self.book, "_ensure_synced")
        sync.start()
        self.addCleanup(sync.stop)
        self.epoch = time.time() - 86400
        self.values = [1.0] * 4
        self.index = 0
        self._snapshot()

    def _snapshot(self, reset="cycle", missing=()):
        stamp = datetime.fromtimestamp(self.epoch, UTC).isoformat()
        values = [None if i in missing else v for i, v in enumerate(self.values)]
        with self.book._connect() as conn:
            conn.execute(
                "INSERT INTO quota_snapshots (ts_utc,ts_epoch,event_type,gemini_5h,"
                "gemini_5h_reset,gemini_weekly,gemini_weekly_reset,p3_5h,p3_5h_reset,"
                "p3_weekly,p3_weekly_reset) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (stamp, self.epoch, "fixture", values[0], reset, values[1], reset,
                 values[2], reset, values[3], reset),
            )

    def interval(self, family="4c", group="gemini", rate=2.0, weekly_rate=None,
                 cost=0.4, steps=2, costs=None, reset="cycle", missing=()):
        costs = costs if costs is not None else [(family, cost / steps)] * steps
        with self.book._connect() as conn:
            for fid, usd in costs:
                self.index += 1
                ep = self.epoch + 60.0
                stamp = datetime.fromtimestamp(ep, UTC)
                conn.execute(
                    "INSERT INTO step_ledger VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("fixture", self.index, stamp.isoformat(), ep,
                     stamp.astimezone().strftime("%Y-%m-%d"), fid, fid, group,
                     10, 0, 10, usd, usd, usd),
                )
        total = sum(usd for _, usd in costs)
        offset = 0 if group == "gemini" else 2
        if rate is not None:
            self.values[offset] -= total * rate / 100.0
        if weekly_rate is not None:
            self.values[offset + 1] -= total * weekly_rate / 100.0
        self.epoch += 300.0
        self._snapshot(reset, missing)

    def rates(self):
        return self.book.compute_rate_audit().model_rates

    def test_compatible_defaults_and_serialization(self):
        rate = ModelRateAudit("4c", "Carbon", "gemini")
        self.assertIsNone(rate.observed_multiplier)
        self.assertEqual(rate.pure_sample_count, 0)
        first, second = RateAuditReport(), RateAuditReport()
        first.model_rates["4c"] = rate
        first.rate_drift_alerts.append("fixture")
        self.assertEqual(second.model_rates, {})
        self.assertEqual(second.rate_drift_alerts, [])
        self.assertEqual(first.to_dict()["model_rates"]["4c"]["anchor_family_id"], "")
        row = ModelUsageRow("4c", "Carbon", "gemini", 1, 1, 0, 1, 1., 1., 1., "旧说明")
        self.assertIsNone(row.observed_5h_pool_usd)
        self.assertEqual(row.live_rate_note, "")

    def test_empty_and_single_snapshot(self):
        self.assertEqual(self.rates(), {})
        with self.book._connect() as conn:
            conn.execute("DELETE FROM quota_snapshots")
        audit = self.book.compute_rate_audit()
        self.assertEqual(audit.model_rates, {})
        self.assertEqual(audit.rate_drift_alerts, [])

    def test_independent_groups_and_relative_anchors(self):
        for _ in range(2):
            self.interval("4n", rate=0.8, weekly_rate=0.2)
            self.interval("4c", rate=2.0, weekly_rate=0.5)
            self.interval("claude-sonnet", "3p", rate=1.0)
            self.interval("claude-opus", "3p", rate=3.0)
        rates = self.rates()
        self.assertAlmostEqual(rates["4c"].observed_multiplier, 2.5)
        self.assertAlmostEqual(rates["4c"].implied_5h_pool_usd, 50.0)
        self.assertAlmostEqual(rates["4c"].implied_weekly_pool_usd, 200.0)
        self.assertEqual(rates["4c"].anchor_family_id, "4n")
        self.assertEqual(rates["claude-opus"].anchor_family_id, "claude-sonnet")
        self.assertAlmostEqual(rates["claude-opus"].observed_multiplier, 3.0)
        self.assertEqual(rates["claude-sonnet"].pure_sample_count, 2)

    def test_purity_uses_cost_instead_of_step_count(self):
        self.interval(costs=[("4c", 0.38)] + [("4n", 0.005)] * 4)
        self.interval(costs=[("4c", 0.37), ("4n", 0.03)])
        rates = self.rates()
        self.assertEqual(set(rates), {"4c"})
        self.assertEqual(rates["4c"].pure_sample_count, 1)

    def test_small_noisy_and_out_of_range_intervals_rejected(self):
        self.interval(cost=0.14, rate=2.0)
        self.interval(cost=0.2, steps=1, rate=2.0)
        self.interval(rate=0.3)  # 5h 降幅仅 0.12 个百分点
        self.interval(rate=20.1)
        self.interval(cost=4.0, rate=0.049)
        self.assertEqual(self.rates(), {})

    def test_threshold_boundaries_and_single_large_step(self):
        self.interval(cost=0.15, rate=1.0)
        self.interval(cost=0.30, steps=1, rate=20.0)
        self.interval(cost=3.0, rate=0.05)
        self.assertEqual(self.rates()["4c"].pure_sample_count, 3)

    def test_small_samples_use_median_then_p30_rejects_spike(self):
        self.interval(rate=1.0)
        self.interval(rate=3.0)
        self.assertAlmostEqual(self.rates()["4c"].recent_pct_per_usd_5h, 2.0)
        self.interval(rate=2.0)
        self.assertAlmostEqual(self.rates()["4c"].recent_pct_per_usd_5h, 2.0)
        self.interval(rate=15.0)
        rate = self.rates()["4c"]
        self.assertAlmostEqual(rate.recent_pct_per_usd_5h, 1.0)
        self.assertEqual(rate.recent_sample_count, 4)
        self.assertIsNone(rate.baseline_pct_per_usd_5h)

    def test_drift_up_and_down_without_anchor(self):
        for value in [1.0] * 3 + [2.0] * 3:
            self.interval(rate=value)
        for value in [2.0] * 3 + [1.0] * 3:
            self.interval("claude-opus", "3p", rate=value)
        audit = self.book.compute_rate_audit()
        up, down = audit.model_rates["4c"], audit.model_rates["claude-opus"]
        self.assertAlmostEqual(up.baseline_pct_per_usd_5h, 1.0)
        self.assertAlmostEqual(up.drift_ratio, 2.0)
        self.assertIn("突升", up.drift_alert)
        self.assertAlmostEqual(down.drift_ratio, 0.5)
        self.assertIn("下调", down.drift_alert)
        self.assertEqual(len(audit.rate_drift_alerts), 2)
        self.assertIsNone(up.observed_multiplier)
        self.assertEqual(up.recent_sample_count, 3)

    def test_drift_thresholds_inclusive(self):
        for value in [1.0] * 3 + [1.25] * 3:
            self.interval(rate=value)
        for value in [1.0] * 3 + [0.78] * 3:
            self.interval("claude-sonnet", "3p", rate=value)
        rates = self.rates()
        self.assertIn("突升", rates["4c"].drift_alert)
        self.assertIn("下调", rates["claude-sonnet"].drift_alert)

    def test_recent_window_is_capped_at_eight(self):
        for value in [1.0] * 4 + [2.0] * 8:
            self.interval(rate=value)
        rate = self.rates()["4c"]
        self.assertEqual(rate.pure_sample_count, 12)
        self.assertEqual(rate.recent_sample_count, 8)
        self.assertAlmostEqual(rate.drift_ratio, 2.0)

    def test_stable_rate_does_not_alert(self):
        for value in [1.0] * 3 + [1.1] * 3:
            self.interval(rate=value)
        audit = self.book.compute_rate_audit()
        self.assertEqual(audit.rate_drift_alerts, [])
        self.assertEqual(audit.model_rates["4c"].drift_alert, "")

    def test_opus_anchor_fallback_and_sonnet_preference(self):
        for _ in range(2):
            self.interval("claude-opus", "3p", rate=2.0)
        self.interval("claude-sonnet", "3p", rate=1.0)
        rates = self.rates()
        self.assertEqual(rates["claude-opus"].anchor_family_id, "claude-opus")
        self.interval("claude-sonnet", "3p", rate=1.0)
        rates = self.rates()
        self.assertEqual(rates["claude-opus"].anchor_family_id, "claude-sonnet")
        self.assertAlmostEqual(rates["claude-opus"].observed_multiplier, 2.0)

    def test_weekly_only_samples_do_not_invent_5h_rates(self):
        self.interval(rate=None, weekly_rate=0.1)
        self.interval(rate=None, weekly_rate=0.1)
        rate = self.rates()["4c"]
        self.assertEqual(rate.pure_sample_count, 2)
        self.assertIsNone(rate.recent_pct_per_usd_5h)
        self.assertIsNone(rate.implied_5h_pool_usd)
        self.assertAlmostEqual(rate.implied_weekly_pool_usd, 1000.0)
        self.assertIsNone(rate.observed_multiplier)

    def test_weekly_threshold_also_admits_valid_small_5h_slope(self):
        self.interval(rate=0.25, weekly_rate=0.1)
        self.interval(rate=0.25, weekly_rate=0.1)
        rate = self.rates()["4c"]
        self.assertEqual(rate.pure_sample_count, 2)
        self.assertAlmostEqual(rate.recent_pct_per_usd_5h, 0.25)
        self.assertAlmostEqual(rate.implied_5h_pool_usd, 400.0)
        self.assertAlmostEqual(rate.implied_weekly_pool_usd, 1000.0)

    def test_reset_and_phantom_drains_are_not_pure_samples(self):
        self.interval(reset="new-cycle")
        self.assertEqual(self.rates(), {})
        self.values[0] -= 0.01
        self.epoch += 300
        self._snapshot("new-cycle")
        audit = self.book.compute_rate_audit()
        self.assertEqual(audit.model_rates, {})
        self.assertEqual(len(audit.phantom_drains), 1)

    def test_missing_bucket_is_attributed_from_real_observation(self):
        self.interval(rate=2.0, missing=(0,))
        self.interval(rate=2.0)
        rate = self.rates()["4c"]
        self.assertEqual(rate.pure_sample_count, 1)
        self.assertAlmostEqual(rate.recent_pct_per_usd_5h, 2.0)
        self.epoch += 300
        self._snapshot()
        self.assertEqual(self.rates()["4c"].pure_sample_count, 1)

    def test_missing_other_group_does_not_widen_attribution(self):
        self.interval("4n", rate=2.0, missing=(0,))
        self.interval("claude-sonnet", "3p", rate=1.0)
        self.interval("4c", rate=2.0)
        rate = self.rates()["claude-sonnet"]
        self.assertEqual(rate.pure_sample_count, 1)
        self.assertAlmostEqual(rate.recent_pct_per_usd_5h, 1.0)

    def test_breakdown_reuses_supplied_audit_and_formats_live_note(self):
        for _ in range(2):
            self.interval("4n", rate=0.8)
        for value in [1.0] * 3 + [2.0] * 3:
            self.interval(rate=value)
        audit = self.book.compute_rate_audit()
        with patch.object(self.book, "compute_rate_audit", side_effect=AssertionError("重复审计")):
            rows = {row.family_id: row for row in self.book.get_model_breakdown(days=7, audit=audit)}
        row = rows["4c"]
        self.assertAlmostEqual(row.observed_multiplier, 2.5)
        self.assertAlmostEqual(row.observed_5h_pool_usd, 50.0)
        self.assertIn("实测 2.50x", row.live_rate_note)
        self.assertIn("5h≈$50", row.live_rate_note)
        self.assertIn("突升", row.drift_alert)
        self.assertIn(row.drift_alert, row.live_rate_note)
        self.assertIn("2.5x", row.multiplier_note)

    def test_breakdown_automatic_audit_and_sparse_fallback(self):
        self.interval()
        with patch.object(self.book, "compute_rate_audit", wraps=self.book.compute_rate_audit) as compute:
            row = self.book.get_model_breakdown()[0]
        compute.assert_called_once_with()
        self.assertEqual(row.live_rate_note, "样本少 (预设 2.5x)")
        self.assertIsNone(row.observed_multiplier)
        self.interval()
        row = self.book.get_model_breakdown()[0]
        self.assertIn("5h≈$50", row.live_rate_note)
        self.assertNotIn("样本少", row.live_rate_note)


if __name__ == "__main__":
    unittest.main()
