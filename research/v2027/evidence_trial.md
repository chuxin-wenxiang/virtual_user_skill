# 同一个人、三种历史材料

这项独立研究检验两个问题。加入评分与时间以后，能否更好地估计留出反馈中的评价类别？再加入本人原话，能否提出更具体、有依据、与后来反馈更吻合的假设？

[脚本](evidence_trial.py)只在本地准备对照、核对文件、导出两类评审页面和按人计分。[第一批 24 人材料对照](results-20261224.md)和[第二批 24 人时间对照](results-time-update.md)均已完成全部请求，独立评分待收。两批分别使用冻结的简短研究题，不能把这个实验视作[正式访谈](../../skills/authentic-user-v2027/SKILL.md)的端到端性能测试。[此前 8 人试验](../../skills/authentic-user-v2027/references/pilot-20261216.md)是单记忆组，不能补作这三组里的任何一组。

## 在相同资料上比较个人记忆

[记忆专项](memory-trial.md)及[第三批 24 人结果](results-memory.md)固定全部可见历史材料，依次比较 alpha.24 完整材料题面、增加动态索引、再加入行为机制核查。新建配置用 `"design": "memory-ablation-v1"`。只做离线演示可运行 `python3 evidence_trial.py demo --memory --dir "$D"`。使用全新私有目录。不能给已开始的试验改设计或套用另一套评分器。

## 按时间对照的新设计

使用 [survey-update-v1](history_update.py) 时，先看[新一批 24 人的时间对照和边界](results-time-update.md)。同一套分题协议支持三种设计。默认设计按材料种类递增，下表只适用于默认设计。按时间对照要在本轮新建的私有配置最外层加 `"design": "survey-update-v1"`。已有试验不能切换。

| 条件 | 何时截止 | 可见内容 |
|---|---|---|
| A · `earlier` | 最近一次调查前 | 较早的同业标签及其调查时点次数、调查时间与分数、反馈时间与原话 |
| B · `survey` | 包含最近调查 | A 加最近调查时间、分数和标签增量。历史编号不变 |
| C · `full` | 包含同期原话 | B 加该调查时点的原话和时间。原话的附分不进题目 |

在仓库根目录执行以下命令，使用单个合成档案走通两种结构和评分流程。演示故意包含缺答、无效与弃答。没有真实人数或模型请求。

```bash
WORK="$(mktemp -d)"
python3 research/v2027/evidence_trial.py demo --time-update --dir "$WORK/time"
```

`survey-update-v1` 需要同业至少两次有分调查，较早段有标签和原话，新增时点有原话。拒绝不同分数冲突、缺失必要资料或调查之后至留出之前仍有其他合格记录的输入。研究报告中的最小间隔、风险筛查、历史去重和抽样分层在本地选人阶段执行。协议本身不检查这些入样条件。两道题分别追加相同的个人细节或时间核对要求，同题三组相同。用脚本导出的结构按位置绑定，不得把较早组缺失的证据补进去。固定 `design` 的清单、回执和封存文件不可混用。

## 先确认使用哪个研究协议

- **12 月 24 日第一批 24 人三组试验**使用 [原始 `evidence-contrast-v1`](https://github.com/chuxin-wenxiang/virtual_user_skill/tree/1ead3c7d1f5c6c4fe4acdb1e02338733566d6e2b/research/v2027) 和当时的 alpha.21。继续核对页面及计分须使用原冻结代码。补充分析可以在原冻结环境另行加载[事后诊断工具](https://github.com/chuxin-wenxiang/virtual_user_skill/tree/ff0148aa0ea48c3d713ca9b81a0a5a270a8eebf9/research/v2027)，核实 `evidence_trial` 与 Skill 脚本仍来自原冻结目录。
- **新建研究**使用本目录的 `evidence-contrast-v2`。两道题分别准备指令和输出结构。研究协议编号与 Skill 的发布标签分开。两版不共用试验清单、回答或评分页。禁止替换旧文件或改摘要让旧试验通过新校验。
- 旧版 216 次原因题中有 149 次方向非空。旧提示同时描述两道题，旧服务端格式允许两种方向，这些因素是否导致答错题仍不明确。新协议已用于另一批用户的时间对照。两批样本、输入和约束均有变化，不能将差异归于单一原因。分别保留各组有效、弃答、无效和未答位置，同时核对[同人同轮作答覆盖](diagnostics.md#拆分共同作答和单边作答)。

## 先试合成演示

从仓库根目录执行，Python 3.10 以上，只用标准库。安装 ZIP 不含本研究目录。

```bash
cd research/v2027
umask 077
D="$(mktemp -d)"
python3 evidence_trial.py demo --dir "$D/trial"
python3 -m unittest test_evidence_trial test_evidence_questions test_question_formats test_paired_coverage
```

用本机浏览器打开 `$D/trial/source-reviewer/sources.html` 和 `$D/trial/reviewer/themes.html`。前者只看引用的历史，后者只看假设与后续文字。演示使用 1 位虚构用户、18 个答题位置、预写回答和预写评分，故意含错引、未答、弃答和重复错误。`supported-rated-summary.private.json` 是演示报告。测试还用 24 位合成人物复核 432 个预定位置，固定漏答 48 个。所有演示数字只验证脚本。另有[分题测试](test_evidence_questions.py)使用 24 份虚构档案、432 个预写合成回答检查两题材料一致、格式分开、来源和后续分别核验以及报告复算。没有生成模型请求、购买额度或自动发送功能。

## 默认设计

| 组 | 题目可见的材料 | 配对差异怎样解释 |
|---|---|---|
| `tags` | 同业、历史问卷标签及各标签出现的不同调查时点数 | 标签对照 |
| `time` | 上述全部材料，再加调查时间、同一时间的评分集合和反馈时间列表 | 评分与时间一起增加，无法把两者的贡献再拆开 |
| `text` | 上述全部材料，给反馈时间列表中每一条补上原话 | 相对 `time` 只增加反馈文字。文本长度与书写风格仍可能影响结果 |

- 同一人只用一个行业和截止时间。只取严格早于截止时点的资料。调查与原话不按同一时间拼接成一笔经历。标签同一时点只计一次，原样保留零分和同一时点的不同分数。反馈以时间和原文去重，同一时点的不同原话分别编号。
- 先固定完整同业窗口，不按文本相关性选材。标签不空，至少两个有分数的调查时点及一条可用原话。任一组超过统一字符上限时整次准备失败。不得静默删人、单独截短某组，或按答案换人。限制的是相同上限，实际长度不同。
- 每人两题、三组、每组各三次。Q2 估计留出同业文字反馈所附的 NPS 类别，Q3 只给一个可核实的解释假设。组间题目、指令和字段相同。每个人每题轮换顺序，各组在三个位置各出现一次。按随机区块顺序执行，同一位置独立上下文。不能用前一轮的回答补历史。模型可能从内容推断组别。
- 标签、时间和反馈编号分别以 `T`、`S` 和 `V` 开头。评分冲突时，最近时点的对照为未知。历史众数剔除分数冲突时点，同票取最近类别。两个脚本对照均留在本地。不得提前告诉生成模型。
- 只比较材料条件。实际使用时，还须预先锁定样本、排除名单、模型、服务参数、同一组预算、主次指标和停止规则。工具不证明外部请求用了哪种服务、费用来源、未挑选回答或真实调用顺序。

## 经授权的本地操作

须另行获得本次资料、评审范围及模型处理的授权。**不要把目录发给模型**。脚本不会检查服务账户或发起请求。真实评审材料、答案、评分和映射全部留在受限目录，评审页面可能含身份线索。页面不加载外部资源，浏览器下载仍须选择本机私有位置。

### 1. 准备与核验

用一个本地 JSON 对象作 `SPEC`，含 `seed`（固定 8–64 位文字、数字、下划线或短横线）、`model`（固定模型名）、`max_prompt_chars`（500–40000）、`max_output_tokens`（128–4000）、`exclude`（先前用过的 ID 字符串列表）和 `people`（1–64 条记录，每条只能有 `buyer_id`、`industry`、`cutoff`）。行业代码见技能脚本。截止时间按北京时间解释无时区值，填写带时区的准确时间。留出的目标为正好处于该时点、同业且具有明确分数的唯一有效反馈文本。不能切换成邻近反馈或其他问卷。样本外的互斥性须与私有台账核实，程序只校验提供的排除名单。

```bash
python3 evidence_trial.py stage --dir "$RUN" --spec "$SPEC" --profiles-dir "$PROFILES"
python3 evidence_trial.py verify --dir "$RUN" --spec "$SPEC" --profiles-dir "$PROFILES"
```

`RUN` 须是仓库外一个尚不存在的目录。将首次输出的 `manifest_sha256` 另存为 `M`。在本地重算完整来源和脚本摘要，严格比较各请求文件。脚本读取本地档案并对整个输入做摘要，未来信息只影响私有完整性校验，不进入任何题目。可见标签、原话包含已知账户标识或昵称时会拒绝。其他线索仍需人工检查。`study.private.json` 中的 `rows` 是计划顺序。仅 `requests/<slot>.txt` 是该次输入，须在确认授权、费用和封存条件后通过独立流程执行。无自动提交入口。

#### 每道题只给本题的说明和输出格式

[分题说明](evidence_questions.py)按本次题号选择。Q2 只给分档规则，方向接受三个类别或 `unknown`，未知的后续不能作为已知事实。Q3 要求保留一项可追问的具体限制并区分说话人，方向只接受 JSON `null`。同一道题的基本说明与格式跨组三轮相同。记忆专项给 B、C 额外的核对说明，其他两种设计保持各组说明相同。同一人的同一组在两题里收到相同的历史材料。清单保存两种结构和每个位置对应的结构摘要。[分题格式核对](question_formats.py)可以在本地验证实际准备使用的结构。以下示例只在本机准备和核对，没有请求功能。`folder` 与 `root` 是私有试验目录与档案目录的 Path，`spec` 是读取后的本次方案，`M` 是首次准备时独立保存的摘要。

```python
import evidence_trial as et
import question_formats as qf

key = et.verify(folder, spec, root, False)
et.require(et.digest(key) == M, "Study changed")
prompts = et.read_prompts(folder, key)
config, binding = qf.freeze(key, prompts)
et.vw.save(folder / "question-formats.private.json", config)
# 首次生成时将 binding 另行保存。之后每题从保存的文件及摘要复核
saved_formats = et.au.read_object(folder / "question-formats.private.json")
for row in key["rows"]:
    slot = row["slot"]
    schema = qf.for_slot(saved_formats, binding, M, slot, prompts[slot])
    et.require(et.digest(schema) == row["schema_sha256"], "Question schema changed")
```

只将单个位置的输入和对应结构用于该题。实际执行端须另存收到的结构与请求回执。程序能证明本机准备的内容一致，不能单靠清单证明外部服务执行了何种限制。授权和套餐条件满足时先用合成资料检查执行端支持情况，禁止静默放宽格式或补问。

`shape_ok` 只核对结构。题内编号、重复引用、弃答条件及时间引用仍以 `valid_answer` 和原封存程序为准。封存后用 `format_audit(key, responses, saved)` 统计首个错误。`q3_review_cues` 还按组和作答状态报告原因正文中评分词的出现次数，供检查是否答非所问。历史分数可能与问题相关，隐含的分档判断也可能不含匹配词。此项不决定语义、不改分，也不恢复无效回答。

### 2. 封存所有答题位置

导入文件 `RESP` 是一个 JSON 对象，含 `manifest_sha256`、`synthetic`（真实试验为 false）和 `responses` 列表。每条回执包含 `slot`、`prompt_sha256`、`model`、`output_tokens`、唯一的 `response_id` 和原始 `answer`。答题结构只含 `direction`、`reason`、`refs`。Q2 方向是 `promoter`、`passive`、`detractor` 或 `unknown`，Q3 方向为 null。非弃答需一个 160 字以内的理由和 1–4 个本题引用。弃答需空理由和空引用。不要改写原回答或补写未答位置。

模型生成和任何模型审核都已结束后，才声明 `--model-phases-ended`。额度不足时停止，已经完成的按实保留，不能借此继续请求。封存成功后独立保存 `answer_seal_sha256` 为 `H`。

```bash
python3 evidence_trial.py seal --dir "$RUN" --spec "$SPEC" --profiles-dir "$PROFILES" \
  --manifest-sha256 "$M" --responses "$RESP" --model-phases-ended
```

错题、重复回执、模型或预算不符会拒收整份，需查明原因。缺失位置按 `missing`、结构不合格按 `invalid`、明确未知按 `abstained` 单独保留。三者都在分母。完整性校验不能证明回执真实性或独立性。原始回执仍须在本地独立留存和核对。

### 3. 先核来源，再对照后续文字

以下命令使用 Bash 数组或 zsh 数组。只在生成阶段已结束且首次摘要已另行保存后执行。不同的评审独立评分，完整提交前互不讨论。每一类需要两份完整评分。代号不能重复。

```bash
args=(--dir "$RUN" --spec "$SPEC" --profiles-dir "$PROFILES" --manifest-sha256 "$M" --responses "$RESP" --seal-sha256 "$H")
python3 evidence_trial.py sources "${args[@]}"
```

只让来源评审打开 `source-reviewer/sources.html`。这里核对当时所选字段能否支持答题者给出的判断，不使用后续资料。充分支持给 2，部分支持给 1，不支持给 0，无法判断单列。收齐两份导出原件，先在独立位置保存校验值。倘若没有合格回答，保留全体未答，不创建空评分。只有回答中实际引用的字段会出现，不能据此排除未选原文中的矛盾。

```bash
python3 evidence_trial.py deck "${args[@]}"
```

`deck` 和 `report` 都会先复建并核对来源页面与映射，然后提取留出答案。没有来源题包、页面被改动或目录里夹了其他文件时停止。零个可评分判断可以保留空题包，仅报覆盖。核对通过并不证明已有独立评分。

另两名评审只打开 `reviewer/themes.html`，只给 Q3 假设与留出文字的主题匹配度评分。具体条件和含义对得上给 2，只有话题相同给 1，无关或矛盾给 0，无法判断单列。页面随机打乱同类题，隐藏组别和人的编号，但引用类型、措辞和重复反馈可能让评审猜到组别或看出是同一个人。代号、独立性与工作顺序由协调人核实。不能把两类评分混在一起。

### 4. 报告与解释

生成阶段结束、答案与来源评审材料封存后，可另做[变档与个人差异诊断](diagnostics.md)。它保留全体计划位置，报告哪种变动被漏掉，分别计算两人的相似度，不生成任何人工分数。

```bash
python3 evidence_trial.py report "${args[@]}" --support-scores "$S1" "$S2" --scores "$T1" "$T2"
```

四个路径指向本地导出的完整评分。省略某类参数就不计算相应结果。不同模式各保存一份，已有结果不覆盖。评分页面支持草稿续填，草稿不可作为完整评分提交。输出包含评分文件摘要。

- Q2 所有计划位置中命中记 1，其余记 0。对照最近值和众数，单列类别改变的命中、沿用、偏离、因缺答失分、同人三次方向相同及三次都错。某类别无目标时不计算三类平均召回。
- Q3 每人每次两名评审得分之和除以 4。无法判断不加分，分母不变。报告保留分歧和无法判断。没有整套主题评分时不计算主题得分。
- `fully_supported_score` 只给两名来源评审都判充分支持的回答计入原有得分，不删其他位置。`fully_supported_paired` 按相同分母比较三组。只有来源复核时，Q3 暂报支持分布。部分支持、无依据、无法判断按任一评审命中计数，三者可有交集。
- 每人先平均三次，再逐人配对相减。报告按人等权，包括较高、较低和持平人数，以人为单位重复抽样 4,000 次，给出描述性 95% 区间。少于两人不报区间。不能把重复回答当成独立人数。预先选择主要比较，避免挑选结果。假设与后续主题相似不证明预测了本人动机。
- 这项研究只测 Q2、Q3 的材料差异，问卷频次、赔付与误撤另行核查。应同时报告原始表现、覆盖率以及有依据时的得分。正式使用前仍需新的授权样本、人工评分和独立复验。


## 时间对照的离线复算

仅用于带 `survey-update-v1` 标识的新试验。先按上面流程封存全部模型响应并创建来源评审页，保存初次核对通过的摘要。下列命令在仓库根目录运行。`DIR` 是本机研究目录，`PROFILE_ROOT` 是已授权的档案目录，`SPEC` 和 `RESP` 分别指向原始配置和汇总回执，`MANIFEST` 与 `SEAL` 分别是原始清单和回答封存摘要。

```bash
python3 research/v2027/update_diagnostics.py \
  --dir "$DIR" --spec "$SPEC" --profiles-dir "$PROFILE_ROOT" \
  --responses "$RESP" --model-phases-ended \
  --manifest-sha256 "$MANIFEST" --seal-sha256 "$SEAL"
```

默认只算转向、作答覆盖、引用、字面细节等，`matching` 留空。若已有核验过的本地编码器，在首次运行时额外传 `--encoder "$LOCAL_WEIGHTS" --encoder-sha256 "$WEIGHTS_DIGEST"`，不下载模型。校验摘要为 `evidence_trial.digest(pair_backtest.model_digest(path))`。每次输出 `update-diagnostics.private.json`，已有结果不覆盖。程序核对原始封存及来源评审页，之后才取留出目标。该文件仅含诊断，人工主比较仍须走上面的四份原件计分。

- Q2 区分可见两端升降和较晚反馈附分相对最近调查的升降。同时报告全部计划位置、两组均答的位置、弃答与单边作答。类别变化只说明分类不同。估计跟随新档不表示理解本人改变的原因。
- Q3 引用按原话编号匹配。字符指标使用连续汉字或英文字母，在模板、标点和字段边界处断开。剔除通用词、标签片段和同业其他人的反馈片段。新文字独有的片段还要排除本人早期说法。单人行业没有同业对照。词面命中不等于原意正确，未命中可能是准确意译。
- 配对一次固定，主要条件为同业同后续档位，另列同业不限档。隐藏档位只在封存后用于评价。比较自己的历史或模拟与两份后续文字哪份更接近。缺失和平局按半分，单列无向量次数。整对交换得分高不保证两个人都能被区分。去掉重复后续时，整对剔除，不重新配人。重复指去调查模板以及空白、大小写和字符宽度规范化后整条相同。
