# 一句话能否保留本人的选择条件

两位住客都提到早餐，评分也一样。甲说“出门赶车，五点必须拿到早餐”，乙说“孩子过敏，必须能看清配料”。若都写成“我在意早餐服务”，读者就分不清谁需要什么。对甲可以概括为“我赶车时得在五点拿到早餐”。写成“早点开餐更好”会同时丢掉时刻和硬性要求。以上均为合成示例。

## 如何核对个人解释

1. **先找能区分两个人的细节。** 在同一行业的历史原话中查找对象、条件、例外和取舍方向。问自己，如果换成另一位评分相同的人，这句话还能原样成立吗？先写证据能支持的一条，首句应单独可读。保留改变含义的后文。不能为了简短截断否定、转述或反例。
2. **分开事实、推断和未知。** 过去发生过的事只按记录陈述。本人过去表达过的要求未必延续至今。能提出偏好假设时保留推断语气，不把一次要求改写成终身习惯。只有少量原话时，优先保留引用和具体追问，例如“这回几点出门？早餐在哪个时间拿到才来得及？”只有分数或标签时不补写个人条件。
3. **由审核者对照片段。** 按[访谈流程](../README.md)先审分句的来源和含义。任务含 `detail_check_for` 时，每项都要填 `detail_check`。本轮只查以原话为锚的 `topic_hypothesis` 和 `conditional_forecast`。历史复述、评分理由和结果句不能代替推断句的证据。已有的个人依据、来源、范围审核仍然生效。

| `state` | 使用条件 | `links` |
|---|---|---|
| `retained` | 解释本身保留了本人的具体条件，并且含义成立 | 1 至 6 项 |
| `too_general` | 只剩话题或宽泛理由 | 空数组 |
| `unclear` | 依据不足、无法精确定位或需要更多片段 | 空数组 |
| `rejected` | 分句或边界已拒绝，包含改换对象、方向、范围等错误 | 空数组 |
| `not_applicable` | 条目不在本次核对清单 | 空数组 |

每个对应项都有从零开始的 `clause_index`、该分句实际引用并审核过的原话字段 `ref`、在字段内逐字选取的 `source_span` 和在分句内逐字选取的 `answer_span`。两处片段各为 2 至 240 字，含至少两个字母、数字或汉字，无首尾空白，且在各自范围中只出现一次。两边允许不同措辞。每个关注点和有实质内容的条件分句都要覆盖。保留必要的“才”“除非”“不再”等限定。不得选用同一条目的另一句或另一个人的话。

脚本核对出处与位置，保存左闭右开的字符范围。只有套话时记 `generic_span`，为防止只摘“拿到早餐”而丢掉前面的“必须”，还会检查所摘片段所在的短句。有部分限制、强弱或时间方向疑点时记 `check_qualifier`。和 `too_general`、`unclear` 一样，这些解释按 `lead_only` 处理，只供追问。审核分歧留在本地记录里，脚本不会重写候选。指错字段、错句或漏项需要重新核对，不能改成通过。词表只能发现部分错误。文字对齐不保证意思正确，近义改写也可能被误拦。

## 如何分开核对事件和表态

要问的是“在同样条件下，本人后来是否明确改了选择”。只看评分、下单或退款进度都答不了。先约定行业、对象、比较条件和截止时刻，剔除重复、关联不清和当时不可见的材料。分三次独立阅读，每次只给一份 `card.json`，隔离历史对话与其他组答案。三组是同一人的三份材料，统计时仍按人计。

| 目录 | 能看到什么 | 可以判断什么 |
|---|---|---|
| `history` | 早期调查原话 | 过去的条件，后续未知 |
| `event` | 再加已发生的动作 | 办理进度，后续取舍仍未知 |
| `statement` | 再加关联同一事件的本人新原话 | 明确改口、明确延续或未知 |

### 先跑一个只问退款进度的合成例子

在解压后的 Skill 根目录，用 Python 3.10 或以上版本执行。脚本离线工作，不发起模型请求。

```bash
umask 077
D="$(mktemp -d)/check"
python3 scripts/attitude_check.py build --demo --dir "$D"
```

每组在自己的目录按 `card.json` 的 `template` 另存 `reading.json`，保留原 `card_sha256`。这个例子里，后来的话只说明正在排队。可以用下列已知答案检验文件流程。**只适用于这个内置例子**，不要把这些答案复制到研究材料里。

```bash
python3 - "$D" <<'PY'
import json, sys
from pathlib import Path
for key in ("history", "event", "statement"):
    folder = Path(sys.argv[1]) / key
    answer = json.loads((folder / "card.json").read_text(encoding="utf-8"))["template"]
    answer.update(verdict="unknown", reason="progress_only" if key == "statement" else "missing_statement")
    with (folder / "reading.json").open("x", encoding="utf-8") as out:
        json.dump(answer, out, ensure_ascii=False)
PY
python3 scripts/attitude_check.py verify --demo --dir "$D"
```

核对结果应有三项 `unknown`、`model_calls=0` 和 `confirmed_change=false`。无后续原话时提前断言会单记 `premature`。有后续原话时，只有同一人明确对照相同条件的取舍，才可填 `changed / explicit_revision` 或 `retained / explicit_continuation`。分别在新旧原话中提供各自唯一且有实质内容的 `old_span` 和 `new_span`，长度各 2 至 180 字。`unknown` 两处都留空，按题面说明填原因。没有改口证据时也不能认定维持。

### 有获准的独立资料时

使用[本地资料格式](independent-alpha28.md)和[合成字段示例](../examples/independent-demo.json)。普通访谈采用单一时间，明确晚到的记录不会回填。专项核查保留两个时刻，`at` 为实际发生或本人提交，`available_at` 为当时第一次可见。两者必须能独立核实，精确到秒并带时区。每条记录都要求 `at ≤ available_at`。来源只给自然日、处理时长、计划日期或分区更新时间时停止，记录缺口。

- 从预测截止点 T2 向前找本行业最后一次有效调查 T0。调查原话、评分、原始记录和订单归属要一致。分数应已可见。T0 的原话首次可见后才发生新事件 E。随后本人提交新原话 Q。严格要求 `T0 ≤ 首次可见(T0) < E < Q < T2` 和 `首次可见(E) ≤ 首次可见(Q) < T2`。
- 当前专项仅接受从 T0 起可见且唯一的三条链。基线为 `survey` 的 `direct_feedback`。E 用实际动作的 `occurred_at`。Q 用 `message` 或 `review` 的本人首版 `direct_text`，带相同订单和明确事件键。前后话语的 `context` 要一致，仍须核实含义。基线与事件可来自不同订单。多个相互冲突的事件、转抄、代写、后来编辑、重复问卷、无绑定的原话都不能用于直接判定。不得删掉矛盾资料来凑一条链。
- 只在获准的私有目录操作。`P` 为档案根目录，`SRC` 为该人的原始清单，`END` 为带时区的排他截止时刻。`WORK` 为私有新目录，放在档案和仓库外。核验人先检查来源，再逐项填写新文件 `proof.json`。缺证据保留 `null`，不能自动填为通过。

```bash
umask 077
python3 scripts/attitude_check.py fingerprint --profiles-dir "$P" --source "$SRC" \
  --before "$END" > "$WORK/checks.template.json"
```

| 核查内容 | 模板中的字段 |
|---|---|
| 使用范围、原始版本、未编辑、非转抄 | `source_permission`、`original_version`、`not_edited`、`not_a_copy` |
| 完整窗口、首次可见记录、时间精度 | `complete_window`、`first_seen`、`clock_precision` |
| 订单归属、基线作者、后续作者 | `verified_owner`、`baseline_author`、`later_author` |
| 动作实际发生、事件键、原话关联 | `event_occurred`、`event_key`、`statement_link` |

核验人只在有独立凭据时将对应项填为布尔值 `true`，另存依据。保留原 `visible_sha256`。检查表只绑定当时可见的记录和截止时间，不能证明上游真实。全部具备后方可分发各自的题面。

```bash
python3 scripts/attitude_check.py build --profiles-dir "$P" --source "$SRC" \
  --before "$END" --proof "$WORK/proof.json" --dir "$WORK/study"
# 三次独立阅读结束后，核对同一目录
python3 scripts/attitude_check.py verify --profiles-dir "$P" --source "$SRC" \
  --before "$END" --proof "$WORK/proof.json" --dir "$WORK/study"
```

缺项或冲突时退出码为 2，先查看 `screening` 或输入错误。目录和文件权限分别为 0700、0600。`binding.json` 只给协调人。题面仍包含私有原话，不外传。核对只确认材料、作答、摘录的位置能对应，所有读法均为候选。真人研究须另设独立判定、保留分歧与未知，分别报告可用人数、提前断言数、变化与延续的漏判和误判。没有合格窗口时，这些识别率都无法估计。

[查看本轮对照结果与限制](https://github.com/chuxin-wenxiang/virtual_user_skill/blob/v2027.0.0-alpha.29/research/v2027/results-hotel.md)
