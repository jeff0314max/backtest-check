import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]
import btcheck as b
import fillcheck as f
from mini_engine import run_long

D = datetime(2024, 1, 1)


def trade(day, hold, net, cost=0.0):
    e = D + timedelta(days=day)
    return {"line": 2, "signal_time": e - timedelta(hours=1), "entry_time": e,
            "exit_time": e + timedelta(days=hold), "gross_r": net + cost, "cost_r": cost, "net_r": net}


def fill(entry, out, side=1, stop=95, target=None, hold=1):
    return {**trade(0, hold, 0), "side": side, "entry_price": entry, "exit_price": out,
            "stop_price": stop, "target_price": target}


def bars(*ohlc):
    return [(D + timedelta(days=i), *x) for i, x in enumerate(ohlc)]


class Report(unittest.TestCase):
    def test_known_numbers(self):
        self.assertEqual(f"{b.cost_in_r(0.14, 0.55):.0%}", "25%")
        for n, t in ((1, 2.00), (12, 2.64), (38, 3.01), (10818, 4.43)):
            self.assertAlmostEqual(b.t_needed(n), t, places=2)

    def test_account_misses_trade_when_full(self):
        ts = [trade(0, 10, -1), trade(1, 10, 5), trade(10, 1, 2)]
        end, missed = b.run_account(ts, 1, 1)
        self.assertEqual([t["net_r"] for t in missed], [5])
        self.assertAlmostEqual(end, 10000 * 0.99 * 1.02)  # 第 10 天先出場再進場
        # 第二筆在第 1 天進場時還沒有已實現損益，冒 100 元賺 500
        self.assertAlmostEqual(b.run_account(ts, 2, 1)[0], 9900 * 1.02 + 500)

    def test_blocks_keep_empty(self):
        self.assertEqual(b.blocks([trade(0, 1, 1), trade(30, 1, 2)]), [[1], [], [2]])

    def test_bootstrap(self):
        self.assertEqual(b.positive_rate([[1], [2]], 100), 1)
        self.assertEqual(b.positive_rate([[-1], [-2]], 100), 0)

    def test_lookahead(self):
        x = list(range(20))
        self.assertEqual(b.find_lookahead(lambda v: [i > 5 for i in v], x, [5, 10]), [])
        self.assertTrue(b.find_lookahead(lambda v: [i == max(v) for i in v], x, [10]))

    def test_compare_counts_duplicates(self):
        x = [trade(0, 1, 1), trade(0, 1, 1)]
        self.assertEqual([len(v) for v in b.compare_trades(x, x[:1])], [1, 0])

    def test_benchmark(self):
        eq = [(datetime(2023 + i // 12, i % 12 + 1, 1), 100 * 1.02 ** i * (1 + i % 2 / 100),
               100 * 1.01 ** i * (1 + i % 2 / 100)) for i in range(24)]
        self.assertEqual(b.start_months(eq), 13)
        self.assertIsNone(b.start_months(eq[:13]))
        self.assertAlmostEqual(*b.same_volatility([(d, s, s) for d, s, _ in eq]))

    def test_same_bar_signal_and_entry_fails(self):
        t = trade(0, 1, 1)
        t["signal_time"] = t["entry_time"]
        self.assertEqual({r[0]: r[2] for r in b.report([t], 1, D, 1, 1)}[3], b.FAIL)

    def test_bad_files(self):
        head = "signal_time,entry_time,exit_time,gross_r,cost_r\n"
        for body in ("", "x,2024-01-02,2024-01-03,1,0\n", "2024-01-01,2024-01-02,2024-01-03,nan,0\n",
                     "2024-01-01,2024-01-02,2024-01-03,1,-0.1\n"):
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "a.csv"
                p.write_text(head + body, encoding="utf-8")
                with self.assertRaises(ValueError):
                    b.load_trades(p)

    def test_examples(self):
        def status(name):
            return [r[2] for r in b.report(
                b.load_trades(ROOT / "examples" / name), 12, datetime(2025, 1, 1), 3, 1,
                b.load_equity(ROOT / "examples/equity.csv"))]
        self.assertNotIn(b.FAIL, status("healthy.csv"))
        self.assertEqual(status("eaten_by_cost.csv")[0], b.FAIL)


class Fills(unittest.TestCase):
    def problems(self, t, *ohlc, tick=0.01):
        return [w for _, w in f.check_fills([t], bars(*ohlc), tick)[0]]

    def test_entry_better_than_open(self):
        x = (100, 102, 98, 101), (101, 103, 99, 102)
        self.assertTrue(self.problems(fill(99, 102), *x))
        self.assertFalse(self.problems(fill(100.1, 102), *x))
        self.assertTrue(self.problems(fill(101, 100, side=-1, stop=105), *x))

    def test_gap_through_stop(self):
        x = bars((100, 102, 98, 101), (90, 92, 88, 91))
        bad, gaps, extra = f.check_fills([fill(100, 95)], x)
        self.assertEqual((len(bad), gaps, extra), (1, 1, 1.0))
        self.assertEqual(f.check_fills([fill(100, 90)], x)[0], [])

    def test_target_must_trade_through(self):
        first = (100, 102, 98, 101)
        t = fill(100, 110, target=110)
        self.assertTrue(self.problems(t, first, (105, 110, 104, 109)))
        self.assertFalse(self.problems(t, first, (105, 110.01, 104, 109)))
        self.assertTrue(self.problems(t, first, (105, 112, 94, 109)))
        short = fill(100, 90, side=-1, stop=105, target=90)
        self.assertTrue(self.problems(short, first, (95, 96, 90, 91)))
        self.assertFalse(self.problems(short, first, (95, 96, 89.9, 91)))

    def test_engine_cases(self):
        self.assertTrue(all(ok for _, ok, _, _ in f.check_engine(run_long)))
        same_bar = lambda x, stop, target: (0, x[0][3], 2, stop)
        self.assertFalse(all(ok for _, ok, _, _ in f.check_engine(same_bar)))

    def test_sample_and_chart(self):
        ts = f.load_fills(ROOT / "examples/fills.csv")
        x = f.load_bars(ROOT / "examples/prices.csv")
        self.assertEqual(f.check_fills(ts, x, 0.01)[0], [])
        s = f.pick_sample(ts)
        self.assertEqual((len(s), sum(t["net_r"] > 0 for t in s)), (20, 10))
        self.assertEqual(f.sample_html(s, x).count("<svg"), 20)
        few = [trade(i, 1, 1) for i in range(3)] + [trade(i, 1, -1) for i in range(30)]
        self.assertEqual(len(f.pick_sample(few)), 20)


if __name__ == "__main__":
    unittest.main()
