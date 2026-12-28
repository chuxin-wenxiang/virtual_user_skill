# virtual_user_skill

## v2027 individual-memory preview

[Download alpha.29](https://github.com/chuxin-wenxiang/virtual_user_skill/releases/tag/v2027.0.0-alpha.29) · [Setup and usage](skills/authentic-user-v2027/README.md) · [Example interview](skills/authentic-user-v2027/examples/interview-demo.md) · [Results and limitations](skills/authentic-user-v2027/references/results-alpha16.md)

The v2027 Skill turns an authorized, time-bounded history into a simulated interview. A guided workflow separates historical statements, tentative explanations, optional attitude estimates and questions for the real person. Scripts extract cited fields and reconstruct the reviewed output. Ordinary interviews use the host model. Real records, credentials and held-out outcomes are excluded from this package.

[Alpha.29](skills/authentic-user-v2027/references/detail-alpha29.md) checks whether an explanation preserves a specific person's constraints, exceptions and direction of choice. Its separate three-step exercise distinguishes an event from an explicit change of mind. In the [hotel study](research/v2027/results-hotel.md), both versions passed 11 of 12 strict synthetic comparisons. None of the 43 real windows had a complete, verifiable sequence. Real-world change detection remains unmeasured.

[Alpha.28](skills/authentic-user-v2027/references/independent-alpha28.md) separates recorded actions, first-hand statements and the time each became available. A [synthetic example](skills/authentic-user-v2027/examples/independent-demo.md) shows how to check an event without assuming a change of mind. The [24-person recheck](research/v2027/results-memory.md#来源复核与三轮稳定性) found eight explanations with citation gaps. All 194 valid category answers followed the last observed category. The new safeguards were tested offline.

[Alpha.27](skills/authentic-user-v2027/references/memory-alpha25.md) asks about the progress of a service request separately from the person’s own preferences. Follow-up questions allow for unchanged views, reported speech and hypothetical outcomes. Existing memory snapshots can be verified and advanced into a new directory. These changes were checked offline.

Alpha.26 aligns interview prompts and reports with evidence depth. Limited histories can support a description of prior ratings and, when the person's words support it, a conditional response. The next rating stays unknown. This revision was tested offline.

[Alpha.25](skills/authentic-user-v2027/references/memory-alpha25.md) rebuilds personal memory from dated, same-industry evidence. The [synthetic example](skills/authentic-user-v2027/examples/memory-demo.md) shows how an earlier pricing concern stays on record when new comments focus on cancellation terms. The interview checks personal choices, external constraints and changes in ratings separately. Model answers never become source records.

[The alpha.25 comparison](research/v2027/results-memory.md) used 24 previously unused profiles and identical histories across three conditions. The reference, memory and behavioral-check prompts produced 58, 62 and 65 correct category estimates out of 72 each. Carrying forward the latest category matched 69. All 194 valid model estimates agreed with that category, missing the only later change. More explanations retained recent wording, sometimes at the expense of earlier details. Independent review of meaning is pending. The study used short questions. Full interviews have stricter evidence requirements.

[Alpha.24](skills/authentic-user-v2027/references/update-alpha24.md) compares [earlier and added evidence](skills/authentic-user-v2027/examples/update-demo.md) within one industry. [Two reviewed interviews](skills/authentic-user-v2027/examples/updated-interviews-demo.md) show which claims cite new information, which rely on old records and which still need confirmation from the person. Neither a rating change nor a new request from a companion establishes a change of mind.

In the [alpha.24 time comparison with 24 people](research/v2027/results-time-update.md), adding feedback from the latest survey time yielded 58 correct estimates in 72 slots, up from 52. All six gains came from fewer abstentions. The model abstained for all three people whose later feedback changed category. The latest survey and historical mode scored 63 and 66 respectively. All 216 explanations passed the format check. Independent assessment of their meaning is pending.

[Alpha.23](skills/authentic-user-v2027/references/contrast-alpha23.md) pairs each supported personal hypothesis with its reviewed quotes. The [attitude report](skills/authentic-user-v2027/examples/attitude-demo.md) separates earlier, simultaneous and later feedback, and flags claims that may exceed their citations. These changes have been checked offline. Their effect on new interviews remains untested.

[Alpha.22](skills/authentic-user-v2027/references/personal-alpha22.md) checks who expressed a preference, how strong the evidence is and whether the source supports the proposed response. A [local timeline](skills/authentic-user-v2027/examples/timeline-demo.md) shows adjacent survey scores, including gaps and reversals. An AI development review of 193 prior judgments found 67 partially supported among 177 retained. Replaying the new field checks flagged 55 of those 67. Independent human review is pending.

In the [previous 24-person, three-condition study](research/v2027/results-20261224.md), adding quotes to dated ratings yielded 60 correct estimates out of 72 planned positions, versus 59 without quotes and 66 for the last rating alone. Both conditions missed both category changes. Of 216 explanation attempts, 149 violated the required direction format. Independent ratings of the explanations are pending. This study used a short research prompt frozen with alpha.21.

In the [earlier eight-person trial](skills/authentic-user-v2027/references/pilot-20261216.md), all 16 raw forecasts repeated the last rating category. Ten of 16 planned forecasts were correct after review, compared with 12 for the last rating alone. The trial used frozen alpha.16 code. [Alpha.20](skills/authentic-user-v2027/references/evidence-first-alpha20.md) withholds computed controls during generation, flags unsupported preferences for follow-up and isolates conflicting estimates. [Alpha.21](skills/authentic-user-v2027/references/complaint-alpha21.md) separates reported compensation from refunds, requests and unrelated charges. Read the [synthetic example](skills/authentic-user-v2027/examples/complaint-demo.md). Independent validation is pending.

Try the offline synthetic demo from the repository root with Python 3.10 or newer.

```bash
cd skills/authentic-user-v2027
python3 scripts/interview.py demo --dir outputs/first-demo
python3 scripts/frequency.py demo --dir outputs/frequency-demo
python3 scripts/attitude_timeline.py demo --dir outputs/timeline-demo
python3 scripts/experience_update.py demo --dir outputs/history-update
python3 scripts/replay_updates.py --current-report --dir outputs/citation-demo
python3 scripts/interview_repeat.py demo --dir outputs/repeat-demo
```

The [two-interview comparison](skills/authentic-user-v2027/examples/repeat-demo.md) shows where the same person’s simulated answers draw on different quotes. [Check a repeat locally](skills/authentic-user-v2027/references/repeat-alpha19.md) to see whether the first candidate survived review and whether the wording or sources changed. The tool does not certify semantic agreement or request another generation.

For [clause-level citations and interview prompts](skills/authentic-user-v2027/references/citations-alpha18.md), open `outputs/citation-demo/A012/interview.md`. The rental example shows how a date supports a time reference while a past quote informs a tentative preference. The audit separates unused selections from the fields cited during review.

For historical counts, [see a synthetic example](skills/authentic-user-v2027/examples/frequency-demo.md). The [counting method and checks](skills/authentic-user-v2027/references/frequency-alpha17.md) distinguish survey tags from literal mentions in feedback. Both use the complete eligible time window and run locally without model calls.

To see how a change in the speaker affects a recommendation, [compare the two hotel scenarios](skills/authentic-user-v2027/examples/change-demo.md). Run `python3 scripts/replay_updates.py --dir outputs/changes` in the Skill directory to replay 16 synthetic answers and reviews offline.

Historical quotes helped distinguish paired feedback in a local retrieval test. We have **no reliable evidence of better individual prediction or independently verified simulation accuracy**. A local 737-user test of statistical models and a retrospective review of older generated answers found no clear predictive advantage. The latest synthetic checks exercise attribution and updates when a speaker changes their stated preference. See the [previous completed eight-user trial](skills/authentic-user-v2027/references/pilot-20261031-decision.md) and the [open-source review](docs/v2027-open-source-review-20261031.md).

For the three-arm design, see the [study instructions](research/v2027/evidence_trial.md) and [change and paired retrieval diagnostics](research/v2027/diagnostics.md). For an offline evaluation of generated reasons, see the [matched-feedback review kit](research/v2027/README.md) and [retrospective findings](research/v2027/findings.md). These research tools are separate from the installable Skill. Independent human ratings are pending.

## Earlier implementation

> **AI virtual users powered by 54k+ real, anonymized user-research scenarios.**
> Stop interviewing prompt-engineered personas. Start talking to ones built from actual data.

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://python.org)
[![Scenarios](https://img.shields.io/badge/scenarios-54%2C631-orange.svg)](#data)
[![GitHub stars](https://img.shields.io/github/stars/chuxin-wenxiang/virtual_user_skill?style=social)](https://github.com/chuxin-wenxiang/virtual_user_skill/stargazers)

---

## Why this exists

Most "AI user research" tools today are GPT pretending to be five different people. The personas all talk the same, agree too easily, and never bring up the things you didn't already know to ask about.

This project takes a different route: **vector-search over 54,631 real, anonymized user scenarios** (collected from years of travel-app user research), then lets an LLM generate distinct virtual users grounded in that retrieved data. The result feels closer to interviewing actual humans — they contradict themselves, surface unexpected pain points, and disagree with you when warranted.

---

## Demo

> Ask a product question in natural language → retrieve matching real-world scenarios → ground your AI personas in actual data.

### Full Demo (5 min)

[![Full Demo](assets/demo/virtual_user_skill_demo_full.gif)](assets/demo/virtual_user_skill_demo_full.mp4)

### 5 Working Modes

**01 · Exploration — 1v1 Interview + Debate**

Generate 8-10 distinct user archetypes, then conduct multi-turn interviews or set up a user debate.

![Exploration Mode](assets/demo/mode_1_exploration.gif)

**02 · PMF Validation — Sean Ellis Scale, ≥40% = Pass**

Stress-test your product hypothesis against real user data with quantified PMF scoring.

![PMF Validation](assets/demo/mode_3_pmf_validation.gif)

**03 · PRD Calibration — 4-Dimension Scoring + Data Plan**

Multi-user critique on your spec with adversarial feedback and data-backed improvement paths.

![PRD Calibration](assets/demo/mode_4_prd_calibration.gif)

**04 · Metrics Voting — Pre-Launch Metric Estimation**

Virtual users estimate click-through rates, retention, and conversion before you ship.

![Metrics Voting](assets/demo/mode_5_metrics_voting.gif)

**05 · Debate — Multi-Perspective Confrontation**

Two user groups argue opposing views on your feature, producing a synthesis report.

![Debate Mode](assets/demo/mode_2_debate.gif)

---

## Quick start (3 steps)

```bash
# 1. Clone and set up
git clone https://github.com/chuxin-wenxiang/virtual_user_skill.git
cd virtual_user_skill
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 2. Initialize encryption key for the bundled scenario library
python src/encrypt.py

# 3. Ask your first question
python src/main.py "What do users care about most when booking a flight?"
```

You'll get 8-10 user types back. Pick which to converse with, and the tool runs a multi-turn interview against each.

---

## Use cases

| Mode | When to use | What you get |
|---|---|---|
| **Exploration** | "What's the user landscape for X?" | 8-10 distinct user types with backgrounds, pain points, emotions |
| **PMF Validation** | "Does this need actually exist?" | Sean Ellis scale scoring, confidence grading, risk assessment |
| **PRD Calibration** | "Will users actually use this?" | 4-dimension scoring + data validation plan |
| **Metrics Voting** | "What will click-through / retention look like?" | Pre-launch metric estimation from virtual user panels |
| **Debate** | "What are the opposing views on this feature?" | Multi-perspective confrontation + synthesis report |

---

## How it works

```
Your question
    ↓
[1] Vector search over 54,631 anonymized scenarios
    ↓
[2] Top-k retrieved scenarios → cluster into distinct user archetypes
    ↓
[3] LLM generates fully-fleshed virtual users with names, backgrounds, pain points, emotions
    ↓
[4] You pick one or more → multi-turn dialogue
    ↓
[5] Auto-generated insight report (Markdown)
```

- **Retrieval**: 768-dim `text2vec-base-chinese` embeddings, pre-computed
- **Storage**: Fernet-encrypted scenario library (privacy by default)
- **Generation**: pluggable LLM (defaults to GPT-4-class via OpenAI-compatible API)

---

## Data

The bundled `scenario_library.json.enc` contains 54,631 anonymized user research scenarios across 13 fields:

`user_name | user_background | content_scope | is_outbound_travel | scenario | task | expected_outcome | current_solution | delight_points | pain_points | improvement_directions | underlying_needs | emotion_tags`

All personally identifiable information has been stripped. The data is encrypted at rest with a key generated locally on first run (`~/.virtual_user/.key`) — never shared, never uploaded.

A small **sample of 50 anonymized scenarios** ships unencrypted in `data/sample_scenarios.json` so you can inspect the structure before running anything.

---

## Comparison

| Approach | Realism | Diversity | Bias risk | Setup |
|---|---|---|---|---|
| Prompt-engineered persona | Low | Low (LLM convergence) | High | Free, fast |
| Real interviews | High | Medium | Low | Slow, expensive |
| **virtual_user_skill** | Medium-High | **High (data-driven)** | **Low (real voices)** | One-time setup |

---

## FAQ

**Is this a replacement for real user interviews?**
No. It's a fast first-pass screen — best for stress-testing ideas before committing to recruitment. Real interviews still win for novel domains.

**Can I use my own data instead?**
Yes. `scripts/prepare_data.py your_data.xlsx` ingests any spreadsheet matching the 13-field schema.

**What languages does it support?**
The bundled data is Chinese travel-app scenarios. Embeddings are Chinese-tuned. English/multilingual support is on the roadmap (PRs welcome).

**Is the data really anonymized?**
Yes. All names, locations, dates, and identifiers were replaced or removed before encryption. The repo is licensed MIT specifically because the data is safe to share.

---

## Roadmap

- [ ] English scenario library
- [ ] CLI mode for CI integration
- [ ] Web UI (Streamlit)
- [ ] Cross-domain transfer (e-commerce, fintech, SaaS)
- [ ] Compare-with-real-users evaluation framework

Open an [issue](https://github.com/chuxin-wenxiang/virtual_user_skill/issues) to vote or propose.

---

## Contributing

Contributions welcome — especially:
- Domain-specific scenario libraries (e-commerce, fintech, etc.)
- Multilingual embeddings
- New use case templates

See [CONTRIBUTING.md](CONTRIBUTING.md) (TODO) for details.

---

## License

MIT — see [LICENSE](LICENSE).

If this saves you research time, a ⭐ helps a lot. Thanks for reading.


---

[中文版 / Chinese version](./README_zh.md)
