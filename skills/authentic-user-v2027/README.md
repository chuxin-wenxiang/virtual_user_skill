# 全真用户 v2027 研究预览

`2027.0.0-alpha.29` 适合从个人历史记录提炼候选解释、核对原话、设计真人访谈追问。尚未证明能替代本人访谈或稳定预测下一次推荐类别。

**[alpha.29 保留个人条件](references/detail-alpha29.md)**　解释里的时间、对象、例外和取舍方向要能逐句对回原话。只剩通用理由时，改为核实问题。新增[态度转变三组核查](references/detail-alpha29.md#如何分开核对事件和表态)和[专项结果](https://github.com/chuxin-wenxiang/virtual_user_skill/blob/v2027.0.0-alpha.29/research/v2027/results-hotel.md)。43 个国内酒店窗口均缺可验证的完整时间链。合成题可以检验流程，真人效果仍待验证。

**[alpha.28 调查后的独立记录](references/independent-alpha28.md)**　把实际动作、本人说话的时间和这条记录当时是否可见分开核实。真实租车档案先核对文字来源。个人访谈保留两期条件，同题复问另查是否沿用了引文里的相同细节。见[核对表样例](examples/independent-demo.md)和[24 人来源复核](https://github.com/chuxin-wenxiang/virtual_user_skill/blob/v2027.0.0-alpha.28/research/v2027/results-memory.md#来源复核与三轮稳定性)。alpha.28 只做离线验证。

**[alpha.27 追问示例](references/memory-alpha25.md#如何核实处理进度和本人取舍)**　遇到“退款到账了，我没改主意”，先询问哪笔款项、进展到哪一步，再核对原先考虑是否仍适用。转述和假设先核实来源。旧快照可验证并推进到新目录。此次只做离线验证。

**alpha.26 访谈边界**　没有可用记录时只说明未知。只有评分或标签时只列历史事实。有少量原话可概括过去并核对有依据的条件反应。仅在资料达到 `individual_memory` 且证据足够时，才可提出偏好假设或按题估计下次同业评价。下方试验测的是 alpha.25 短题。

**[alpha.25 动态个人记忆](references/memory-alpha25.md)**　[合成演示](examples/memory-demo.md)把新旧条件按原话和时间放在一起。早先说过的要求会保留，处理进度、评分变化和本人改口分别核对。普通访谈自动从当次摘录重建，长期跟踪可在本机另存多轮快照。

**[alpha.25 新 24 人专项](https://github.com/chuxin-wenxiang/virtual_user_skill/blob/428086762bafd597c79a55a2f55abfff7e0bc8de/research/v2027/results-memory.md)**　解释中保留本人近期特有字词的次数从 20/72 增至 31/72，较早特有字词从 31/72 降至 28/72。新版在审核后提示哪些分句只引了近期原话，便于核实过去的条件今天是否仍适用。类别题三组命中 58、62、65 次，均低于沿用最近档的 69 次。唯一一位后续变档者未被识别。短题试验不代表完整访谈效果，独立语义评审待收。

**[alpha.24 怎样判断新增经历带来了什么](references/update-alpha24.md)**　[历史核对](examples/update-demo.md)按时间列出同业调查与原话。[两份访谈对照](examples/updated-interviews-demo.md)区分一直可见的依据和后来才出现的依据。先问清谁在什么条件下做选择，再讨论判断是否要更新。

**alpha.24 的 24 人[时间对照结果](https://github.com/chuxin-wenxiang/virtual_user_skill/blob/v2027.0.0-alpha.24/research/v2027/results-time-update.md)**　新增同期原话后，类别估计多命中 6 次，全部来自少弃答。完整材料命中 58/72，最近调查为 63/72，众数为 66/72。后续变档的 3 人全部弃答。原因题 216 次格式合规，独立语义复核待完成。试验使用简短分题协议。

**[alpha.23 怎样核对个人差异与态度变化](references/contrast-alpha23.md)**　推断旁可直接回看审核用过的原话。[态度题](examples/attitude-demo.md)区分最近评分、同时点反馈和严格更晚的表述。引用次数或范围有疑问时，逐句提示研究员核对。

[上批 24 人三组对照](https://github.com/chuxin-wenxiang/virtual_user_skill/blob/208c677ee5ad81e080dca4c57dcab2afae1a2823/research/v2027/results-20261224.md)已完成 432 次作答。类别题加入原话命中 60/72，只提供标签、评分和时间为 59/72，沿用最近类别为 66/72。两位后续变档者都被漏判。原因题 149/216 次方向字段不合规，尚缺独立人工评分。试验使用随 alpha.21 冻结的短题，不能据此评价 alpha.23 完整访谈。

**[alpha.22 的个人依据与评分变化](references/personal-alpha22.md)**。从旧试验逐条复核 193 条判断，机器保留的 177 条中有 67 条仅获部分支持。用实际引用离线回放，字段检查可标出其中 55 条。宿主另核对说话人、范围和反应方向。该轮为开发 AI 复核，独立双人人评尚未完成。

**先看一份[合成访谈](examples/interview-demo.md)**。用户谈到退改条件和付款总价，材料能支持两个关注点，但不足以判定谁排第一。脚本按引用提取历史原话，报告清楚区分当时说过的内容、AI 这次的推断、未知和建议追问。

| 研究问题 | 本次证据 | 目前能用到哪里 |
|---|---|---|
| 个人原话能否帮助区分同业反馈 | 219 对历史样本，标签 61.0%，标签加原话 75.8% | 体现文字差异，文风和模板也会贡献分数 |
| 模拟的解释是否更贴近这个人 | 历史双臂中可比较 39 人，解释相对排名仅差 +0.71 个百分点，区间跨零 | 仍需验证模型有没有保留关键差异 |
| 能否准确预测下一次评分分段 | 本地统计对照 737 人，加入原话和轨迹命中 666 人，历史众数 670 人 | 预测只按需展示，保留未知和独立基线 |
| 能否区分本人和同行者并随记录更新 | 4 个新虚构案例，16 个受控问题在来源复核后都通过 | 这是合成工程检查，真实样本效果待验证 |

**[此前 8 人试验](references/pilot-20261216.md)** 已按冻结的 alpha.16 完成 64 次生成和 16 批机器审核。下次评价题里，模型 16 次都选择沿用最近评分。原始选择和历史对照均命中 12 次，审核后交付 13 个类别、命中 10 次。两位后来改变评价的用户，四次都未命中。独立人工评分尚未完成。

**[alpha.20 处理方式](references/evidence-first-alpha20.md)** 先看证据，再与历史对照比较。只有标签、评分或历史陈述支持的关注点转为核实线索。冲突预测被隔离，审核绑定每个候选。新规则已做离线回放，未在另一批用户上检验。另见[历史研究及局限](references/results-alpha16.md)、[操作与验证](references/validation-alpha16.md)和[前一批试验](references/pilot-20261031-decision.md)。

**[alpha.21 投诉赔付核对](references/complaint-alpha21.md)** 将实际收款与投诉、退款、承诺分开。只有经逐句复核并能回到同一句自述的金额才展示。比如[合成访谈](examples/complaint-demo.md)只显示获赔的 30 元，原字段中另一笔 580 元房费留在本地供核查。严格条件会把部分真实表述留待人工复核。

## 使用前

需要 Python 3.10+。常规访谈无第三方 Python 依赖，无需另购 API Key，模型生成和复核均消耗所选宿主用量。软件不附真实用户数据。使用前应确认数据授权和宿主处理范围。

## 安装

从 [GitHub 预发布](https://github.com/chuxin-wenxiang/virtual_user_skill/releases/tag/v2027.0.0-alpha.29) 下载独立 ZIP 和同名 `.sha256` 文件。下列命令适用于 macOS。目录名保持 `authentic-user-v2027`，可与旧版 `authentic-user` 并存。

```bash
shasum -a 256 -c authentic-user-v2027-2027.0.0-alpha.29.zip.sha256 &&
  mkdir -p "$HOME/.codex/skills" &&
  test ! -e "$HOME/.codex/skills/authentic-user-v2027" &&
  unzip -n authentic-user-v2027-2027.0.0-alpha.29.zip -d "$HOME/.codex/skills"
```

首次安装前确认目标目录不存在，避免把旧文件混入新版本。安装后在新会话明确调用 `$authentic-user-v2027`。其他宿主使用其对应 Skill 安装位置；脚本本身也能直接运行，不依赖 Codex 专用库。

## 一条命令查看合成演示

在本目录执行以下命令。演示使用随包的合成档案和手写回答、复核记录，联网请求为零。演示会从头重建并核对报告，输出目录须为新目录。

```bash
python3 scripts/interview.py demo --dir outputs/first-demo
cat outputs/first-demo/interview.md
```

想看同一个人在新信息出现后怎样改变判断，可打开[酒店案例的两个分支](examples/change-demo.md)。下面的命令会用保存的合成回答和复核结果重建 16 份访谈，不读取真实档案，也不消耗模型额度。

```bash
python3 scripts/replay_updates.py --dir outputs/changes
cat outputs/changes/change-demo.md
```

## 末次调查后发生了什么

用[合成资料](examples/independent-demo.json)试跑。先查事件，再核对本人来信和评价的实际时刻。只有个人表态或只有办理进度时，各自保留证据范围。外部补充材料由研究员在本地核实，后来的消息不会自动进入模型输入。

```bash
python3 scripts/independent_history.py demo --dir outputs/independent-demo
cat outputs/independent-demo/timeline.md
```

## 看同一个人前后提过什么

下列演示从两次可见记录开始，加入第三次记录，在新目录核验旧记录并列出变化。脚本不发起模型请求。真实跟踪见[记忆指南](references/memory-alpha25.md)。

```bash
python3 scripts/memory_history.py demo --dir outputs/memory-demo
cat outputs/memory-demo/updated/memory.md
```

## 只查历史评分的变化

[合成时间线](examples/timeline-demo.md)有三次同业调查，分数从 6 到 8 再到 9。三条反馈附分不重复计入。两条原话早于最后一次调查，另一条与调查同时。查历史不需要模型。替换资料和窗口见[操作步骤](references/personal-alpha22.md)。

```bash
python3 scripts/attitude_timeline.py demo --dir outputs/timeline-demo
cat outputs/timeline-demo/timeline.md
```

## 同一道题问两次，依据有没有变

在[合成对照稿](examples/repeat-demo.md)中，第一轮在意退改条件能否提前看清，第二轮在意能否改日期。两次共用一段原话，也有各自的取材差异。查看[如何对照已有访谈](references/repeat-alpha19.md)。两次相似不能证明模拟正确，缺失或递补须分开看。演示只需本地文件。

```bash
python3 scripts/interview_repeat.py demo --dir outputs/repeat-demo
cat outputs/repeat-demo/comparison/comparison.md
```

## 核对一句话到底用了哪些来源

新报告将日期、原话和评分标在各自支持的分句旁。问个人选择时，先请本人自由回忆，再看访谈员提示里的原话编号。下面的[租车例子](references/citations-alpha18.md)显示怎样保留一条记录的日期，同时避免拿日期支撑未来选择。

```bash
python3 scripts/replay_updates.py --current-report --dir outputs/citation-demo
cat outputs/citation-demo/A012/interview.md
```

新 8 人保留的 177 条判断里，46 条的不同分句用到了不同字段。新报告保留这些区别。阅读 `interview.md`，本地回查用 `review-audit.json` 的 `reviewed_sources`。底层 `answer.final.json` 保留原组件的完整选择，可能含审核未采用的候选字段。

## 先查历史里出现过几次

例如「这个人最常勾选什么标签，原话里几次提到退改？」在[合成档案](examples/frequency-demo.md)的 3 个调查时点，3 种不同标签各出现一次。另有 3 个有效反馈时点，其中 2 个提到“退改”。两项都可以在本地算清，无需生成回答。频次不能直接说明下次选择。

```bash
python3 scripts/frequency.py demo --dir outputs/frequency-demo
cat outputs/frequency-demo/frequency.md
```

按[指定范围统计和回查来源](references/frequency-alpha17.md)可核对每一项。旧 56 人的本地复核中，只取访谈摘录会漏掉 6 人的部分调查时点，1 人出现最多的标签集合会变化。这是对当前检索设置的事后检查。

## 实际访谈

在安装后的宿主新会话中可直接说「使用 $authentic-user-v2027，根据授权档案里指定用户在 2026 年 1 月 1 日以前的酒店记录，模拟下次预订最在意的条件，给出证据和建议追问。」换成实际的授权用户 ID 和适用行业。详情见 [SKILL.md](SKILL.md)。

脚本模式下，下面每一步都在同一私有目录进行。选择 `experience` 问一般经历，`complaint` 核对投诉获赔及实际金额，`priority` 问具体关注点。只有明确要求预测下一次同业评价时才选 `attitude`。使用与本次访谈匹配的新目录。

```bash
D="$(mktemp -d)/interview"
python3 scripts/interview.py start --dir "$D" --profiles-dir examples/profiles --buyer-id demo-rich --question '酒店退改和价格透明，你更在意什么？' --industry domestic_hotel --cutoff 2026-01-01 --scope priority
```

1. 宿主读取 `prompt.txt`，依 `answer.template.json` 保存原始 `answer.json`。执行 `python3 scripts/interview.py review --dir "$D"`，检查 `precheck.json`。不要覆盖原回答。
2. 宿主只按 `review-prompt.txt` 审核实际引用的完整来源。带 `personal_check_for` 的任务还需对每个条目提交[个人依据核对](references/personal-alpha22.md)。带 `detail_check_for` 时还要按项填写[原话和解释的对应片段](references/detail-alpha29.md#如何核对个人解释)。将结果保存为 `review.json`。执行 `python3 scripts/interview.py finish --dir "$D"`。
3. 执行 `python3 scripts/interview.py verify --dir "$D"`。阅读 `interview.md`。若状态为 `pending`，脚本退出 2，报告只呈现可保留部分。其他错误时停止并检查材料。
4. 通过只表明本机重算一致。支持不足、错误撤回和人工分歧仍需核查。分享时另行脱敏，避免传输完整证据包。低层旧入口及 v5 契约见[协议说明](references/decision-20261031.md)。

## 接入自己的本地档案

```text
my-profiles/
  archives_v2027/USER_ID.json
  archives_extended/USER_ID.json
```

通过参数 `--profiles-dir /absolute/path/my-profiles`，或环境变量指定目录：

```bash
export AUTHENTIC_USER_PROFILES_DIR='/absolute/path/my-profiles'
python3 scripts/authentic_user.py doctor
python3 scripts/authentic_user.py prepare --buyer-id USER_ID --question '你最在意哪些体验？' --output /tmp/user-memory.json
```

没有参数或环境变量时，默认检查本机 `~/.agents/v2027_profiles`。指定自己的真实 ID，不要使用示例 ID 代替本人。历史回测必须加 `--cutoff`；日期是排他边界，默认时区为上海时间。档案字段、行业代码和限制见 [数据契约](references/data-contract.md)。

## 准备小样本验证

```bash
python3 scripts/validation_prep.py scan --profiles-dir /absolute/path/my-profiles
python3 scripts/validation_prep.py build --profiles-dir /absolute/path/my-profiles --input-dir /private/tmp/pilot-inputs --judge-dir /private/tmp/pilot-judge --comparison memory_vs_computed_baselines --response-protocol decision-bound-v5 --include-zero --max-records 24
```

以上命令准备M记忆臂：默认四组各2人、四题、每题重复2次，8人32份提示词、64次生成和最多16批审核；Q2最近NPS及固定类别基线本地计算。新用户验证还须显式排除所有旧人、启用fresh_holdout并事前固定抽样规则，不能把默认分组材料称为独立新样本。本轮 4+4 抽样、版本冻结与来源盲评见[本版验证指南](references/validation-alpha16.md)。

原标签—记忆双臂继续保留兼容入口，使用显式旧协议；不能将新M臂伪称标签对照或修改旧运行分母。准备不调用模型，实际取数/输入可用不代表模型效果已验证。输入与隐藏材料相互分离并保留在本地。

## 早期协议的冻结、导入与盲评

新 v5 试验请用[当前冻结流程](references/validation-alpha16.md)。本节保留通用导入步骤，不能将含有脚本对照的本地底稿直接交给生成模型。

本地工作流工具，先核验完整输入，再生成待填写配置：

```bash
python3 scripts/validation_workflow.py audit --input-dir /private/tmp/pilot-inputs
python3 scripts/validation_workflow.py templates --input-dir /private/tmp/pilot-inputs --output-dir /private/tmp/pilot-setup
```

按实际情况填写固定模型版本、共同参数和可见证据审阅记录，再用 `freeze` 建立运行记录。外部模型实际生成后，通过 `ingest` 导入与运行、提示词、模型配置绑定的回答；全部导入后，`blind` 生成条件标签遮蔽的评审包，`summarize` 对已评分结果按用户做配对汇总。完整命令和回答信封格式见 [验证流程](references/validation.md)。

这些命令不调用模型，也不提供自动语义评分；配置模板未完成时不能冻结。导入的服务响应元数据由外部适配器提供，工具未独立核验服务端执行。合成配置仅用于测试，不能标为真实服务结果。

另可运行 `python3 scripts/validation_prep.py audit-selection` 比较选样口径敏感性；它不改变当前正式筛选规则，也不能替代缺失的历史筛选实现。

## 费用与可选套餐试验

Skill本身不收费。默认由当前宿主模型生成及审核：套餐宿主消耗其套餐，按量API宿主依其自身计费。本版没有必须另购API的步骤，也不能承诺所有安装环境都只扣套餐。下面的外部批试是可选入口，来源复核会增加模型用量；额度不够就停，不能自动转付费。

## 批试入口

使用现有 ChatGPT 套餐执行冻结网格的授权、探针、配置及停止规则见[套餐适配器说明](references/chatgpt-plan.md)。仅在明确资料外发授权后执行；不使用按量 API 付费回退。核心 CLI 保持零依赖，OAuth 校验使用可选 `PyJWT[crypto]`。原始证据、响应和凭证均不公开。

## 引用可靠性与事实/推断边界

本版借鉴2026方法中的证据分层、候选机制/竞争解释和用户配对统计，但不复制内部服务或私有口径。原话仍是历史自述，来源字段忠实提取不证明真实行为；候选机制不是诊断，推断即使格式正确仍需语义复核。没有机制时可明确未知。旧自由文本及v2/v3/v4回答兼容读取，新宿主任务使用decision-bound-v5，按各组件的实际来源分别审核；旧冻结运行不改协议。

## 检查

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_release.py
```

`check_release.py` 检查发布文件是否符合白名单、是否混入私有数据/密钥形态、版本一致性和 Markdown 本地链接；它不能代替人工审查原话或授权。仓库只包含公开代码和标为 `synthetic` 的示例，不含原始 CSV、真实档案、内部交接和服务凭证。

## 发布状态

本版新增能力、已跑检查和待验证项见 [发布说明](RELEASE_NOTES.md)。回答中的第一人称始终代表 AI 模拟，不能冒充用户本人。附证据不自动意味着判断正确，关键结论还需语义复核。
