"""教學用的小引擎：在假行情上跑一遍，產生 fills.csv 和 prices.csv，並通過引擎自檢。

進場訊號是亂數決定的，只用來示範成交規則怎麼寫，不是策略。
"""
import csv
import random
import sys
from datetime import datetime, timedelta
from math import exp
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from fillcheck import check_engine

COST_PCT = 0.14


def run_long(bars, stop, target, start=0):
    """第 start 根收盤出現訊號，下一根開盤買進。沒碰到停損停利就在最後一根收盤出場。"""
    entry = bars[start + 1][0]
    for i in range(start + 1, len(bars)):
        o, h, l, _ = bars[i]
        if i > start + 1 and o <= stop:
            return start + 1, entry, i, o        # 跳空越過停損，只能拿到開盤價
        if l <= stop:
            return start + 1, entry, i, stop     # 同一根兩邊都碰到，先算停損
        if h > target:
            return start + 1, entry, i, target   # 要穿過才算成交
    return start + 1, entry, len(bars) - 1, bars[-1][3]


def fake_bars(rng, count=3000):
    out, close = [], 100.0
    for _ in range(count):
        o = close * exp(rng.gauss(0, 0.025 if rng.random() < 0.04 else 0.001))
        path = [o]
        for _ in range(8):
            path.append(path[-1] * exp(rng.gauss(0, 0.004)))
        close = path[-1]
        out.append(tuple(round(v, 2) for v in (o, max(path), min(path), close)))
    return out


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    for name, ok, got, want in check_engine(run_long):
        print("[過]" if ok else f"[不過，算出 {got}，應該是 {want}]", name)
    rng = random.Random(5)
    bars, t0 = fake_bars(rng), datetime(2024, 1, 1)
    when = lambda i: (t0 + timedelta(hours=4 * i)).isoformat()
    with open(HERE / "prices.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "open", "high", "low", "close"])
        w.writerows([when(i), *b] for i, b in enumerate(bars))
    with open(HERE / "fills.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["signal_time", "entry_time", "exit_time", "gross_r", "cost_r",
                    "side", "entry_price", "stop_price", "target_price", "exit_price"])
        i = 5
        while i < len(bars) - 60:
            entry = bars[i + 1][0]
            stop, target = round(entry * 0.97, 2), round(entry * 1.06, 2)
            a, entry, z, out = run_long(bars, stop, target, i)
            risk = entry - stop
            signal = (t0 + timedelta(hours=4 * a, seconds=-1)).isoformat()   # 訊號那根收盤
            w.writerow([signal, when(a), when(z), f"{(out - entry) / risk:.4f}",
                        f"{entry * COST_PCT / 100 / risk:.4f}", "long", entry, stop, target, out])
            i = z + rng.randint(1, 12)


if __name__ == "__main__":
    main()
