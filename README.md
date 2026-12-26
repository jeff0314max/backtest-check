# 回測檢查工具

給它一份交易紀錄，它會一關一關查：扣成本前有沒有賺、成本吃掉多少、名額滿了漏掉哪些單、有沒有贏大盤、試了這麼多組之後成績還算不算數。再給它 K 線，它會查成交價合不合理，並抽 20 筆畫成圖讓你逐張看。

不用裝套件，不連網，也不會下單。需要 Python 3.9 以上。

這裡只有檢查方法，沒有附任何交易策略。`examples/` 裡的資料全部是亂數產生的。

## 先跑一次範例

```
python btcheck.py report examples/eaten_by_cost.csv --trials 12 --split 2025-01-01 --slots 3 --risk 1
```

這份假策略扣成本前每筆只賺 0.03R，成本卻要 0.25R，所以會停在第 1 關。換成 `examples/healthy.csv`，再加上 `--equity examples/equity.csv`，可以看到全部通過的樣子。

R 是一筆單願意賠的錢。+0.1R 就是每冒 100 元，平均賺 10 元。

```
python fillcheck.py check examples/fills.csv examples/prices.csv --tick 0.01
python fillcheck.py sample examples/fills.csv examples/prices.csv --out sample.html
```

第一行查成交價，第二行抽 20 筆畫圖，用瀏覽器打開 `sample.html` 就能看。

## 換成你自己的資料

交易紀錄存成 CSV，一列一筆：

| 欄位 | 內容 |
|---|---|
| `signal_time` | 訊號確認的時間，也就是那根 K 線收盤，例如 `2025-01-01T07:59:59` |
| `entry_time` | 實際成交的時間，要比訊號晚 |
| `exit_time` | 出場時間 |
| `gross_r` | 扣成本前賺幾 R，賠錢填負數 |
| `cost_r` | 手續費、滑價、資金費加起來占幾 R，填正數 |

要用 `fillcheck.py` 的話，再加這幾欄：

| 欄位 | 內容 |
|---|---|
| `side` | `long` 或 `short` |
| `entry_price`、`exit_price` | 進出場價 |
| `stop_price` | 進場時的停損價 |
| `target_price` | 限價停利，沒有就留空 |

K 線檔的欄位是 `time`（開盤時間）、`open`、`high`、`low`、`close`。這個檢查假設進場在 K 線開盤、停損不移動；會移動停損的策略，跳空那一項不能直接用。

`report` 的參數：

| 參數 | 內容 |
|---|---|
| `--trials` | 總共試過幾組，失敗的也要算 |
| `--split` | 考試期從哪天開始，這天之後的資料不能拿來挑參數 |
| `--slots` | 最多同時持有幾筆 |
| `--risk` | 每筆冒淨值的百分之幾 |
| `--equity` | 選填，用來和大盤比。欄位是 `date`、`strategy`、`benchmark`，大盤要含股息、扣成本，至少跨 14 個月 |

## 每一關怎麼檢查

| 關 | 檢查什麼 | 怎麼做 |
|---|---|---|
| 0 | 規則、成本、過關標準先寫好 | 自己做 |
| 1 | 扣成本前有沒有賺 | `report` |
| 2 | 扣完成本還剩多少 | `report`。資金費有沒有逐次扣，要看你的程式 |
| 3 | 成交時間和成交價 | 時間用 `report`，價格、跳空、停利用 `fillcheck.py check` |
| 4 | 有沒有偷看未來 | 在程式裡呼叫 `find_lookahead()`，用法看 `examples/fake_market.py` |
| 5 | 兩段資料的筆數和穩定度 | `report` |
| 6 | 名額有限時帳戶賺不賺 | `report` |
| 7 | 有沒有贏大盤 | `report --equity` |
| 8 | 成本加倍、去掉頭尾一年、漏掉最賺的一筆 | `report`。晚一根成交要用你的回測程式重跑 |
| 9 | 試過這麼多組，及格線要多高 | `report` |
| 10 | 引擎有沒有算錯 | `check_engine()` 跑五題手算案例，`btcheck.py compare` 逐筆比對兩套程式，`fillcheck.py sample` 抽圖來看 |

`check_engine()` 的接法看 `examples/mini_engine.py`，把你的引擎包成同樣的函式就能考。

想讓 AI 帶著你檢查，把 [PROTOCOL.md](PROTOCOL.md) 整段貼給它。

## 其他指令

```
python btcheck.py cost 0.14 0.55          來回成本 0.14%、停損 0.55%，先付掉幾成風險
python btcheck.py threshold 10818         試 10,818 組，t 要多少
python btcheck.py compare 甲.csv 乙.csv    逐筆比對兩份交易紀錄
python examples/fake_market.py            在假行情裡掃參數，看能掃出多漂亮的數字
python examples/mini_engine.py            示範引擎自檢
python -m unittest discover tests         跑測試
```

## 計算方式

- 帳戶用已實現淨值算每筆風險，同一時間先出場再進場。它看不到持倉中的浮虧，所以沒有給最大回撤。
- t 值用每 14 天的損益總和計算。同時持有的單會一起漲跌，逐筆算會太樂觀。
- 及格線是把 5% 平分給每一組，屬於很嚴格的算法。
- 門檻（毛利 0.05R、150 筆和 50 筆、重抽 90%、13 次贏 11 次）是我們用的標準，可以改，但要在看結果之前改好。
- 全部過關代表這份紀錄在這幾項沒有查出問題，之後的行情還是要另外記錄。

## 授權

MIT，見 [LICENSE](LICENSE)。
