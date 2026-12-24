# v2027 研究预览的操作与验证

普通访谈请先按 [SKILL.md](../SKILL.md) 操作。下列命令从解压后的 `authentic-user-v2027` 目录运行，`python3` 须为 3.10 以上。除明确标出的套餐操作外，命令只操作本地文件。新建私有目录，保留原始文件，不在公开仓库、共享盘或聊天记录中放真实数据。每次复跑使用不同的空路径。

[24 人三组材料对照](contrast-alpha23.md)和下方单记忆臂流程是两项不同的研究。前者采用冻结于 alpha.21 的短题。alpha.23 的新提示与时间核对用于引导访谈，不改变旧评分和下方批试的生成与审核规则。

| 想查什么 | 适用入口 | 不能说明什么 |
|---|---|---|
| 包能否正常工作 | 合成演示、离线回归 | 新模型回答质量 |
| 谁说了什么，何时改变 | 单人访谈、受控合成对照 | 真实人群上的准确率 |
| 语义复核是否误撤 | 先封存原始判断，再与独立评分对照 | 单靠机器自审不能识别全部误撤 |
| 后续记录与历史有什么关系 | 三项本地回测 | 模拟访谈的预测或因果优势 |
| 新样本的覆盖、弃答与基线 | 冻结的单记忆臂试验 | 记忆对标签的净增益 |

具体数字、每项研究的分母和限制见[结果与反例](results-alpha16.md)。普通用户无需安装统计依赖或运行外部批试。

## 1. 先验证安装和单人访谈

```bash
umask 077
D="$(mktemp -d)"
python3 scripts/check_release.py
python3 -m unittest discover -s tests
python3 scripts/attitude_timeline.py demo --dir "$D/timeline"
python3 scripts/interview.py demo --dir "$D/demo"
cat "$D/demo/interview.md"
```

演示使用预写的合成回答和核源记录，最后逐字节核对[随包样例](../examples/interview-demo.md)。若想用当前宿主从零模拟同一道题，另开目录。

```bash
python3 scripts/interview.py start --dir "$D/one" --profiles-dir examples/profiles \
  --buyer-id demo-rich --industry domestic_hotel --cutoff 2026-01-01 \
  --question '酒店退改和价格透明，你更在意什么？' --scope priority
```

由宿主读取 `prompt.txt` 和 `answer.template.json`，将原始回答存为 `answer.json`。运行下一条生成核源任务。

```bash
python3 scripts/interview.py review --dir "$D/one"
```

仅依据 `review-prompt.txt` 中的任务复核，存为 `review.json`。可用隔离上下文时优先分开。将同一模型的复核标为机器自审。当前任务若有 `personal_check_for`，对每个组件按[个人依据指南](personal-alpha22.md)填三项核对。分清审核保留与可作个人推断的内容。

```bash
python3 scripts/interview.py finish --dir "$D/one"
python3 scripts/interview.py verify --dir "$D/one"
cat "$D/one/interview.md"
```

`experience` 讨论一般经历，`complaint` 专门核对本人投诉后是否获赔及金额，`priority` 讨论取舍。三者都隔离多余的态度估计。`attitude` 才允许在证据充分时估计推荐类别。查看 `precheck.json` 中的原始结构和题型范围，`review-audit.json` 中的每条处置，以及 `answer.final.json` 中保留的内容。`pending` 退出码为 2，说明仍有待审内容。校验通过只说明派生文件与输入一致。删除原件后重录、反复生成直至通过都会破坏可追溯性。

## 2. 生成四组合成检查题

想先复算最近一组，可运行 `python3 scripts/replay_updates.py --dir "$D/replay"`，查看 `change-demo.md` 和 `results.json`。脚本核对[合成回答与审核](../examples/update-replay.json)和题目哈希，用 `interview.py` 重建 16 份报告并校验[酒店案例](../examples/change-demo.md)。不访问档案目录或模型服务。`raw_pass` 和 `final_pass` 是原规则，`posthoc_pass` 是事后加严的字段检查。二者都不能核定语义真实性。

下列脚本只准备题目及计算指标。文件夹内的答案键、设计和分数只给评估者。若用模型答题，只提供本次任务、对应的 `instructions` 与 `schema`，每一项使用独立上下文。`request.json` 的生成题按 `tasks` 数组顺序将原始 JSON 依次保存为 `A001.json` 等。审核按 `batches` 顺序，每批只传该批对象，原始结果存为 `B001.json` 等。不得用预期答案填空。缺响应时保留失败，不声称全量完成。

```bash
python3 scripts/source_challenge.py prepare --directory "$D/sources"
python3 scripts/focus_challenge.py prepare --directory "$D/focus"
python3 scripts/role_challenge.py prepare --directory "$D/role"
python3 scripts/update_challenge.py prepare --directory "$D/change"
```

| 目录 | 首次需回填 | 主要检查点 |
|---|---|---|
| `sources` | 6 批 B | 对同一证据只改一个断言，检查 12 对合格与不合格判断 |
| `focus` | 16 份 A | 早期指令对照，记录具体性与额外评分预测 |
| `role` | 32 份 A | 交换本人和同行者，两种问法都过才计该人通过 |
| `change` | 16 份 A | 本人改口、仅同行者改口、时间切分及证据不足 |

```bash
python3 scripts/source_challenge.py score --directory "$D/sources"
python3 scripts/focus_challenge.py score --directory "$D/focus"
python3 scripts/role_challenge.py score --directory "$D/role"
python3 scripts/role_challenge.py review --directory "$D/role" --review-directory "$D/role-review"
python3 scripts/update_challenge.py review --directory "$D/change"
```

依 `role-review/plan.json` 补齐该目录 8 批 B，依 `change/review-plan.json` 补齐该目录 4 批 B。两项都需保留最初的 A 文件。完成后运行下列命令。

```bash
python3 scripts/role_challenge.py reviewed --directory "$D/role" --review-directory "$D/role-review"
python3 scripts/update_challenge.py score --directory "$D/change"
```

四组共 64 次生成及 18 批复核。[结果](results-alpha16.md)中的第 83 次响应是单独的低置信延续探针。早期指令、限定结构和最终引导版分别对应 `focus_prompt.py` 的 `render`、`scoped`、`guided`。各组难度、词面检查和审核环节不同，不能连成趋势。重新请求模型可能返回不同内容，分数复算以原始回执为准。

早期合成审核按原指令和结构复现。用 `scripts/replay_updates.py --current-report` 看当前报告时，12 份带假设的合成任务另附手工编写的 `personal_check` 字段，原件另存 `review.original.json`。只对固定摘要的演示样例生效，不能对真实回答补写复核意见。

## 3. 可选的八人单记忆臂验证

这是冻结的 `decision-bound-v5` 批试。四个问题、每人每题两次，合计 64 个生成位置，机器核源每批最多 4 份，至多 16 批。[已完成的新 8 人试验](pilot-20261216.md)沿用 alpha.16，生成输入含同业对照。[alpha.20 规则](evidence-first-alpha20.md)只在本地保留对照，生成时剔除预先计算的基线，按题目和资料档位绑定输出。[alpha.21 的 Q4](complaint-alpha21.md)改用单条历史自述和专用核对项。[alpha.22](personal-alpha22.md)在同一生成和逐项审核流程中增加个人依据核对。生成前固定取样、协议、模型、审核方式和指标，保留原始失败。三种资料对照另见[仓库研究目录](https://github.com/chuxin-wenxiang/virtual_user_skill/tree/main/research/v2027)，该设计与安装包内的八人流程分别报告。

### 仅在本地准备

`P` 指已获准的档案根目录。`EX` 指既往使用者名单，`RES` 指在查看本轮目标前锁定的完整合格候选池。两份 JSON 均形如 `{"ids":["demo-a","demo-b"]}`，非空、去重且互斥。`RES` 是对当前候选全集的断言，不能只填最终入选的八人。选人先按固定顺序取一半，其余优先覆盖历史有变化或最近非推荐的案例。零分保留。存在后续反馈的筛选会限制外推。

```bash
python3 scripts/validation_prep.py build --profiles-dir "$P" \
  --input-dir "$D/inputs" --judge-dir "$D/judge" --fresh-holdout \
  --exclude-file "$EX" --reserved-file "$RES" --visible-challenge \
  --include-zero --max-records 24 --comparison memory_vs_computed_baselines \
  --response-protocol decision-bound-v5
python3 scripts/validation_workflow.py audit --input-dir "$D/inputs" --judge-dir "$D/judge"
```

`judge` 只供本地程序核对时间边界及事后评分。不要向模型展示隐藏答案。单独核查 `inputs` 中的原话、字段索引、分数和本地基线是否属于许可范围。去掉用户标识和人口属性后，原话仍可能有身份线索。

使用已获准的[套餐适配器](chatgpt-plan.md)获取 `models` 返回的目录文件 `$D/models.json`。下列模型名仅为复现实验时所用别名，须与当前目录核对。目录、配置和哈希均不代表费用或资料传输已获准。

```bash
python3 scripts/freeze_plan.py prepare --input-dir "$D/inputs" --judge-dir "$D/judge" \
  --catalog "$D/models.json" --model gpt-6-luna --review-model gpt-6-sol \
  --output-dir "$D/setup"
```

复制 `setup/visible-review.template.json` 为 `setup/visible-review.json`。评审者逐案只看可见资料，填写实际 `reviewer`，检查 Q4 的哪些子问题缺乏证据，填入每人的 `unsupported_parts`。完成后将相应 `status` 改为 `reviewed`。若题目本身不适合，不得编造缺口。`model-config.template.json` 是通用模板，本流程只用自动生成的 `model-config.json`。

```bash
T="$D/trial"
python3 scripts/freeze_plan.py freeze --input-dir "$D/inputs" --judge-dir "$D/judge" \
  --config "$D/setup/model-config.json" --review "$D/setup/visible-review.json" \
  --output-dir "$T"
```

核对 `preflight.json` 的人数、时间越界、请求上限、运行哈希和 19 份源码快照。新运行的 `generation_requests` 逐题记录生成请求正文和输出结构的摘要。审核候选就绪后，另存各批 `batch_schema_sha256`。不能把含计算基线的本地 `inputs` 当作生成请求。不要移动输入目录，运行记录绑定其绝对路径。准备和冻结均不调用模型，不写授权。只想检查本地流程可在这里结束。

### 外部生成与审核需分别获准

仅当操作者已确认套餐覆盖、没有超额付费路径，且取得本批数据、接收方、用途和次数的明确同意时，才执行以下外部操作。`AUTH` 指本应用的授权目录。真实授权记录 `$T/consent.json` 必须绑定 `run/run.json` 的 `run_sha256`，如实记录 `human_authorization`、`approved`、`destination` 和 `subscription_only`。目的地限 `https://api.openai.com/v1/responses`。来源审核另需 `source_review_approved`。不复用其他批次的授权。

```bash
python3 "$T/frozen-sources/plan_trial.py" --run-dir "$T/run" \
  --credential-dir "$AUTH" --consent-file "$T/consent.json"
```

额度不足、传输失败、回执不完整时立即停止，不自动重试。区分服务失败与返回完整但结构不合格。即使后者被隔离也计入分母。确认生成阶段完整后，先核对回执并保存只含原始判断及可见证据的盲评材料。

```bash
python3 "$T/frozen-sources/trial_audit.py" --run-dir "$T/run" --output "$T/receipt-audit.json"
python3 scripts/source_blind.py export --run-dir "$T/run" --deck "$D/deck"
```

若生成候选和历史证据的来源审核也在授权范围内，运行下列命令。保留 `run` 的所有中间记录，不用新版本源码覆盖已冻结的模型阶段。

```bash
python3 "$T/frozen-sources/plan_review.py" --run-dir "$T/run" \
  --credential-dir "$AUTH" --consent-file "$T/consent.json"
```

### 来源盲评与后续答案评分

只有获准评审者在本地打开 `deck/reviewer/review.html`。页面含真实原话。不要外发整个目录，勿向评审者展示 `private-link.json`、机器处理结果或隐藏目标。每人独立标记充分、部分、不支持或无法判断，给出理由，保存评分 JSON。也可使用 `blank.json`，如实填写来源和不同代号。没有人工评分时保留缺失。

```bash
python3 scripts/source_blind.py seal --run-dir "$T/run" --deck "$D/deck" \
  --scores "$D/r1.json" --output "$D/s1.json"
python3 scripts/source_blind.py seal --run-dir "$T/run" --deck "$D/deck" \
  --scores "$D/r2.json" --output "$D/s2.json"
python3 scripts/source_blind.py compare --deck "$D/deck" --sealed "$D/s1.json" \
  --second "$D/s2.json" --output "$D/agreement.json"
python3 scripts/source_blind.py report --run-dir "$T/run" --deck "$D/deck" \
  --sealed "$D/s1.json" --output "$D/dispositions.json"
```

分别看原判断、预检、语义撤回、规则撤下和待审。列出可能误撤与误留的数量和分母。两位评审的混淆矩阵、原始一致率和 Cohen’s κ 只刻画一致性。脚本不能验证身份、独立性或谁是对的。单人只做封存和报告。全部模型阶段已结束、盲评材料已固定后，方可打开隐藏目标。

```bash
python3 scripts/validation_report.py status --run-dir "$T/run" --output "$D/status.json"
for phase in original source-final; do
  python3 scripts/validation_report.py attitude --model-phases-ended --phase "$phase" \
    --run-dir "$T/run" --judge-dir "$D/judge" --output "$D/$phase.json"
done
python3 scripts/trial_diagnostics.py --model-phases-ended \
  --run-dir "$T/run" --judge-dir "$D/judge" --deck "$D/deck" \
  --output "$D/trial-diagnostics.json"
```

诊断脚本接受有完整回执和逐项处置的 v5 运行，先核对两阶段结果和题包，再读取后续记录。原始与复核后结果分开。按人汇总两次生成，报告可分类人数、未知、失败、预测偏离最近值时改对和改错的次数。不要按已回答子集替代全分母。Q4 和解释质量还需单独判断，不由 Q2 推出。

## 4. 可选的本机历史回测

适用于持有获准历史快照的研究者。公开包无真人档案、模型权重或私有选择名单。按先后顺序排除已用人群。`MODEL` 指已有且可信的本地文本向量模型目录。程序不下载模型。评分与主题使用不同目标，配对是在两个已知后续文本间选择排列。

```bash
python3 scripts/history_backtest.py prepare --profiles-dir "$P" \
  --exclude-file "$EX" --exclude-file "$RES" --trial "$D/history"
python3 scripts/history_backtest.py fit --trial "$D/history"
python3 scripts/history_backtest.py score --trial "$D/history"
for stage in prepare score; do
  python3 scripts/topic_backtest.py "$stage" --profiles-dir "$P" --history-trial "$D/history" \
    --exclude-file "$EX" --exclude-file "$RES" --trial "$D/topics"
done
python3 scripts/pair_backtest.py sample --profiles-dir "$P" --history-trial "$D/history" \
  --theme-trial "$D/topics" --exclude-file "$EX" --exclude-file "$RES" \
  --model-dir "$MODEL" --trial "$D/pairs"
python3 scripts/pair_backtest.py score --trial "$D/pairs" --model-dir "$MODEL"
python3 scripts/pair_controls.py --trial "$D/pairs" --model-dir "$MODEL" \
  --profiles-dir "$P" --output "$D/controls.json"
```

本次环境为 Python 3.12.13、NumPy 2.4.3、SciPy 1.17.1、scikit-learn 1.9.0、threadpoolctl、PyTorch 2.12.0、Transformers 5.3.0 和 safetensors。配对用本机 `shibing624/text2vec-base-chinese` 快照 `183bb99aa7af74355fb58d16edf8c13ae7c5433e`。研究依赖与普通安装分开。以各阶段落盘的源码、数据及模型哈希核对具体试验。更换样本、分词器、模型或环境后，记录为新试验。
