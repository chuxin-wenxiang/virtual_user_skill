# 新经历出现后，怎样核对一个人的态度

**先区分发生的事、谁的要求、评分升降和下一次选择。** 住客原先在意临街房间隔音，后来一条记录提到浴室防滑垫。如果要求来自同行者，不能替住客更改排序。如果住客明确说自己改了主意，保留说话人和具体情境，再问这个取舍今天是否仍成立。见[前后两份模拟访谈](../examples/updated-interviews-demo.md)。

## 只看历史

在 Skill 目录跑[合成演示](../examples/update-demo.md)，不调用模型。结果目录必须是新建的私有目录。

```bash
OUT="$(mktemp -d)"
python3 scripts/experience_update.py demo --dir "$OUT/demo"
cat "$OUT/demo/update.md"
```

真实资料限于已获准的本地档案。先指定 `USER_ID`、行业和两个实际时点。目录解析同[常规访谈](../SKILL.md)。下面给出国内酒店的用法。

```bash
OUT="$(mktemp -d)"
for op in build verify
do
  python3 scripts/experience_update.py "$op" --dir "$OUT/history" \
    --buyer-id "$USER_ID" --industry domestic_hotel \
    --split '2025-09-25 10:00:00' --cutoff 2026-01-01 || break
done
```

两步均成功后阅读 `history/update.md`。报告、校验文件和来源清单都留在本地。重新检查会读取本机档案。改变时点、用户、输入或报告时，请保留原件，另建目录处理。

- 时间以北京时间表示。早期记录严格早于 `--split`，新增时段包含该时点，严格早于 `--cutoff`。仅给日期时按当天零点。按同一行业所有符合档案契约的有效记录计算，不用访谈摘录替代完整时间窗。未标日期的记录不参与。
- 调查只在同一时点计一次，0 分有效。取起点前最近一个调查时点，与新增时段的各次调查相邻比较。0–6 为不推荐，7–8 为观望，9–10 为推荐。两端同档也要报告中间跨档。无可比调查、可见时点含缺分或分数冲突时，暂不作净变化判断。无分且没有标签的空调查在档案清洗时即被排除。
- 原话按时间分段。反馈附分不作为第二张问卷。相同措辞可能重复，字面相同不能证明两次独立经历。`V` 编号仅在该份报告中有效。疑似同伴要求、否定、引述、问题解决、本人作前后比较等文字会触发核实提醒，可能漏报或误报。脚本不会据此断言其立场已变。

## 对照两个时间窗里的模拟判断

对同一人、同一行业、完全相同的访谈问题，先后以两个截止时间分别执行[访谈流程](../SKILL.md)。明确用 `priority` 或 `attitude`，两轮都要独立提供回答和逐句复核。用同一版、同一档案来源和相同的选取参数。第二轮不要输入第一轮的模拟回答或复核意见。各自完成 `verify` 后，令 `A` 和 `B` 指向早、晚两轮目录。

```bash
TARGET="$(mktemp -d)/comparison"
python3 scripts/interview_update.py compare --first "$A" --second "$B" --dir "$TARGET" &&
  python3 scripts/interview_update.py verify --first "$A" --second "$B" --dir "$TARGET" &&
  cat "$TARGET/comparison.md"
```

1. 先查两轮原首条是否保留、被撤或由后面候选递补。比较只含各轮首个可交付位置。若为核实线索或缺少判断，标明不可比。不跨过首个位置去挑选另一条说明变化。
2. 关注点看推断分句，态度只看估计首句。只列这些分句由审核实际使用的原话、调查分数和标签。编号可能重排，跨轮按来源位置、记录内容摘要与字段匹配。第二轮第一次引用旧资料和引用刚增加的资料分开统计。旧字段本轮未再引用，不等于本人不再重视。
3. 核对两轮说的是否为相同对象、环节和限制。若刚处理了退款，仍需问处理过程是否影响下次选择。看到否定、转述或假设时，先核实适用情境。变分或新增原话单独都无法证明改口。两次 AI 模拟的不同也可能来自回答波动。
4. 关注点对照会区分未引用新原话、引用后未发现相同新片段、同一分句保留了新片段等情形。这里只比较本人历史，跳过通用词、本人早期原话和标签已有的三字片段。它与多人的研究指标口径不同。态度对照会列两轮末次调查及中间跨档次数，说明第二轮估计与哪端同档、是否直接引用两端分数。若没有可交付估计，按未知处理。
5. 只接受两轮均已完成、旧记录未更改、证据无截取、存在新增记录的输入。脚本可验证本地文件和两轮可见记录关系，不能验证宿主实际独立、原始记录真实性或语义正确性。两轮都用同一份证据时，改用[同题复问](repeat-alpha19.md)。若资料不全，先回到上面的整窗历史检查。

## 不联网重现两种结果

以下命令重放保存的合成回答和审核。两种情境仅改变新要求的提出者。第二种情境保留住客旧依据，不借用同行者的话。演示用于核对代码，不衡量面对新问题的模型表现。

```bash
OUT="$(mktemp -d)"
python3 scripts/replay_updates.py --current-report --dir "$OUT/replay"
for later in A005 A013
do
  python3 scripts/interview_update.py compare --first "$OUT/replay/A010" \
    --second "$OUT/replay/$later" --dir "$OUT/$later" &&
  python3 scripts/interview_update.py verify --first "$OUT/replay/A010" \
    --second "$OUT/replay/$later" --dir "$OUT/$later" &&
  cat "$OUT/$later/comparison.md"
done
```

## 如何使用核对提示

[访谈示例](../examples/interview-demo.md)按实际复核的分句查找原话。没有匹配到连续三个非通用字母或汉字时，优先核对是否遗漏条件，允许正确改写。引用旧原话时，确认其适用范围。摘录中有更新的原话不代表它支持当前判断。词面提示不会添加证据或自动放行、撤回判断。

本轮新增同期原话后，类别命中从 52/72 增至 58/72，全部增加来自少弃答。对后续变档的 3 人，两组都未给出有效类别。解释题全部 216 次结构合规，有依据的主题分待人工评审。[新 24 人时间对照](https://github.com/chuxin-wenxiang/virtual_user_skill/blob/v2027.0.0-alpha.24/research/v2027/results-time-update.md)检验分题研究条件，完整访谈仍为研究预览。
