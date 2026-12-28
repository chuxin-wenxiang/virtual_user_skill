# virtual_user_skill

## v2027 预览版

[下载 alpha.29](https://github.com/chuxin-wenxiang/virtual_user_skill/releases/tag/v2027.0.0-alpha.29) · [安装和使用](skills/authentic-user-v2027/README.md) · [合成访谈](skills/authentic-user-v2027/examples/interview-demo.md) · [评分时间线](skills/authentic-user-v2027/examples/timeline-demo.md)

[alpha.29 个人解释与态度转变](skills/authentic-user-v2027/references/detail-alpha29.md)逐句核对本人条件、例外和选择方向，分三步判断经历之后有没有明确改口。[国内酒店专项](research/v2027/results-hotel.md)中，两版均通过 11/12 道严格合成对照题。43 个真实窗口里尚无完整且可验证的时间链，真人变化识别率仍未知。

[alpha.28 独立时间核对](skills/authentic-user-v2027/references/independent-alpha28.md)分开核实实际动作、本人原话和当时可见时间。见[合成核对表](skills/authentic-user-v2027/examples/independent-demo.md)。[24 人来源复核](research/v2027/results-memory.md#来源复核与三轮稳定性)发现 8 条评分理由有引用缺口。194 次有效类别回答都沿用最近档，仍不能据此预测谁会改变态度。新版只做离线验证。

[alpha.27 追问示例](skills/authentic-user-v2027/references/memory-alpha25.md#如何核实处理进度和本人取舍)将办理进度、本人取舍和他人意见分开核实。遇到“我没改主意”，先确认原来的考虑今天是否仍适用。旧记忆可核验并更新到新目录。此修订仅做离线验证。

alpha.26 修正了访谈提示与报告。资料有限时，过去的评价只能作为历史参照。有原话支持时可核对条件反应，下次评分仍记为未知。本次修订仅做了离线验证。

**现阶段适合查证据、准备真人访谈和设计追问。** [alpha.25 动态个人记忆](skills/authentic-user-v2027/references/memory-alpha25.md)将早期要求和新增经历放在一起核实。[合成示例](skills/authentic-user-v2027/examples/memory-demo.md)展示怎样保留费用方面的旧条件，并核对最新的退改要求。历史评分变化、问题处理与本人改口分别呈现。

[alpha.25 的新 24 人专项](research/v2027/results-memory.md)固定三组历史。类别题从旧版的 58/72 到动态记忆的 62/72，再到加行为核查的 65/72。沿用最近档命中 69/72。三组共 194 次有效判断都与最近档相同，均漏掉唯一的后续变档者。解释更常保留近期细节，也出现了旧条件被替换的情况。短题结果仍待独立语义复核。

[alpha.24](skills/authentic-user-v2027/references/update-alpha24.md) 将[新增经历和较早记录](skills/authentic-user-v2027/examples/update-demo.md)分开呈现。[两轮模拟访谈示例](skills/authentic-user-v2027/examples/updated-interviews-demo.md)显示哪些旧证据仍被采用、哪些依据刚刚出现、哪些判断还需要本人确认。

[alpha.24 的 24 人时间对照](research/v2027/results-time-update.md)已完成 432 次请求。类别题看到较早历史时命中 55/72，加最新调查为 52/72，再加同期原话为 58/72。新增 6 次命中均来自少弃答。最近调查和历史众数分别命中 63 和 66 次。后续变档的 3 人在后两组全部弃答。216 次解释题结构合规，独立人工评分待收。

[alpha.23](skills/authentic-user-v2027/references/contrast-alpha23.md) 将判断与审核采用的原话并列。[态度题示例](skills/authentic-user-v2027/examples/attitude-demo.md)区分更早、同时和严格更晚的反馈。超出引用范围的说法会提示核查。当时仅做了离线回放。后续时间对照见上文。

[alpha.22](skills/authentic-user-v2027/references/personal-alpha22.md) 对个人判断逐项核对说话人、范围与反应方向。已有 193 条判断经开发 AI 复核，旧流程保留的 177 条中有 67 条部分支持，新字段检查在旧材料中标出其中 55 条。独立人工评分待收。

[上一批 24 人三组对照](research/v2027/results-20261224.md)完成 432 次独立请求。评分题加原话命中 60/72，只加评分和时间命中 59/72，沿用最近类别命中 66/72。两位变档者均漏判。原因题有 149/216 次方向字段不合规。试验使用冻结于 alpha.21 的短研究题，未验证完整访谈。

[上一批 8 人试验](skills/authentic-user-v2027/references/pilot-20261216.md)使用原先冻结的 alpha.16，16 个态度题位置在审核后命中 10 个，沿用最近调查为 12 个。未证明有个人预测优势。[三组研究工具与历史诊断](research/v2027/diagnostics.md)和安装包分开。常规访谈使用宿主模型，历史时间线与频次统计可仅在本机运行。真实档案与凭证不随包分发。

## 原版说明

> **基于 54,000+ 真实用研场景的 AI 虚拟用户系统**
> 不是让 GPT 扮演用户，而是从真实数据中"重建"用户。

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://python.org)
[![Scenarios](https://img.shields.io/badge/scenarios-54%2C631-orange.svg)](#数据)
[![GitHub stars](https://img.shields.io/github/stars/chuxin-wenxiang/virtual_user_skill?style=social)](https://github.com/chuxin-wenxiang/virtual_user_skill/stargazers)

---

## 为什么做这个

市面上的"AI用研工具"本质上是 GPT 假装5个不同的人，角色之间说话方式趋同、太容易附和、永远不会提出你没想到的问题。

这个项目走了一条不同的路：**在 54,631 条真实、脱敏的用研场景上做向量检索**（来自数年旅行 App 用户研究的积累），然后让 LLM 基于检索到的数据生成有据可依的虚拟用户。效果更接近真实访谈——他们会自相矛盾、会提出意料之外的痛点、会在你的方案有问题时直接反对你。

---

## 演示

> 用自然语言提出产品问题 → 检索匹配的真实场景 → 基于真实数据生成 AI 虚拟用户

### 完整演示 (5分钟)

[![完整演示](assets/demo/virtual_user_skill_demo_full.gif)](assets/demo/virtual_user_skill_demo_full.mp4)

### 5 种工作模式

**01 · 探索模式 — 1v1 深度访谈 + 辩论赛**

生成 8-10 个差异化的用户画像，进行多轮深度访谈或多人辩论。

![探索模式](assets/demo/mode_1_exploration.gif)

**02 · PMF 验证 — Sean Ellis 量表，≥40% 即通过**

用真实用户数据对你的产品假设进行压力测试，量化 PMF 评分。

![PMF验证](assets/demo/mode_3_pmf_validation.gif)

**03 · PRD 校准 — 4维评分 + 数据验证方案**

多用户视角对需求文档进行对抗性评审，给出数据支撑的改进路径。

![PRD校准](assets/demo/mode_4_prd_calibration.gif)

**04 · 指标投票 — 上线前指标预估**

虚拟用户面板预估点击率、留存率、转化率等业务指标。

![指标投票](assets/demo/mode_5_metrics_voting.gif)

**05 · 辩论赛 — 多视角对抗**

两组用户对你的功能方案展开正反辩论，产出综合报告。

![辩论模式](assets/demo/mode_2_debate.gif)

---

## 快速开始（3步）

```bash
# 1. 克隆并安装
git clone https://github.com/chuxin-wenxiang/virtual_user_skill.git
cd virtual_user_skill
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 2. 初始化加密密钥
python src/encrypt.py

# 3. 提出你的第一个问题
python src/main.py "用户预订机票时最关心什么？"
```

系统会返回 8-10 个用户类型，你可以选择其中任意几个进行多轮对话。

---

## 使用场景

| 模式 | 适用场景 | 产出 |
|---|---|---|
| **探索** | "X 的用户全景是什么样的？" | 8-10 个差异化用户画像 + 痛点、情感标签 |
| **PMF 验证** | "这个需求真的存在吗？" | Sean Ellis 量表评分 + 置信度分级 + 风险评估 |
| **PRD 校准** | "用户真的会用这个功能吗？" | 4维度评分 + 数据验证方案 |
| **指标投票** | "点击率/留存率会是多少？" | 上线前业务指标预估 |
| **辩论赛** | "这个功能正反方观点是什么？" | 多视角对抗 + 综合报告 |

---

## 工作原理

```
你的问题
    ↓
[1] 在 54,631 条脱敏场景上做向量检索
    ↓
[2] Top-k 检索结果 → 聚类为差异化用户画像
    ↓
[3] LLM 生成完整虚拟用户（姓名、背景、痛点、情感）
    ↓
[4] 你选择一个或多个 → 多轮对话
    ↓
[5] 自动生成洞察报告（Markdown / HTML）
```

- **检索**: 768维 `text2vec-base-chinese` embedding，预计算
- **存储**: Fernet 加密场景库（隐私优先）
- **生成**: 可插拔 LLM（默认 GPT-4 级别，OpenAI 兼容 API）

---

## 数据

内置 `scenario_library.json.enc` 包含 54,631 条脱敏用研场景，覆盖 13 个字段：

`user_name | user_background | content_scope | is_outbound_travel | scenario | task | expected_outcome | current_solution | delight_points | pain_points | improvement_directions | underlying_needs | emotion_tags`

所有可识别个人信息已脱除。数据在磁盘上加密存储，密钥在首次运行时本地生成（`~/.virtual_user/.key`），不会上传或分享。

`data/sample_scenarios.json` 中有 50 条未加密样例，方便你在运行前查看数据结构。

---

## 对比

| 方法 | 真实感 | 多样性 | 偏差风险 | 成本 |
|---|---|---|---|---|
| Prompt 工程角色扮演 | 低 | 低（LLM 趋同） | 高 | 免费，快 |
| 真实访谈 | 高 | 中 | 低 | 慢，贵 |
| **virtual_user_skill** | 中高 | **高（数据驱动）** | **低（真实声音）** | 一次性配置 |

---

## FAQ

**这能替代真实用户访谈吗？**
不能。它是快速初筛工具——最适合在正式招募之前压力测试想法。真实访谈在全新领域仍不可替代。

**可以用自己的数据吗？**
可以。`scripts/prepare_data.py your_data.xlsx` 支持导入任何符合 13 字段 schema 的表格。

**支持什么语言？**
内置数据是中文旅行 App 场景，embedding 针对中文优化。英文/多语言支持在 roadmap 中（欢迎 PR）。

**数据真的脱敏了吗？**
是的。所有姓名、地点、日期和标识符在加密前已移除或替换。

---

## Roadmap

- [ ] 英文场景库
- [ ] CLI 模式（CI 集成）
- [ ] Web UI（Streamlit）
- [ ] 跨领域迁移（电商、金融、SaaS）
- [ ] 与真实用户的对比评估框架

欢迎到 [Issues](https://github.com/chuxin-wenxiang/virtual_user_skill/issues) 提需求或投票。

---

## 贡献

欢迎贡献，特别是：
- 垂直领域场景库（电商、金融等）
- 多语言 embedding
- 新的使用模式模板

---

## 许可证

MIT — 详见 [LICENSE](LICENSE)。

如果这个工具帮你节省了研究时间，点个 ⭐ 是最好的支持。


---

[English version](./README.md)
