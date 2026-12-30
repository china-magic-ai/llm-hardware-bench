---
name: llm-hardware-bench
description: 本机硬件（显卡/内存/CPU）与本地大模型的基准测试与众包看板：自动采集硬件、测 tok/s、维护价格、生成对比表与生长曲线，并按三档来源标记聚合社区成绩。触发词：测硬件、跑个基准、对比显卡 tok/s、性价比电脑、众包跑分。
agent_created: true
---

# llm-hardware-bench

拆装硬件 / 换模型后跑一次，自动记录一条「GPU + 显存 + 内存 + 价格 + tok/s」，
累积成 `runs.csv` 与 `report.html`（对比表 + 生长曲线 + 性价比排行）；
再通过众包流水线把成绩汇入 `docs/index.html`（GitHub Pages 看板）。

> 全部本地文件，仅依赖 Python 标准库，不依赖第三方库或云端。

## 何时用

- 拆装/更换显卡、内存、CPU，或升级驱动后，想量化记录性能
- 换模型或换量化（如 `IQ2_XXS` → `Q4_K_M`），想对比速度
- 想输出「显卡 × tok/s × 价格」对比表，配出一台性价比最高的电脑
- 想把自己机器的数据提交到社区看板，或查看同款硬件的实测成绩

## 本机评测

**前提**：模型服务已启动（默认 `http://127.0.0.1:8080/v1`，可用 `--base-url` 改，如 Ollama 用 `http://127.0.0.1:11434/v1`）。

```bash
python scripts/run_all.py --label "换 32G 内存后"     # 硬件 → 测速 → 归档 → 报告
python scripts/run_all.py --hw-only                    # 只采硬件
python scripts/run_all.py --skip-acc --runs 3          # 只测速
python scripts/report.py                               # 只重新生成 report.html
```

或双击 `start_panel.bat` 打开 `http://127.0.0.1:8010/` 在网页里选模型点「开始测试」。
模型目录由环境变量 `LLM_DIR` 控制（默认仓库根下的 `llm/`），连接器参数在 `scripts/panel_server.py` 顶部 `LLAMA_ARGS`。

常用参数：`--label`（备注）、`--base-url`、`--model`、`--runs 3`（测速重复取中位数）、
`--max-tokens 256`、`--quant` / `--runtime`（覆盖记录名）、`--data-dir`。

**测速口径**：tok/s = 流式生成阶段 `(completion_tokens-1)/耗时` 的中位数（1 次预热）；TTFT 为首 token 延迟；`pp_tok_s` 为 prompt 处理速度。
对比时务必保证 **同一模型 + 同一量化 + 同一 ctx/推理参数**；MTP/投机解码、`-ctk/-ctv` 量化、`-ncmoe` 都会显著改变 tok/s，记得写进 `--label`。

**价格维护**：`prices.csv` 格式 `type,key,price_cny,date,source,note`，只改 `price_cny` 即可；改完重跑 `python scripts/report.py` 刷新全部历史行性价比。

**准确率题库（可选）**：本仓库不附带 `questions.json`（上游 C-Eval/CMMLU 为 CC BY-NC-SA 4.0 非商用）。
自行按上游许可准备题库后，可用 `scripts/bench_acc.py` 与 `scripts/build_bank.py`；`run_all.py` 仅在检测到题库时跑准确率，否则自动跳过。

## 众包版流水线

`Issue/PR 表单 → community/submissions/*.json → GitHub Actions 聚合 → docs/index.html（Pages 看板）`

每条提交必须带三档来源标记 `source_tier`：

| 档位 | 含义 | 证据要求 | 看板处理 |
|---|---|---|---|
| `measured` 实测 | 本仓库脚本本机跑出 | `evidence.run_id` 指向 `runs/<run_id>.json`，CI 交叉核对 tok/s（容差 1%） | 进主榜 |
| `community` 社区提交 | 外部工具/手动实测 | `evidence.method` 写清工具、命令与参数（≥8 字） | 进主榜，蓝色徽章 |
| `estimated` 推算 | 按规格估算，未实际运行 | `evidence.method` 写清推算依据 | 默认隐藏，不参与排名 |

常用命令：

```bash
python scripts/submit_benchmark.py --from-run <run_id> --submit-by "署名"   # 从实测记录生成提交
python scripts/submit_benchmark.py --template community                     # 生成社区填报模板
python scripts/submit_benchmark.py --estimated --gpu ... --tok-s ... --method "..."  # 生成推算档
python scripts/issue_to_submission.py --issue-body-file <issue.md> --issue-number N  # Issue 表单转提交
python scripts/validate_submission.py                                       # 校验 schema/范围/证据/隐私
python scripts/aggregate.py                                                 # 生成 leaderboard.csv/.json + docs/index.html
```

- 校验脚本拦截 `hostname` / `mac` / `serial` / `api_key` 等隐私字段，并要求文件名与 `id` 一致。
- 三个 Actions：`.github/workflows/validate-submission.yml`（PR 校验）、`issue-to-pr.yml`（带 `benchmark-submission` 标签的 Issue 自动转 PR）、`pages.yml`（合入 main 后聚合并部署 `docs/` 到 Pages）。
- `docs/index.html` 在本地与 Pages 下会自动切换证据/贡献链接的相对或绝对地址。
- `community/examples/` 存有三档样例与 Issue 表单样例，不进正式榜单。
- 项目以 MIT 开源，贡献授权与 DCO 说明见 `README.md` / `CONTRIBUTING.md`。

## 文件结构

```
├── SKILL.md / README.md / CONTRIBUTING.md / LICENSE
├── prices.csv          # 【手动维护】价格库
├── runs.csv            # 汇总表（一行一次测试）
├── runs/<run_id>.json  # 单次测试全量明细
├── report.html         # 对比表 + 生长曲线 + 性价比排行
├── docs/index.html     # 众包 Pages 看板（由 aggregate.py 生成）
├── community/
│   ├── submissions/    # 众包提交 JSON（三档来源标记）
│   ├── examples/       # 填报样例
│   └── leaderboard.csv / .json
├── .github/            # Issue/PR 表单与 Actions
└── scripts/
    ├── hw.py / bench_speed.py / bench_acc.py / record.py / report.py / run_all.py
    ├── panel_server.py / download_models.py / common.py
    ├── submit_benchmark.py / validate_submission.py / issue_to_submission.py / aggregate.py
    └── build_bank.py / ifeval_rules.py   # 需自备题库后使用
```
