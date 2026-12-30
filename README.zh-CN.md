# llm-hardware-bench · 本地大模型硬件众包跑分

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Pages](https://img.shields.io/badge/dashboard-online-brightgreen.svg)](https://china-magic-ai.github.io/llm-hardware-bench/)
[![Validate](https://github.com/china-magic-ai/llm-hardware-bench/actions/workflows/validate-submission.yml/badge.svg)](https://github.com/china-magic-ai/llm-hardware-bench/actions/workflows/validate-submission.yml)
[![Release](https://img.shields.io/github/v/release/china-magic-ai/llm-hardware-bench?display_name=tag)](https://github.com/china-magic-ai/llm-hardware-bench/releases/latest)
[![Stars](https://img.shields.io/github/stars/china-magic-ai/llm-hardware-bench?style=social)](https://github.com/china-magic-ai/llm-hardware-bench/stargazers)

[English](README.md) | **简体中文** | [日本語](README.ja.md)

**「我这套硬件到底能跑哪个大模型、跑多快、划不划算？」**——本机一键测速，并把成绩汇成社区可比对的公开看板。

## 能做什么

- **本机一键评测**：自动采集 CPU / 显卡 / 显存 / 内存 / 驱动，测流式生成 `tok/s`、TTFT、PP 速度，结合 `prices.csv` 算性价比，生成 `report.html` 对比表与生长曲线。
- **众包看板**：`Issue/PR 表单 → JSON 入库 → GitHub Actions 聚合 → GitHub Pages 看板`，按同款显卡、同模型、同量化横向比较真实成绩。
- **三档来源标记**：`measured` 实测 / `community` 社区提交 / `estimated` 推算，看板分色徽章展示，推算档默认隐藏、不参与真实排名。

## 效果预览

**众包跑分看板** — 来源徽章、筛选器与同配置排名：

![众包跑分看板](assets/leaderboard.png)

**本机评测报告** — 记录明细、生长曲线与性价比排行：

![本机评测报告](assets/report.png)

**跑分市场（本机控制台）** — 按配置相似度排序、优化空间提示与一键上传：

![跑分市场](assets/market.png)

## 跑分市场：查大家的成绩、一键上传

双击 `start_panel.bat` 打开本机控制台，切到「**跑分市场**」标签（或直接访问 `http://127.0.0.1:8010/#market`）：

- **相似配置优先**：自动读取本机显卡 / 显存 / 内存 / CPU，按配置相似度排序，并标记「同配置 / 相近 / 其他」；也可切换查看全部硬件配置的跑分。
- **优化空间提示**：基于同配置 / 相近配置样本，自动对比同卡同模型同量化的速度差距（软件优化）、跨显存/内存档位的收益（硬件优化）与量化权衡。
- **一键上传**：选择本机测试记录 → 自动剔除 `hostname`、模型绝对路径与逐题输出 → 交叉校验 → 通过 GitHub API 建分支提交 PR（需把 token 写入 `.secrets/github_token`，已 gitignore）；无 token 时可「仅生成提交文件」再手工提 PR 或填 Issue 表单。
- **数据来源**：优先在线拉取 Pages 的 `leaderboard.json`，网络不可用时回退本地聚合结果；三档来源标记与 Pages 看板保持一致。

## 快速开始（本机评测）

启动任意本地 OpenAI 兼容模型服务（llama.cpp / Ollama / vLLM / Strata 等，默认 `http://127.0.0.1:8080/v1`），然后：

```bash
python scripts/run_all.py --label "换 32G 内存后"     # 硬件 → 测速 → 归档 → 报告
python scripts/run_all.py --hw-only                    # 只采集硬件，不连模型
```

或双击 `start_panel.bat` 打开 `http://127.0.0.1:8010/` 在网页里选模型点「开始测试」。
模型目录可通过环境变量 `LLM_DIR` 指定（默认仓库根的 `llm/`），详见 [SKILL.md](SKILL.md)。

> **关于准确率题库**：本仓库不包含评测题库。上游 C-Eval / CMMLU 为 CC BY-NC-SA 4.0（禁止商用），
> 因此未随 MIT 代码一起分发。如需准确率评测，请按上游许可自行准备 `questions.json` 后使用
> `scripts/bench_acc.py`；不准备题库不影响测速与众包看板功能。

## 提交成绩到众包看板

**最快方式（无需 Git）**：[点此填写跑分表单](https://github.com/china-magic-ai/llm-hardware-bench/issues/new?template=benchmark-submission.yml)，填完自动生成 PR 待维护者审核。

或从本机真实测试记录生成带证据的 `measured` 提交：

```bash
# 1) 从本机真实测试记录生成 measured 提交（自动剔除主机名等隐私字段）
python scripts/submit_benchmark.py --from-run <run_id> --submit-by "你的署名"
# 2) 校验 schema / 证据 / 隐私
python scripts/validate_submission.py
# 3) 提 PR，或在 GitHub 上用 Issue 模板「提交本机大模型跑分」填报
```

合入 `main` 后，GitHub Actions 自动校验并生成：

- `community/leaderboard.csv` / `community/leaderboard.json`
- `docs/index.html`（Pages 看板，支持来源档位、GPU、模型、量化筛选与同配置排名）

三档定义、字段格式与贡献许可见 [CONTRIBUTING.md](CONTRIBUTING.md)，样例见 [community/examples/](community/examples/)。

## 开源与贡献授权

以 [MIT License](LICENSE) 开源。所有 Issue / PR 数据提交均视为贡献者确认有权以 MIT 许可发布；
建议在 PR 描述末尾附 `Signed-off-by: 姓名 <邮箱>` 以形成可追溯的授权链，便于后续商业化与融资尽调。

## 联系与合作

欢迎围绕本项目交流开源共建、硬件实测数据、AI 一体机与行业方案合作，以及项目投资洽谈：

- **微信 / WhatsApp**：`15588605664`
- **提问、建议与跑分讨论**：[GitHub Discussions](https://github.com/china-magic-ai/llm-hardware-bench/discussions)

> 商务与技术合作请尽量说明来意与场景，便于高效沟通。
