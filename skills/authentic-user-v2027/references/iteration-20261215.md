# alpha.15：来源审核判定与合成使用回归

2026-12-15。本次处理审核结果的分类与环境诊断，验证范围是确定性的合成工程回归；另记录修复前的宿主 CLI 合成使用及本版的已见合成复用。完整离线工程检查共 230 项通过。本次没有外部模型请求，没有新增 API 或付费服务费用；宿主生成和来源复核使用当前已有会话。

## 历史断言与未来估计按真实语义审核

`decision-bound-v5` 和 `decision-scope-v1` 的协议名称不变，执行源码与审核指令有修订。既有冻结运行继续使用原源码和原哈希；使用本版执行新批次须重新冻结，不把新审核绑定到旧候选或旧回执。

- 预测的首个脚本分句仍须标为 `role=future_consequence`。有据的有限估计用 `inference=bounded_hypothesis`；明确判为 `overclaim` 且其余审核字段完整时，结果是语义撤回，不再误记为审核待完成。该估计撤为 null，历史基线不会替它补答。
- `historical_claim` 无论位于 summaries、hypotheses、reactions 还是 prediction 的理由中，通过时都须是有来源的 `faithful_summary`。把它标成 `bounded_hypothesis` 是审核角色合约不一致，隔离该组件为 `review_pending`；假设栏目或“可能”用词不能豁免其中的历史断言。明确用 `overclaim` 拒绝历史断言仍是有效的语义拒绝。
- 纯未来条件、可能反应和关注点继续按有界推断审核；把这些内容标成已观测历史不能通过。每个组件只用自己选择的完整字段，错误组件单独撤下，不借其他组件或基线补前提。

这些规则区分“审核已经明确拒绝”与“审核合约尚不完整”，并不证明模型能够正确识别全部角色、越界或因果关系。

## 四种组件结果与统计

普通宿主的 `decision_review.py finalize` 审计以及 v5 批审派生结果新增 `component_decisions` 和 `review_decision_counts`；`plan_review.audit` 汇总后者。每个已进入来源审核的文字组件有一个 `atom_index`、原 `component_path` 和以下一种互斥状态：

| status | 含义 | 交付处理 |
|---|---|---|
| `kept` | 审核合约完整、语义检查通过且未触发边界政策 | 保留原组件 |
| `semantic_withdrawal` | 审核合约完整，语义检查明确未通过 | 撤下该组件 |
| `boundary_policy_withdrawal` | 审核合约完整，含固定边界政策要求撤下的资料缺失句 | 整条撤下，另保留语义结果 |
| `review_pending` | 该组件的角色、覆盖、引用或问题片段等审核合约不完整 | 隔离该组件，等待合格审核，不能当成支持或语义拒绝 |

非待审结果的 `semantic_supported` 为布尔值；待审为 null，并保留错误说明。`boundary_clause_indices` 定位边界句。`components` 等于四种状态计数之和，计数范围不含 facts、unknowns、预检已隔离的非法组件或全局审核拒绝。

`policy_with_semantic_rejection` 是 `boundary_policy_withdrawal` 中同时 `semantic_supported=false` 的交叉计数。它是边界撤回的子集，不应再次加到组件总数，也不能仅看互斥的 `semantic_withdrawal` 数量就称其为所有语义拒绝。合约待审时不推定语义真假。

`all_reviews_valid` 表示局部审核合约完整，不等于全部组件语义通过；在全局合约成立时，局部待审使普通 finalize 的退出码为 2，合法的语义或边界政策撤回可以正常完成。全局哈希或整份审核的组件身份、组件覆盖不符仍停止，不能伪装成四状态中的成功处理；局部分句覆盖错误仍属于对应组件待审。以上都是处理计数，不是来源审核准确率、真人满意度或预测效果。

## Python 环境诊断

文档要求 Python 3.10+。此前 doctor 在 Python 3.9.6 下仅因档案目录存在就返回 `ok=true`；本版新增 `python_supported` 与 `minimum_python="3.10"`，解释器低于要求时 `ok=false` 且退出码为 1。doctor 不联网、不读取档案值；环境检查通过也不证明在线数据、模型服务或语义推断可用。

## 八步宿主 CLI 合成使用

在修复前的 alpha.14 发布包上，使用内置 `demo-rich`、国内酒店行业和排他截止点 `2026-01-01`，完成以下 8 次 CLI：version、doctor、inspect、interview、plan_review precheck、decision_review prompt、decision_review finalize、check-answer。宿主在两处分别填写新回答和来源审核，没有调用外部模型适配器。八步均退出 0；6 条可见记录形成 5 个文字组件、10 个分句，预检及最终绑定检查通过，来源审核没有撤回或待审。

这次运行的解释器为 Python 3.9.6；它揭示了 doctor 的提示缺口，不能用该成功记录证明受支持环境的完整兼容性，更不能把它算成本版修改后的新八步运行。alpha.15 的新增判定路径由合成工程回归检查；工程总数见发布核验记录。

题目是房型页提前展示退改截止时间、逾期费用和完整到手价，询问退改与价格透明的改善优先级及条件反应。回答把退改清晰列为待检验候选重点，价格清晰另列；没有确认两者的个人排序，也没有附送未明确被询问的 NPS 类别估计。AI direction 为 unknown，脚本历史延续基线为推荐，两者分开保留。

测试过程有明确限制：生成前误读了包含截止后隐藏合成夹具的原始 demo 文件，接触到了未来夹具标记和值，随后向主任务披露。后续回答和复核使用截止前证据包，但同一宿主上下文已接触夹具，所以本次不是盲测。没有据隐藏夹具计算准确率，没有读取真实用户档案、真实隐藏答案或旧试验产物。生成与复核均由当前 assistant 完成，记为 `assistant_review`，不是独立人工或独立请求上下文。完整原始回答、复核、命令和 stdout/stderr 保留在本地验证档案。

正文重复展示来源 JSON、优先级未知代码的固定措辞等仍是可读性观察，不把它们包装成已验证的模拟能力改进。合成输入能跑通只说明本次接口和记录可检查，不能证明真人行为、心理机制、PMF、未见用户准确率或业务概率。

### alpha.15 已见合成复用

随后使用当前 alpha.15 代码与 Python 3.12.13，在独立输出目录重新完成同样 8 条本地 CLI，全部退出 0。doctor 返回 `ok=true`、`python_supported=true`、`minimum_python="3.10"`；预检原始严格合约通过，最终绑定检查为 `ok=true`，errors/warnings 均为空，执行期间 scripts 源文件哈希前后一致。

本次复用了上述已见合成 answer 与 review，文字、字段选择和逐句审核项均不变，仅更新 bundle_sha256、wire_sha256 和 evidence_sha256。不是新的模型生成或新语义复核。finalize 的 `review_decision_counts` 为：components=5、kept=5、semantic_withdrawal=0、boundary_policy_withdrawal=0、review_pending=0、policy_with_semantic_rejection=0。原始命令、退出码、doctor 输出、复用来源和组件判定完整保留。

这是已见合成材料上的工程复用，不是新的盲测或真人效果试验；前述未来夹具暴露与同一 assistant 审核的限制继续适用。5 条 kept 只说明输入的审核记录如何被处理，不证明审核语义正确或预测有效。系统 Python 3.9.6 的实际 doctor 核验另已返回退出码 1、ok=false、python_supported=false，与受支持解释器路径分开记录。本版完整测试为 230 项离线工程检查，两个宿主 CLI 演练不计作独立用户样本。

## 旧试验与下一步边界

[alpha.13 冻结的新 8 人试验](pilot-20261031-decision.md)仍是 64 次生成、16 批来源审核；原始严格导入 41/64，64 份派生结果含 5 个局部待审组件，Q2 原始 10/16、审核后 5/16，两个简单基线均 16/16。本次没有重算、改写或补齐这批冻结结果，旧 5 个待审仍是原运行事实；新分类规则不能被用来宣称旧轮全部审核通过。

后续若验证模型是否少漏放、少误撤或预测更准确，仍需事前冻结、未见用户及实际独立评审。新批资料外发范围与费用路径须另行核验；本次没有建立新的 API、登录或付费通道。
