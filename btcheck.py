"""回測檢查工具。只用 Python 內建模組，不用裝套件，不連網，不下單。

python btcheck.py report 交易.csv --trials 12 --split 2025-01-01 --slots 3 --risk 1
python btcheck.py cost 0.14 0.55
python btcheck.py threshold 12
python btcheck.py compare 甲.csv 乙.csv
"""
import argparse
import csv
import math
import random
import sys
from collections import Counter
from datetime import datetime, timedelta
from statistics import NormalDist, mean, stdev

PASS, FAIL, LACK, INFO = "過", "不過", "資料不足", "參考"


# ---------- 讀檔 ----------

def parse_time(text):
    text = text.strip()
    t = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    return (t - t.utcoffset()).replace(tzinfo=None) if t.tzinfo else t


def _rows(path, need):
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        lost = [c for c in need if c not in (reader.fieldnames or [])]
        if lost:
            raise ValueError(f"{path} 缺欄位：{', '.join(lost)}")
        yield from enumerate(reader, start=2)


def _number(row, col, line):
    try:
        v = float(row[col])
    except (TypeError, ValueError):
        v = math.nan
    if not math.isfinite(v):
        raise ValueError(f"第 {line} 列的 {col} 不是數字：{row[col]!r}")
    return v


def load_trades(path):
    """一列一筆交易。gross_r 是扣成本前賺幾 R，cost_r 是全部成本占幾 R（正數）。"""
    out = []
    for line, row in _rows(path, ["signal_time", "entry_time", "exit_time", "gross_r", "cost_r"]):
        t = {"line": line}
        for c in ("signal_time", "entry_time", "exit_time"):
            try:
                t[c] = parse_time(row[c])
            except (AttributeError, ValueError):
                raise ValueError(f"第 {line} 列的 {c} 看不懂：{row[c]!r}") from None
        t["gross_r"], t["cost_r"] = _number(row, "gross_r", line), _number(row, "cost_r", line)
        if t["cost_r"] < 0:
            raise ValueError(f"第 {line} 列的 cost_r 是負的，成本請填正數")
        t["net_r"] = t["gross_r"] - t["cost_r"]
        out.append(t)
    if not out:
        raise ValueError(f"{path} 沒有任何交易")
    return sorted(out, key=lambda t: t["entry_time"])


def load_equity(path):
    """date, strategy, benchmark：同一天的策略淨值和大盤淨值（大盤要含股息、扣成本）。"""
    out = []
    for line, row in _rows(path, ["date", "strategy", "benchmark"]):
        s, b = _number(row, "strategy", line), _number(row, "benchmark", line)
        if s <= 0 or b <= 0:
            raise ValueError(f"第 {line} 列的淨值必須大於 0")
        out.append((parse_time(row["date"]), s, b))
    out.sort()
    if len(out) < 3:
        raise ValueError(f"{path} 至少要 3 列")
    return out


# ---------- 計算 ----------

def cost_in_r(round_trip_pct, stop_pct):
    """來回成本占一筆風險的幾成。兩個數字都用同一個單位（例如都用 %）。"""
    if stop_pct <= 0:
        raise ValueError("停損距離要大於 0")
    return round_trip_pct / stop_pct


def t_needed(trials, alpha=0.05):
    """試過這麼多組，t 值要多少才算過（單邊，5% 平分給每一組，最低 2）。"""
    if trials < 1:
        raise ValueError("試驗次數至少是 1")
    return max(2.0, NormalDist().inv_cdf(1 - alpha / trials))


def blocks(trades, days=14):
    """按進場時間每 14 天一塊。沒有交易的那幾塊也留著。"""
    start = min(t["entry_time"] for t in trades)
    n = (max(t["entry_time"] for t in trades) - start) // timedelta(days=days) + 1
    out = [[] for _ in range(n)]
    for t in trades:
        out[(t["entry_time"] - start) // timedelta(days=days)].append(t["net_r"])
    return out


def positive_rate(blks, times=10000, seed=1):
    """整塊重抽很多次，平均每筆大於 0 的比例。"""
    sums = [sum(b) for b in blks]
    rng = random.Random(seed)
    return sum(sum(rng.choices(sums, k=len(sums))) > 0 for _ in range(times)) / times


def t_value(blks):
    """用每 14 天的總和算 t。同時持有的單會一起漲跌，逐筆算會高估。"""
    sums = [sum(b) for b in blks]
    if len(sums) < 2 or stdev(sums) == 0:
        return None
    return mean(sums) / (stdev(sums) / math.sqrt(len(sums)))


def run_account(trades, slots, risk_pct, start=10000.0):
    """名額有限的帳戶。每筆冒「進場當下已實現淨值」的 risk_pct%。

    同一時間先出場再進場；同時有多筆訊號時照檔案順序。回傳 (期末金額, 錯過的單)。
    """
    if slots < 1 or risk_pct <= 0:
        raise ValueError("名額至少 1，每筆風險要大於 0")
    cash, held, missed = start, [], []
    for t in trades:
        for h in sorted((h for h in held if h[0] <= t["entry_time"]), key=lambda h: h[0]):
            cash += h[1]
            held.remove(h)
        if cash <= 0:
            return 0.0, missed
        if len(held) >= slots:
            missed.append(t)
        else:
            held.append((t["exit_time"], cash * risk_pct / 100 * t["net_r"]))
    return max(0.0, cash + sum(h[1] for h in held)), missed


def find_lookahead(signal_fn, bars, cuts):
    """第 4 關：把資料截斷重算，截斷日之前的訊號要完全相同。

    signal_fn(bars) 回傳和 bars 一樣長的訊號。回傳不一致的 (截斷位置, 第幾根)。
    """
    full, bad = list(signal_fn(bars)), []
    if len(full) != len(bars):
        raise ValueError("signal_fn 回傳的長度要和資料一樣")
    for cut in cuts:
        part = list(signal_fn(bars[:cut]))
        if len(part) != cut:
            raise ValueError("signal_fn 回傳的長度要和資料一樣")
        bad += [(cut, i) for i in range(cut) if part[i] != full[i]]
    return bad


def compare_trades(a, b, tol=1e-6):
    """第 10 關：兩套程式算出來的交易逐筆比對。回傳只在其中一邊的交易。"""
    def key(t):
        return (t["signal_time"], t["entry_time"], t["exit_time"],
                round(t["gross_r"] / tol), round(t["cost_r"] / tol))
    ca, cb = Counter(map(key, a)), Counter(map(key, b))
    return list((ca - cb).elements()), list((cb - ca).elements())


def start_months(equity, count=13):
    """從前 13 個月各當一次起點，抱到最後，看策略贏大盤幾次。"""
    firsts, seen = [], set()
    for row in equity:
        ym = (row[0].year, row[0].month)
        if ym not in seen:
            seen.add(ym)
            firsts.append(row)
    if len(firsts) <= count:
        return None
    _, s1, b1 = equity[-1]
    return sum(s1 / s0 > b1 / b0 for _, s0, b0 in firsts[:count])


def same_volatility(equity):
    """把策略的波動縮放到和大盤一樣，回傳 (策略倍數, 大盤倍數)。沒算借錢利息。"""
    rs = [b[1] / a[1] - 1 for a, b in zip(equity, equity[1:])]
    rb = [b[2] / a[2] - 1 for a, b in zip(equity, equity[1:])]
    if stdev(rs) == 0:
        return None
    k, v = stdev(rb) / stdev(rs), 1.0
    for r in rs:
        v *= max(0.0, 1 + k * r)
    return v, equity[-1][2] / equity[0][2]


# ---------- 報告 ----------

def report(trades, trials, split, slots, risk_pct, equity=None, min_gross=0.05):
    out = []

    def add(no, name, status, text):
        out.append((no, name, status, text))

    n = len(trades)
    gross, cost = mean(t["gross_r"] for t in trades), mean(t["cost_r"] for t in trades)
    net = gross - cost
    add(1, "毛利", PASS if gross > min_gross else FAIL,
        f"{n} 筆，扣成本前平均每筆 {gross:+.3f}R，門檻 {min_gross:+.2f}R")
    warn = "，成本超過毛利一半，要注意" if net > 0 and cost > gross / 2 else ""
    add(2, "成本", PASS if net > 0 else FAIL,
        f"平均每筆成本 {cost:.3f}R，扣完剩 {net:+.3f}R{warn}")

    bad = [t["line"] for t in trades
           if not t["signal_time"] < t["entry_time"] <= t["exit_time"]]
    add(3, "成交時間", FAIL if bad else PASS,
        f"{len(bad)} 筆的時間順序不對，檔案第 {', '.join(map(str, bad[:5]))} 列" if bad
        else "每筆都是訊號在前、成交在後")
    add(4, "偷看未來", INFO, "交易紀錄看不出來，請用 find_lookahead() 檢查訊號程式")

    dev = [t for t in trades if t["entry_time"] < split]
    exam = [t for t in trades if t["entry_time"] >= split]
    parts, ok = [], True
    lack = len(dev) < 150 or len(exam) < 50
    for label, part in (("開發期", dev), ("考試期", exam)):
        if not part:
            parts.append(f"{label} 0 筆")
            continue
        m, p = mean(t["net_r"] for t in part), positive_rate(blocks(part))
        ok = ok and m > 0 and p >= 0.9
        parts.append(f"{label} {len(part)} 筆，每筆 {m:+.3f}R，重抽為正 {p:.0%}")
    add(5, "樣本", LACK if lack else PASS if ok else FAIL,
        "；".join(parts) + ("（至少要 150 筆和 50 筆）" if lack else ""))

    end, missed = run_account(trades, slots, risk_pct)
    best = sorted(missed, key=lambda t: -t["net_r"])[:5]
    more = slots * 3
    end2, _ = run_account(trades, more, risk_pct / 3)
    text = f"最多 {slots} 筆、每筆冒 {risk_pct:g}%：10,000 變 {end:,.0f}，錯過 {len(missed)} 筆"
    if best:
        text += "，裡面最賺的是 " + "、".join(f"{t['net_r']:+.1f}R" for t in best)
    add(6, "帳戶", PASS if end > 10000 else FAIL,
        text + f"。總風險不變改成 {more} 筆：{end2:,.0f}")

    if equity is None:
        add(7, "對照大盤", LACK, "沒有給 --equity")
    else:
        wins, vol = start_months(equity), same_volatility(equity)
        extra = f"波動調成一樣大：策略 {vol[0]:.2f} 倍，大盤 {vol[1]:.2f} 倍" if vol else ""
        if wins is None:
            add(7, "對照大盤", LACK, "淨值至少要跨 14 個月。" + extra)
        else:
            add(7, "對照大盤", PASS if wins >= 11 else FAIL,
                f"13 個起始月份贏 {wins} 次，至少要 11 次。{extra}")

    top = max(trades, key=lambda t: t["net_r"])
    total = sum(t["net_r"] for t in trades)
    first, last = trades[0]["entry_time"], trades[-1]["entry_time"]
    year = timedelta(days=365)
    cases = [("成本加倍", [t["net_r"] - t["cost_r"] for t in trades]),
             ("去掉第一年", [t["net_r"] for t in trades if t["entry_time"] >= first + year]),
             ("去掉最後一年", [t["net_r"] for t in trades if t["entry_time"] <= last - year]),
             ("漏掉最賺的一筆", [t["net_r"] for t in trades if t is not top])]
    share = f"最賺的一筆占總獲利 {top['net_r'] / total:.0%}" if total > 0 else "總獲利是負的"
    empty = any(not c[1] for c in cases)
    good = all(sum(c[1]) > 0 for c in cases if c[1])
    add(8, "壓力", FAIL if not good else LACK if empty else PASS,
        "，".join(f"{k} {sum(v):+.1f}R" if v else f"{k} 沒有資料" for k, v in cases)
        + f"。{share}。晚一根成交要回到你的回測程式重跑")

    t, need = t_value(blocks(trades)), t_needed(trials)
    if t is None:
        add(9, "試驗次數", LACK, f"算不出 t，門檻是 {need:.2f}")
    else:
        add(9, "試驗次數", PASS if t >= need else FAIL,
            f"試過 {trials:,} 組，t 是 {t:.2f}，門檻 {need:.2f}"
            + ("。鎖住規則，用新行情繼續記錄" if 0 < t < need else ""))
    add(10, "驗算", INFO, "另寫一套程式產生交易紀錄，再用 compare 逐筆比對")
    return out


def print_report(rows):
    for no, name, status, text in rows:
        print(f"[{status}] 第 {no} 關 {name}\n    {text}")
    stop = next((r for r in rows if r[2] == FAIL), None)
    print()
    if stop:
        print(f"最該先處理：第 {stop[0]} 關 {stop[1]}。這關沒過，後面的數字先不用看。")
    elif any(r[2] == LACK for r in rows):
        print("沒有不過的關卡，但有幾關資料不足，補齊再下結論。")
    else:
        print("程式能檢查的關卡都過了。第 0、4、10 關和成交價要另外檢查。")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="回測檢查工具")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("report", help="檢查一份交易紀錄")
    r.add_argument("trades")
    r.add_argument("--trials", type=int, required=True, help="總共試過幾組，失敗的也算")
    r.add_argument("--split", type=parse_time, required=True, help="考試期開始日，例如 2025-01-01")
    r.add_argument("--slots", type=int, required=True, help="最多同時持有幾筆")
    r.add_argument("--risk", type=float, required=True, help="每筆冒淨值的幾%%")
    r.add_argument("--equity", help="策略和大盤的淨值檔")
    r.add_argument("--min-gross", type=float, default=0.05, help="毛利門檻，預設 0.05R")
    c = sub.add_parser("cost", help="成本占一筆風險的幾成")
    c.add_argument("round_trip_pct", type=float)
    c.add_argument("stop_pct", type=float)
    h = sub.add_parser("threshold", help="試過幾組，t 要多少")
    h.add_argument("trials", type=int)
    m = sub.add_parser("compare", help="逐筆比對兩份交易紀錄")
    m.add_argument("a")
    m.add_argument("b")
    a = p.parse_args(argv)
    try:
        if a.cmd == "report":
            rows = report(load_trades(a.trades), a.trials, a.split, a.slots, a.risk,
                          load_equity(a.equity) if a.equity else None, a.min_gross)
            print_report(rows)
            return 1 if any(x[2] == FAIL for x in rows) else 0
        if a.cmd == "cost":
            print(f"成本占一筆風險的 {cost_in_r(a.round_trip_pct, a.stop_pct):.0%}")
        elif a.cmd == "threshold":
            print(f"試 {a.trials:,} 組，t 要 {t_needed(a.trials):.2f}")
        else:
            x, y = compare_trades(load_trades(a.a), load_trades(a.b))
            print(f"只在第一份：{len(x)} 筆，只在第二份：{len(y)} 筆")
            for k in (x + y)[:10]:
                print("   ", *k[:3])
            return 1 if x or y else 0
    except (OSError, ValueError) as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
