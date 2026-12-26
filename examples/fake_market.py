"""把一套參數掃描丟進完全亂走的假行情，看它能挑出多漂亮的成績。

每份行情前 70% 用來挑參數，後 30% 拿來驗證。規則是教科書上的均線交叉，不含成本。
"""
import random
import sys
from itertools import accumulate
from math import exp
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btcheck import find_lookahead


def random_prices(seed, bars=1500, vol=0.02):
    rng = random.Random(seed)
    # 減掉 vol²/2，長期漲跌的期望值才是 0
    return [100 * exp(x) for x in accumulate(rng.gauss(-vol * vol / 2, vol) for _ in range(bars))]


def crossover(prices, fast, slow):
    """快均線在慢均線上方就持有。只用到當天為止的收盤價。"""
    total = [0.0, *accumulate(prices)]
    return [i + 1 >= slow and (total[i + 1] - total[i + 1 - fast]) / fast
            > (total[i + 1] - total[i + 1 - slow]) / slow for i in range(len(prices))]


def result(prices, signal, start, end):
    """第 i 天收盤的訊號，賺第 i+1 天的漲跌。回傳期末倍數。"""
    v = 1.0
    for i in range(start, end - 1):
        if signal[i]:
            v *= prices[i + 1] / prices[i]
    return v


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    grid = [(f, s) for f in range(3, 31, 3) for s in range(20, 121, 10) if f < s]
    picked, later = [], []
    for seed in range(24):
        p = random_prices(seed)
        cut = len(p) * 7 // 10
        best = max(grid, key=lambda g: result(p, crossover(p, *g), 0, cut))
        sig = crossover(p, *best)
        picked.append(result(p, sig, 0, cut) - 1)
        later.append(result(p, sig, cut, len(p)) - 1)
    print(f"24 份亂走的假行情，每份掃 {len(grid)} 組參數")
    print(f"挑參數的那段：中間值 {median(picked):+.0%}，{sum(x > 0 for x in picked)} 份賺錢")
    print(f"沒看過的那段：中間值 {median(later):+.0%}，{sum(x > 0 for x in later)} 份賺錢")
    p = random_prices(0)
    print("偷看未來檢查：", "有問題" if find_lookahead(
        lambda x: crossover(x, 9, 40), p, range(100, len(p), 200)) else "截斷重算完全相同")


if __name__ == "__main__":
    main()
