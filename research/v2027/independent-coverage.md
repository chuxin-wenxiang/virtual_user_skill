# 有多少人具备前后可比较的材料

在决定是否再跑一批回答前，先检查能观察到什么。只出现一次退款申请，能证明有人提出申请。申请后有一条本人追问，可以核对他在问什么。要比较同一条件下的个人看法，还需要更早的本人原话、核实条件是否相同，并保留未参与筛选的后续结果。

[批量核查程序](independent_coverage.py)只在本地运行。它复用 [alpha.28 逐人核查](../../skills/authentic-user-v2027/references/independent-alpha28.md)，另查来源、重复提交和访谈轮次。无模型请求、无联网、无档案回写。输出为分项的窗口数和去重人数。研究者仍需在获准的环境里核实上游记录并独立审阅语义。不能把 `reviewable` 报成已确认改变，也不能用它推断可推广范围。

## 先用合成资料核对

在仓库 `research/v2027` 目录下用 Python 3.10 以上版本运行。第一条命令使用[合成示例](../../skills/authentic-user-v2027/examples/independent-demo.json)。同一笔订单发生过退款申请，用户也追问了进度，但之前谈的是下单前退改说明，两次条件不同。`linked` 为 1，`same_context` 和 `reviewable` 均为 0。

```bash
python3 -B independent_coverage.py
python3 -B -m unittest test_independent_coverage
```

[测试样例](test_independent_coverage.py)中的 `example()` 另造了条件可比且来源已核实的正例。下面的最小示例在临时目录写一份合成批次，经文件入口读回。将任意一条记录的检查清空后，候选数应降到 0。

```bash
python3 -B - <<'PY'
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import independent_coverage as ic
from test_independent_coverage import example

case = example()
case.pop("archive")
with TemporaryDirectory() as path:
    f = Path(path) / "example.json"
    for expected in (1, 0):
        f.write_text(json.dumps({"format": ic.FORMAT, "cases": [case]}), encoding="utf-8")
        counts = ic.summarize(ic.load_batch(f, ic.DEMO / "profiles"))
        assert counts["criteria"]["reviewable"]["people"] == expected
        print(counts["criteria"]["reviewable"])
        case["checks"]["action-a"] = {}
PY
```

## 私有批次

为每个窗口准备最近可见调查 T0、排他截止时间 T2，以及中间独立发生并可核验的经历和原话。只提交截止前已获准使用的原始版本，留出答案单独封存。禁止把身份信息、真实清单、转写和结果原文提交到仓库。尽量在本地用稳定代号，勿通过昵称或电话号码猜测身份。

```bash
python3 -B independent_coverage.py --manifest "$PRIVATE_BATCH" --profiles-dir "$PRIVATE_PROFILES"
```

`PRIVATE_BATCH` 指向私有 JSON 文件，`PRIVATE_PROFILES` 指向含档案的根目录。文件限 8 MiB。顶层只有 `format`（值为 `timed-coverage-v1`）和数组 `cases`。一个窗口只交以下五项。

| 键 | 内容 |
|---|---|
| `subject`、`industry` | 与本地档案、订单归属核对过的主体键和行业代码 |
| `before` | T2，带时区、精确到秒或更细的时间。举例为 `2026-01-01T00:00:00+08:00` |
| `packet` | 完整的 [independent-history-v1 对象](../../skills/authentic-user-v2027/references/independent-alpha28.md#如何准备私有清单)，包括独立核对的订单归属和记录。用空的 `orders`、`rows` 保留没有补充资料的合格窗口 |
| `checks` | 以记录的 `key` 为键，值为下表规定的核验对象。未核查的记录可省略或给空对象。如填写非空核验对象，请完整给出所需字段 |

先核查来源才可把布尔值填为 `true`。脚本无法替代这一步。原始版本、首次可见时间和事件关联都须有依据。严禁用计划日、回填日、拉取时间或问卷时间给另一条记录补时间。

| 记录 | 所需核验项 |
|---|---|
| 事件 | `occurred`、`original`、`first_seen` 分别核实实际发生、原始版本、首次可见时点 |
| 所有原话，包括 T0 | `author`、`original`、`first_seen`、`context_checked` 分别核实本人、原始版本、首次可见时点、研究员已核过的情境。按决策者、对象、约束和可选方案定情境代码，避免只按话题归并 |
| 有明确事件指向的原话 | 另给 `event_match`。需要独立证实确指该事件，只有订单相同仍然不足 |
| `review` | 另给 `review_match`。核对原评价记录键、订单、作者和文字是否来自同一版本 |
| `followup_survey` | 另给 `open_text` 和两个稳定字符串 `invitation`、`answer_id`。核实是完成的本人开放填空、一份邀请、一个原始答案。不要将同一邀请下的多道题拆成多次独立表态 |
| `interview` | 另给 `transcript`。对象包含 `start`、`end`、`question`、`verified` 和原序数组 `turns`。每轮只有 `at`、`speaker`（`interviewer` 或 `respondent`）和 `text`。回查原记录后才能确认逐字稿、本人角色与话轮 |

## 读数与边界

- 每项按“至少有一条符合”计数。一个窗口可同时有合格和待核材料，不能把分项相加。同一人有多个窗口时，窗口数与去重人数分别报告。主体、行业、截止时间都相同的窗口只能交一次。合成对照和真实批次须分开跑。
- `baseline_text` 必须恰在 T0 且可逐字回查。`event` 与 `later_quote` 可分别出现。`response_only` 记录无订单但已绑定受访者的答复，不能作为事件证据。`linked` 要求 T0 早于事件，事件早于答复，答复早于 T2。事件与答复必须同人、同业、同单，发生不晚于各自可见时间，事件可见不晚于答复可见，二者都在 T2 前。
- `baseline_and_link` 还需 T0 原话。`same_context` 继续要求同一情境。`new_wording` 要求这次文字与包内全部在先原话不同，包括之前单独出现、没有关联事件的答复。比较时做 Unicode NFKC 规范化、忽略大小写和空白。改写或标点差异仍可能被计为新措辞。`same_baseline_order` 与 `other_order` 比较 T0 和新事件的订单，跨单时只能比较相似条件，不能写成同一次办理过程。
- `multiple_submissions` 标出同窗口里复用邀请或答案键的问卷。`ambiguous_turn` 标出问答不唯一、不相邻、时间错序或相同、超出通话区间、回答时间不符、整段尚不可见或转写未核实。`ambiguous_time` 标出前后配对中同一情境同刻有多条说法。`needs_source_check` 提醒缺证或标识不可靠。不同窗口和导出版本间的重复提交仍需上游核实。
- `reviewable` 要求同一组 T0 原话、事件和后续原话全部通过来源、情境、时序和新措辞检查。它只说明值得进一步读原文。程序不判断改口、情绪、因果、身份真实性或预测是否命中。保留所有窗口的纳入日志，另报因时间、归属或格式错误而被拒的数量。修复前不得默默去掉这些人后重算原试验。

下一步让独立评审核对旧要求是否仍适用、新事件指向什么、本人是否明说取舍改变。分别记录沿用、改变、条件不同和证据不足。最后再揭开另一时间点的留出反馈，单独比较跨档与个人表达。[既有 24 人试验](results-memory.md)只能为这一步提供问题线索。

## 基线提交后多久才能看到

若数据有延迟，先用 [baseline_timing.py](baseline_timing.py) 检查记录可见时间。它与前面的内容核查分开运行，无须正文、评分、标签、订单或留出答案。既有 `independent-history-v1` 对作为基线使用的调查仍要求当时可见。不得为使原流程接受次日才可用的基线而回填时间或把它移进正式访谈。

```bash
python3 -B baseline_timing.py
python3 -B -m unittest test_baseline_timing
```

第一条命令演示两个合成窗口。两人在第一天下午填答，次日上午 5 时有新事件，9 时截止。其中一份基线经核实在次日上午 6 时可用，赶得上截止，但在事件发生时还看不到。另一份的首次可见时间未知。没查到可见时间的记录不进入“已可见”或“迟到”的计数。

私有清单运行 `python3 -B baseline_timing.py --manifest "$PRIVATE_TIMING"`。JSON 顶层只有 `format`（`baseline-timing-v1`）、`synthetic`（合成数据为 `true`，真实为 `false`）和非空数组 `windows`。同一人、行业和截止时刻只保留一个窗口。文件限 8 MiB，所有时间都需有时区和秒，示例见[测试](test_baseline_timing.py)。

| 每个窗口的字段 | 核查内容 |
|---|---|
| `subject`、`industry` | 稳定的私有代号、行业代码，不用手机号或昵称 |
| `at`、`before` | 基线调查的实际提交时间、排他截止时间 |
| `has_text` | 布尔值，表示基线含有有效本人原话。不要写入原话 |
| `basis`、`available_at` | 有逐条原始版本的可查凭据时填 `verified_record` 和这份基线资料首次全部可见的实际时刻，包括用到的原话。缺证时填 `unknown` 和 `null`。不能用分区日期、分区创建时间或计划批次代填 |
| `event_at` | 已核实的新事件发生时间，必须严格在基线和截止之间。没有就填 `null` |

`observed` 为输入记录的核验结果。`known_in_time` 要求已知可见时间早于截止，等于截止计入 `late`。有独立事件时间时，另按基线早于事件可见、事件发生时尚未提前看到、无法判定分列。只有第一类具备在事件前冻结这份基线的时间条件。工具不核实上游声明或识别态度。

`hypothetical_next_day_hours_utc_plus_8` 对同一批窗口分别模拟次日北京时间 0、5、6、10、12 时统一交付，仅用于评估时间余量。`in_time_with_text` 检查有原话的基线按假定时刻能否赶在截止前。`room_for_next_date` 与 `room_for_two_dates` 进一步检查基线后一天或两天的材料按同一交付规则能否赶上。场景值不补写实际可见时间，不确认中间发生过事情，也不能据此给人入组。
