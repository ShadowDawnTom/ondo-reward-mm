# 当前交接（2026-12-26）

接手上机先读这份。规则细节和更早的快照在 [PAPER_COMPARE.md](PAPER_COMPARE.md)。旧的 100 U Fleet 验证提纲仍在 [AGENT_HANDOFF.md](AGENT_HANDOFF.md)，不是正在跑的任务。

## 结论

只跑模拟盘，对比几套规则。不要启动实盘，不要运行 `python -m ondo_mm.live_mm`。

到 2026-12-26 12:33 北京时间，三本新规则的已平仓净额都是负的。旧 4bp 对照大约 −$52。盯市发绿时，先把未平仓按规则挂单价（不是当前中间价）折成已落袋，再决定要不要动实盘。

## 仓库

工作目录：`C:\Users\chenx\Desktop\ondo研究\ondo-handoff-2026-12-14\ondo-reward-mm`

Python 3.11.9，虚拟环境 `.venv`。

| 远程 | 地址 |
| --- | --- |
| origin | https://github.com/WayneM2023/ondo-reward-mm.git |
| fork | https://github.com/ShadowDawnTom/ondo-reward-mm.git |

本机 GitHub 账号是 ShadowDawnTom。直接 `git push origin` 会 403。可写远程是 `fork`。往 WayneM2023 送代码走拉取请求：https://github.com/WayneM2023/ondo-reward-mm/pull/2

`.env`、`data/`、`.venv/`、`reports/` 在 `.gitignore` 里。SQLite 和日志只留在本机。密钥、Telegram token、API secret 不要写进 git、聊天、日志。

提交作者用环境变量 `GIT_AUTHOR_NAME=chenx`、`GIT_AUTHOR_EMAIL=chenx@localhost`，不要改 `git config`。

## 正在跑的进程

下面这些在 2026-12-26 12:31 还在。每个 bot 在 Windows 上是 venv python + 系统 python 一对。不要再开第二份 `group_report`。不要创建 `data/STOP*`。

| 角色 | 启动方式 | 数据库 |
| --- | --- | --- |
| 旧 4bp BTC | `python -m ondo_mm.main --db data\btc_collect.db paper` | `data/btc_collect.db` |
| 旧 4bp 股票 | `python -m ondo_mm.main --db data\paper paper --market CRCL-USD.P --market NVDA-USD.P --market MU-USD.P` | `data/paper/*.db` |
| 规则1 | `data\run_rule.py rule1` | `data/rule1/*.db` |
| 规则2 | `data\run_rule.py rule2` | `data/rule2/*.db` |
| 规则3 | `data\run_rule.py rule3` | `data/rule3/*.db` |
| v2 CRCL | `data\run_crcl_v2.py` | `data/paper-crcl-v2.db` |
| 群卡片 | `python -m ondo_mm.group_report` | 只读上面的库和停掉的实盘日志 |
| 实盘面板 | `python -m ondo_mm.live_panel` | 读 `data/live-crcl.log`，不下单 |

`data/run_rule.py` 和 `data/run_crcl_v2.py` 被 gitignore。启动前把 `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` 设成空字符串，避免 `load_dotenv` 用 setdefault 填回真实 token。PowerShell 的 `>>` 会写成 UTF-16，日志用 `cmd /c "... > file 2>&1"`。

停某一本：规则用 `data/STOP_RULE1`、`STOP_RULE2`、`STOP_RULE3`；v2 用 `data/STOP_CRCL_V2`；旧 4bp 用 `data/STOP`。不要混用。旧 4bp 从 2026-12-15 16:10 北京时间起没重启过，重启会把每本模拟权益重置成 1000，未平仓清掉，历史仍在 SQLite。

`group_report` 启动时会把 `data/digest_at` 写成十年以后，让旧 paper 进程自己不再发卡片。以前出现过 shell 跑满 24 小时被系统掐掉，缺卡片时先看有没有 `python -m ondo_mm.group_report`，不要开两个。

## 算法

公共 REST `https://api.ondoperps.xyz`，WS `wss://api.ondoperps.xyz/ws`。User-Agent 必带。签名：`ONDO-SIGN` = HMAC-SHA256(`timestamp + UPPER(method) + full path/query + raw body`)，密钥带 `ondoApiSecret_` 前缀。本机时钟曾经慢大约 17 秒，实盘会 `timestamp_too_far`。

纸面成交在 `src/ondo_mm/paper.py`。配置在 `src/ondo_mm/config.py`。多市场入口 `python -m ondo_mm.main --config ... --db data/ruleN paper --market ...`。股票 paper 需要 `allow_equity_quotes`，`main.serve` 在 paper 模式下已经打开。

公共费率：maker 2bp，taker 5bp，返佣是手续费的 20%。maker 一来一回净大约 3.2bp。1.5bp 是 14 日成交额 300 万美元那一档，不是邀请折扣，不要把收取的 maker 费率改成 1.5bp。

有仓之后只挂减仓方向。15 秒内中间价走 8bp，加仓边暂停 60 秒；空仓时两边都停，因为两边都加风险。有利方向不要撤减仓单。

### 旧 4bp（对照）

配置：[config/strategy.yaml](config/strategy.yaml)

市场 BTC、CRCL、NVDA、MU。本金 $1000，挂单大约 $100，库存上限 $120。中间价外 4bp，带 3–5bp。成交后平仓单跟着新的中间价重挂，开仓距离留不住。不利 12bp 吃单平仓。

主泄漏：赢家常常不到 1 分钱；趋势里吃单止损再加大约 4bp 净 taker。低延迟纸面止损率大约七成。机器慢会让实盘滑点更大，解释不了纸面止损率。

### 规则1

配置：[config/strategy-rule1.yaml](config/strategy-rule1.yaml)

市场 CRCL、NVDA、MU、SNDK。不加 BTC。本金 $1000，挂单大约 $100。固定挂在中间价外 16bp（12–20bp）。成交后平仓单留在开仓价外 16bp。止损 40bp。

### 规则2

配置：[config/strategy-rule2.yaml](config/strategy-rule2.yaml)

规则1 的市场和本金。挂单距离 = 最近 3 分钟高低点，夹在 8–40bp。样本不足大约 1 分钟时先用 16bp。平仓距离冻结在开仓当时的宽度。止损 = max(40bp, 2×开仓距离)。

### 规则3

配置：[config/strategy-rule3.yaml](config/strategy-rule3.yaml)

规则2 加上报价中心跟着这 3 分钟涨跌移动，最多半个波动。下跌时买单更远。平仓单仍然钉在开仓价上。穿越检查用真实盘口，距离检查用移动后的中间价。

实现要点在 `Paper._levels`、`_quote_anchored_exit`、`_adverse_limit`。`exit_edge_bps > 0` 才会走锚定平仓。旧配置 `exit_edge` 为 0，路径不变。

### v2 CRCL（不参加三本对比）

配置：[config/strategy-crcl-v2.yaml](config/strategy-crcl-v2.yaml)

本金 $50，报价 8–12bp，平仓 8bp，止损仍是 12bp。止损太紧，样本小。

## 实盘（已停）

模块：[src/ondo_mm/live_mm.py](src/ondo_mm/live_mm.py)。只许用子账户 `ONDO_SUB_*`。账户 ID `3606832649302196117`（Circle trade）。主账户不要做市。主账户 12 月 10 日那笔 CRCL 多头不要写进群报。

2026-12-15 21:37 到 2026-12-16 10:18 北京时间跑过 CRCL。本金 $50，每边 0.3 张，库存上限大约 $15，日亏损 $1，回撤 $2，可用保证金低于 $30 拒绝。日志最后一行：`实盘已停 当天亏损达到1美元`，停前平掉 −0.3。停之前保证金大约 $49.00。钱包大约 $48.99，持仓 0，挂单 0。

那一晚大约 86 个来回，净大约 −$1.01。33 笔吃单止损。12bp 规则在循环延迟下实际大约 17bp。3 分钟高低点中位数大约 16bp，12bp 止损落在普通波动里。REST 一轮大约 20 秒。`allow_emergency_taker_exit` 保持 false。预检钱包必须在 40–80。

不要重启。不要把 live 接到主密钥。

## 2026-12-26 12:33 快照

进程没有重启。净额 = 已实现价差 + 资金费 − 手续费 + 返佣。权益还含未实现。

### 三本新规则（2026-12-17 18:26 起，约 8.7 天）

| 规则 | CRCL | NVDA | MU | 闪迪 | 权益合计 | 已平仓 | 来回 | 止损 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 规则1 | 999.23 | 999.65 | 999.65 | 999.57 | 3998.10 | −1.90 | 11 | 5 |
| 规则2 | 997.44 | 999.05 | 999.94 | 998.30 | 3994.74 | −6.58 | 21 | 15 |
| 规则3 | 997.38 | 996.17 | 1000.00 | 999.02 | 3992.56 | −7.44 | 32 | 19 |

规则2 还开着：NVDA 空 0.71 张，入场 140.77，中间价 139.61，未实现 +0.84；MU 空 0.11 张，入场 758.62，中间价 754.38，未实现 +0.47。这两笔按减仓挂单价成交，落袋远小于盯市。

规则1 已平来回：CRCL 止损 −0.441、被动 +0.168、被动 +0.016、止损 −0.504、被动 +0.168；NVDA 被动 +0.081、止损 −0.406；MU 止损 −0.426、被动 +0.159；闪迪 止损 −0.501、被动 +0.160。止损 5 / 11。

规则3 的 MU 价差合计仍是正的（+0.174），扣费后整本大约持平（−0.004）。NVDA 10 个来回 9 次止损。

### 旧 4bp（2026-12-15 16:10 起，约 10.9 天）

| 市场 | 权益 | 已平仓 | 来回 | 止损 | 中间价 |
| --- | ---: | ---: | ---: | ---: | ---: |
| BTC | 970.32 | −29.64 | 370 | 264 | 48926 |
| CRCL | 994.55 | −5.45 | 82 | 62 | 47.66 |
| NVDA | 990.31 | −9.69 | 119 | 87 | 139.63 |
| MU | 993.22 | −7.28 | 90 | 72 | 754.41 |
| 合计 | 3948.40 | −52.05 | 661 | 485 |  |

止损率 73.4%。BTC 还开着大约 −0.002 张。MU 还开着空 0.13 张。

实盘停在 12 月 16 日 10:18 时 CRCL 大约 40.28。现在大约 47.66。反弹这段旧 4bp 继续亏，不是「只有单边下跌才亏」。

### v2 CRCL

权益 49.68 / 50。24 个来回，17 次止损。

## 群通知

`python -m ondo_mm.group_report` 每小时五张图：旧 4bp、规则1、规则2、规则3、实盘状态。实盘卡片只读停掉的日志。本机 DNS 污染，连 `149.154.166.110`，SNI `api.telegram.org`。群聊 ID 在 `.env` 的 `TELEGRAM_CHAT_ID`。不要在日志里打印 token。

## 测试

```sh
python -m pytest tests/test_paper.py tests/test_notify.py tests/test_live_mm.py -q
```

YAML 用 ASCII 注释。Windows 默认 `read_text()` 可能是 gbk，中文破折号会让 `strategy-crcl-v2.yaml` 启动失败。

## 还没改的代码

这些只写在文档里，进程还按当前规则跑。

- 闪迪 40bp 止损仍然偏紧。
- 规则3 未平仓没有时间或浮盈上限，盯市会主导一张卡片。
- 实盘保持关闭，直到某一本已平仓来回扣费后平均为正，样本里既有下跌也有反弹。
- 仓位先不放大。

## 本机数据位置（不进 git）

- `data/btc_collect.db`、`data/paper/*.db` 旧 4bp
- `data/rule1/`、`data/rule2/`、`data/rule3/` 三本规则
- `data/paper-crcl-v2.db` v2
- `data/live-crcl.log` 已停实盘
- `data/rule1.log` 等启动日志
- `.env` 主密钥 `ONDO_KEY_ID` / `ONDO_API_SECRET`（不要做市）；子密钥 `ONDO_SUB_*`
