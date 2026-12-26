"""用亂數產生範例檔。全部是假資料，和任何真實策略、真實行情無關。"""
import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
START = datetime(2022, 1, 1)


def trades(path, seed, win_rate, win_r, cost, count=400):
    rng, rows = random.Random(seed), []
    for i in range(count):
        signal = START + timedelta(days=i * 1460 // count, hours=rng.randrange(20))
        entry = signal + timedelta(hours=1)
        win = rng.random() < win_rate
        gross = rng.uniform(0.5, 1.5) * win_r if win else -1.0
        leave = entry + timedelta(days=rng.randint(8, 25) if win else rng.randint(1, 5))
        rows.append([signal, entry, leave, f"{gross:.4f}", f"{cost * rng.uniform(.8, 1.2):.4f}"])
    with open(HERE / path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["signal_time", "entry_time", "exit_time", "gross_r", "cost_r"])
        w.writerows([[t.isoformat() for t in r[:3]] + r[3:] for r in rows])


def equity(path, seed):
    rng, s, b = random.Random(seed), 10000.0, 10000.0
    with open(HERE / path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "strategy", "benchmark"])
        for i in range(208):
            w.writerow([(START + timedelta(weeks=i)).date(), f"{s:.2f}", f"{b:.2f}"])
            s *= 1 + rng.gauss(0.007, 0.03)
            b *= 1 + rng.gauss(0.002, 0.02)


if __name__ == "__main__":
    trades("healthy.csv", 7, win_rate=0.42, win_r=2.4, cost=0.05)
    trades("eaten_by_cost.csv", 8, win_rate=0.42, win_r=1.65, cost=0.25)
    equity("equity.csv", 9)
