# 全真用户 v2027 研究工具

**[同一个人、三种历史材料的对照工具](evidence_trial.md)** 可在本地分别准备标签、再加评分和时间、再加反馈原话三种输入。先封存回答，分开评审依据与后续主题。[24 人实跑结果](results-20261224.md)已有 432 份回执。只加时间和评分命中 59/72，再加原话命中 60/72，沿用最近类别命中 66/72。两名变档者均未被识别。解释题有 149/216 次方向栏不合规，主要人工比较待评。工具独立于 [Skill 安装包](../../skills/authentic-user-v2027/README.md)，不会请求模型。

[新增诊断](diagnostics.md)把评分升降、错报与漏报分开，并区分整对匹配胜出和两人各自都更接近本人。旧 737 人与 219 对的本地再分析分别报告，不能并入新三组研究。

旧样本中，15 位此前看不出跨档却从推荐降档的用户里，13 位没有同业反馈文字。旧配对中也存在两个人的历史都指向同一段后续反馈的现象。可用[复算示例](diagnostics.md#本地复算)检查分数相同而后续分档不同、同组常见说法的影响及重复回答稳定选错的情况。

## 模拟理由能区分两位相似用户吗

在行业和后续 NPS 类别相同的两个人之间，模拟给出的具体理由，能否让评审认出哪段后续反馈与它更吻合？

以下说明适用于旧试验的区分度分析。**只在生成和来源核查结束后运行此项分析**，此时才会读取旧试验隐藏的后续原话。评审页、评分、映射文件及输出约束与真实档案相同，不能上传、提交或交给未获准人员。

[已有试验的结果与限制](findings.md)　·　[频次统计](../../skills/authentic-user-v2027/references/frequency-alpha17.md)　·　[来源审核盲评](../../skills/authentic-user-v2027/references/validation-alpha16.md)

## 先试合成案例

在仓库根目录用 Python 3.10+。页面包含 2 位虚构用户的 8 个演示位置。它们只演示操作，不代表正式评审的工作量或回答质量。

```bash
cd research/v2027
umask 077
D="$(mktemp -d)"
python3 blind_choice.py export --synthetic --deck "$D/demo"
python3 blind_choice.py verify --synthetic --deck "$D/demo"
ls "$D/demo/reviewer"
python3 -m unittest discover -v
```

在本地浏览器打开 `reviewer/review-01.html`。右上角标明合成演示。选择更符合模拟理由的一边，或选择两边都符合、两边都不符合、信息不足。必须写一句简短依据。可下载草稿，再用同一份页面恢复。不要在评语中照录原话、身份或其他私有信息。每份完成后导出一次完整评分。浏览器下载目录也须符合资料权限要求。

## 复核已经完成的真实试验

仅用确有权限、已完成且已核对原始回执的本地批次。每个 `--cohort` 指向一项含 `run`、`judge`、`incoming`、`attempts`、`provider-events`、`receipt-index` 和 `execution-audit.json` 的旧试验根目录。可重复传入。对照需为同一模型别名、同一问题的个人记忆与同期重建标签，且每人每组各两次。单记忆组没有可比较的标签结果，工具会拒绝。两组的行业、问题文字、截止前记录及标签计数须对应。历史批次使用当时的严格导入状态，不能用新校验器重新改判。

下例假定 `A`、`B` 已指向两个合规的旧试验目录，`D` 指向与原始试验分开的私有目录。代码在当前仓库执行，资料和输出留在仓库外。

```bash
set -- --cohort "$A" --cohort "$B" --deck "$D/choice"
python3 blind_choice.py export "$@"
python3 blind_choice.py verify "$@"
```

- 协调人保留 `private-key.json`。仅让获准评审在本地看分给他的 `reviewer/review-*.html`。可按份分工，每份内同一对用户最多出现一次。各份大小、每组题数在各份间的差、每份以及每组中甲乙正确侧的题数差都控制在 1 以内。
- 第一轮和第二轮使用同一个任务包，分配给互不重叠的人员。尽量避免同一人反复看到相同的两位用户。页面隐藏分组、分数、身份字段、旧审核和答案键，但表述可能暴露条件，反馈也可能含个人线索。操作前确认数据权限。评审应先独立完成，再讨论分歧。
- 把每轮的完整评分文件单独放在一个新的私有目录，例如 `$D/team1` 和 `$D/team2`。目录里不要混入草稿。每份题只能提交一套评分，缺失、重复、跨包、无评语和不合规选项都将被拒绝。

```bash
python3 blind_choice.py seal "$@" --scores "$D/team1" --output "$D/first.json"
python3 blind_choice.py seal "$@" --scores "$D/team2" --output "$D/second.json"
python3 blind_choice.py compare "$@" --sealed "$D/first.json" --second "$D/second.json" --output "$D/agreement.json"
python3 blind_choice.py report "$@" --sealed "$D/first.json" --output "$D/first-report.json"
python3 blind_choice.py report "$@" --sealed "$D/second.json" --output "$D/second-report.json"
```

`compare` 提供五类选择的交叉表、一致比例、Cohen κ 和分歧编号。只有一个选项且期望一致率为 1 时，κ 设为 `null`。文件校验只能查本地对应关系，评审身份和独立性仍需组织者核实。评分一致也可能都判断错。原始条件和严格交付条件分别汇总，不允许把弃答、空理由和未按格式交付的项目悄悄去掉。

## 评分口径

1. 按后续记录所属行业和实际 NPS 档位分块，只在评价阶段读取。去掉表单标题后仍有有效文字才纳入。散列排序后相邻配对，尾项落单另计。每人只入一对，重复生成不增加人数。
2. 读取当时第一条推断或关注点假设，保留原措辞。不给评审看历史资料、完整回答和其他候选理由。比较两段后续反馈中的具体对象、环节和满意方向，只选更有依据的一边。两边都能解释但无明显差异时选“两边都符合”。都有可用内容却都不支持时选“两边都不符合”。有一边或判断本身难以理解时选“信息不足”。
3. 选本人反馈计 1，选另一人计 0。其余三类分别保留计数，在主分中都计 0.5。空候选或两个目标去掉空白后完全相同不发给评审，保留在分母并按平局计。严格条件下未通过原始格式校验也按缺失处理。另报缺失为 0 的敏感性分数和只计明确选中本人的全分母比例。每次先在两次重复内平均，再在每对两人间平均，最后各对等权。
4. 引用能否支撑判断交给[来源盲评](../../skills/authentic-user-v2027/scripts/source_blind.py)单独检查。这里选择正确既不能证明原推断有据，也不能证明这就是本人真实动机。

## 同一人重复两次

`report` 在 `raw` 和 `strict` 下增加 `repeated_choices`。脚本先将随机展示的甲乙选项还原为本人或对方，再按同一个人两次的组合计数。两次都选本人为 `both_own`，两次都选对方为 `both_other`，两次分属不同人为 `changed`。任何一次属于非定向选择、平局、空回答或严格条件下的无效回答，均记为 `unresolved`。四类人数之和等于配对人数。

`both_own_fraction` 在全部配对用户中计两次均选本人者。`same_explicit_choice_fraction` 还包括两次均选对方的人。前后选择相同不能说明解释与本人一致。`pairs_all_four_own` 要求一对中的两位用户各自两次都与本人对应。`pairs_all_four_same_target` 则表示这对人的四个选择全部落在同一段反馈上。每位评审只看分配给自己的题包，汇总后再看这些指标。

## 可选的离线相似度对照

另需本地已有的 NumPy、PyTorch、Transformers 和相同的中文编码器快照。`MODEL` 指向合规本地权重，`SEAL` 为前期 [pair_backtest.py](../../skills/authentic-user-v2027/scripts/pair_backtest.py) 生成、包含同一模型摘要的 `seal.json`。脚本不下载模型。文本匹配分不能代替人工选择。

```bash
python3 distinctness.py --cohort "$A" --cohort "$B" \
  --model-dir "$MODEL" --model-seal "$SEAL" --output "$D/similarity.json"
```

用本地模型分别编码生成理由和两段反馈，计算余弦相似度的相对大小。分差不超过 0.000001 计半分。对数不超过 18 时穷举成对符号翻转，更多时模拟 5,000 次。这个检验需要可交换性假设，仅供描述。分组内更换搭档用固定种子 20261215 重新配对 1,000 次。所有这些结果均不构成独立评审。

离线报告还会给出以下两项诊断。相似度的结果与人工评分分开存放，不能代填人工选择。

- `repeated_choices` 以相似度较高的一侧作为本次倾向，平局或缺失视为未定。保留两次都偏本人的全分母比例、组间差、去重与换搭档结果。按整对抽样 5,000 次，固定种子 20261215。
- `swap_comparison` 将两人的理由与各自反馈的相似度相加，再和交换两段反馈后的和比较。任一人本次缺失、两段反馈相同或差值绝对值不超过 0.000001 时不判胜负。平均得分以胜 1、平局或无法判断 0.5、负 0 计算。`both_own` 要求整对原配两次都胜，`reverse_second` 交换第二人的两次生成顺序。`history` 只比较一次原话和标签，排除重复生成的解释。这里判断的是一个配对整体的相对优势。
