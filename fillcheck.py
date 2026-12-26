"""成交檢查：成交價合不合理、抽 20 筆標圖、用手算案例驗回測引擎。只用內建模組。

python fillcheck.py check 交易.csv K線.csv --tick 0.01
python fillcheck.py sample 交易.csv K線.csv --out 抽查.html
"""
import argparse
import random
import sys
from bisect import bisect_right

from btcheck import _number, _rows, load_trades, parse_time

PRICE_COLS = ["side", "entry_price", "stop_price", "exit_price"]


def load_bars(path):
    """time 是每根 K 線的開盤時間。"""
    out = []
    for line, row in _rows(path, ["time", "open", "high", "low", "close"]):
        o, h, l, c = (_number(row, k, line) for k in ("open", "high", "low", "close"))
        if not l <= min(o, c) <= max(o, c) <= h:
            raise ValueError(f"第 {line} 列的高低價不合理")
        out.append((parse_time(row["time"]), o, h, l, c))
    out.sort()
    if any(a[0] == b[0] for a, b in zip(out, out[1:])):
        raise ValueError(f"{path} 有重複的時間")
    if not out:
        raise ValueError(f"{path} 沒有 K 線")
    return out


def load_fills(path):
    """在 btcheck 的交易檔上多加 side、entry_price、stop_price、exit_price，target_price 選填。"""
    by_line = {t["line"]: t for t in load_trades(path)}
    for line, row in _rows(path, PRICE_COLS):
        t = by_line[line]
        t["side"] = {"long": 1, "short": -1}.get((row["side"] or "").strip().lower())
        if t["side"] is None:
            raise ValueError(f"第 {line} 列的 side 要填 long 或 short")
        for c in PRICE_COLS[1:]:
            t[c] = _number(row, c, line)
        t["target_price"] = _number(row, "target_price", line) if row.get("target_price") else None
        if (t["entry_price"] - t["stop_price"]) * t["side"] <= 0:
            raise ValueError(f"第 {line} 列的停損放錯邊")
    return sorted(by_line.values(), key=lambda t: t["entry_time"])


def bar_at(bars, times, when):
    i = bisect_right(times, when) - 1
    return None if i < 0 else i


def check_fills(trades, bars, tick=0.0):
    """回傳 (問題清單, 跳空穿過停損的次數, 因此多賠的 R)。

    預設在 K 線開盤進場。進出場價比市場上能拿到的更好，就算有問題。
    """
    times, bad, gaps, extra = [b[0] for b in bars], [], 0, 0.0
    eps = 1e-9
    for t in trades:
        s = t["side"]
        a, z = bar_at(bars, times, t["entry_time"]), bar_at(bars, times, t["exit_time"])
        if a is None or bars[a][0] != t["entry_time"]:
            bad.append((t["line"], "進場時間對不到任何一根 K 線的開盤"))
            continue
        if (t["entry_price"] - bars[a][1]) * s < -eps:
            bad.append((t["line"], "進場價比開盤價還好"))
        _, o, h, l, _ = bars[z]
        best = h if s > 0 else l
        if z > a and (o - t["stop_price"]) * s < 0:
            gaps += 1
            extra += abs(o - t["stop_price"]) / abs(t["entry_price"] - t["stop_price"])
            if (t["exit_price"] - o) * s > eps:
                bad.append((t["line"], "跳空越過停損，出場價卻比開盤價好"))
            continue
        if (t["exit_price"] - best) * s > eps:
            bad.append((t["line"], "出場價比那根 K 線的最好價還好"))
            continue
        target = t["target_price"]
        if target is not None and abs(t["exit_price"] - target) <= eps:
            if (t["stop_price"] - (l if s > 0 else h)) * s >= 0:
                bad.append((t["line"], "同一根碰到停損和停利，要算停損"))
            elif (best - target) * s < tick - eps or abs(best - target) <= eps:
                bad.append((t["line"], "停利價只碰到、沒有穿過，不能算成交"))
    return bad, gaps, extra


def pick_sample(trades, count=20, seed=1):
    """賺賠各半。其中一邊不夠時用另一邊補滿。"""
    rng = random.Random(seed)
    win = [t for t in trades if t["net_r"] > 0]
    lose = [t for t in trades if t["net_r"] <= 0]
    rng.shuffle(win)
    rng.shuffle(lose)
    w = min(len(win), max(count // 2, count - len(lose)))
    return sorted(win[:w] + lose[:count - w], key=lambda t: t["entry_time"])


def draw(t, bars, times, pad=15):
    a = max(0, bar_at(bars, times, t["signal_time"]) or 0)
    z = bar_at(bars, times, t["exit_time"]) or 0
    part = bars[max(0, a - pad):z + pad + 1]
    first, step, high = max(0, a - pad), 900 / len(part), 260
    levels = [t["entry_price"], t["stop_price"], t["exit_price"]] + (
        [t["target_price"]] if t["target_price"] is not None else [])
    top, low = max([b[2] for b in part] + levels), min([b[3] for b in part] + levels)
    y = lambda p: 10 + (top - p) / ((top - low) or 1) * (high - 20)
    x = lambda i: (i - first + .5) * step
    svg = []
    for k, (_, o, h, l, c) in enumerate(part, first):
        color = "#338ced" if c >= o else "#66717d"
        svg.append(f'<path d="M{x(k):.1f} {y(h):.1f}V{y(l):.1f}" stroke="{color}"/>'
                   f'<rect x="{x(k) - step * .35:.1f}" y="{y(max(o, c)):.1f}" width="{step * .7:.1f}" '
                   f'height="{max(1, abs(y(o) - y(c))):.1f}" fill="{color}"/>')
    lines = [("停損", t["stop_price"], "#e76624")]
    if t["target_price"] is not None:
        lines.append(("停利", t["target_price"], "#a3adb8"))
    for name, p, color in lines:
        svg.append(f'<path d="M0 {y(p):.1f}H900" stroke="{color}" stroke-dasharray="6 5"/>'
                   f'<text x="904" y="{y(p) + 4:.1f}" fill="{color}">{name}</text>')
    e = bar_at(bars, times, t["entry_time"]) or 0
    svg.append(f'<path d="M{x(a):.1f} 0V{high}" stroke="#a3adb8" stroke-dasharray="2 4"/>')
    for i, p, name in ((e, t["entry_price"], "進"), (z, t["exit_price"], "出")):
        svg.append(f'<circle cx="{x(i):.1f}" cy="{y(p):.1f}" r="5" fill="#fff"/>'
                   f'<text x="{x(i) + 8:.1f}" y="{y(p) - 8:.1f}" fill="#fff">{name}</text>')
    return f'<svg viewBox="0 0 950 {high}">{"".join(svg)}</svg>'


def sample_html(trades, bars):
    times = [b[0] for b in bars]
    out = ['<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>抽查交易</title><style>'
           'body{background:#11161d;color:#f1f3f5;font:16px sans-serif;max-width:1000px;margin:auto;padding:24px}'
           'p{margin:28px 0 6px}svg{width:100%;font-size:14px}</style>'
           f'<h1>抽查 {len(trades)} 筆</h1><div>虛線直線是訊號那根，「進」和「出」是成交位置。'
           '逐張看：訊號合不合規則、進場有沒有晚一根、停損有沒有照價。</div>']
    for n, t in enumerate(trades, 1):
        out.append(f'<p>{n}. 檔案第 {t["line"]} 列，{"買進" if t["side"] > 0 else "放空"}，'
                   f'{t["entry_time"]:%Y-%m-%d %H:%M} 進，{t["exit_time"]:%Y-%m-%d %H:%M} 出，'
                   f'{t["net_r"]:+.2f}R</p>' + draw(t, bars, times))
    return "\n".join(out) + "</html>"


# 引擎自檢。訊號都在第 0 根收盤，停損 95、停利 110，做多，不含成本。
# 每根是 (開, 高, 低, 收)；答案是 (進場第幾根, 進場價, 出場第幾根, 出場價)，用手就能算。
CASES = [
    ("下一根開盤進場，碰停損", [(99, 101, 98, 100), (100, 102, 99, 101), (101, 102, 94, 96)], (1, 100, 2, 95)),
    ("穿過停利才成交", [(99, 101, 98, 100), (100, 102, 99, 101), (101, 111, 100, 109)], (1, 100, 2, 110)),
    ("停利只碰到，不算成交", [(99, 101, 98, 100), (100, 110, 99, 108), (108, 109, 94, 96)], (1, 100, 2, 95)),
    ("同一根碰到兩邊，算停損", [(99, 101, 98, 100), (100, 112, 94, 105)], (1, 100, 1, 95)),
    ("跳空越過停損，用開盤價出", [(99, 101, 98, 100), (100, 102, 99, 101), (90, 92, 88, 91)], (1, 100, 2, 90)),
]


def check_engine(engine):
    """engine(bars, stop, target) 要回傳 (進場第幾根, 進場價, 出場第幾根, 出場價)。

    回傳每題 (題目, 是否正確, 你的答案, 正確答案)。
    """
    out = []
    for name, bars, want in CASES:
        got = tuple(engine(bars, 95, 110))
        out.append((name, len(got) == 4 and all(abs(g - w) < 1e-9 for g, w in zip(got, want)), got, want))
    return out


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="成交檢查")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, text in (("check", "檢查成交價"), ("sample", "抽 20 筆標圖")):
        q = sub.add_parser(name, help=text)
        q.add_argument("trades")
        q.add_argument("bars")
    sub.choices["check"].add_argument("--tick", type=float, default=0.0, help="最小跳動")
    sub.choices["sample"].add_argument("--count", type=int, default=20)
    sub.choices["sample"].add_argument("--seed", type=int, default=1)
    sub.choices["sample"].add_argument("--out", default="sample.html")
    a = p.parse_args(argv)
    try:
        trades, bars = load_fills(a.trades), load_bars(a.bars)
        if a.cmd == "check":
            bad, gaps, extra = check_fills(trades, bars, a.tick)
            print(f"{len(trades)} 筆，成交價有問題 {len(bad)} 處")
            for line, why in bad[:20]:
                print(f"    檔案第 {line} 列：{why}")
            print(f"跳空越過停損 {gaps} 次，合計多賠 {extra:.2f}R")
            return 1 if bad else 0
        chosen = pick_sample(trades, a.count, a.seed)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(sample_html(chosen, bars))
        print(f"抽了 {len(chosen)} 筆，賺 {sum(t['net_r'] > 0 for t in chosen)} 筆，存成 {a.out}")
    except (OSError, ValueError) as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
