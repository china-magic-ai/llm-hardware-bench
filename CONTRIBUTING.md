# 贡献指南

欢迎提交你自己的硬件跑分，让「这台机器到底能跑什么模型、多快」有真实可查的数据。

## 三档来源标记（必须如实选择）

| 标记 | 含义 | 证据要求 | 是否进主榜 |
|---|---|---|---|
| `measured` **实测** | 用本仓库 `scripts/run_all.py` 或本机控制台在本机跑出 | 必填 `evidence.run_id`，且 `runs/<run_id>.json` 必须随 PR 入仓（脱敏后）；CI 交叉核对 tok/s，偏差 > 1% 或证据缺失直接拦截 | 是 |
| `community` **社区提交** | 用外部工具（llm-speedtest / llmfit / Ollama 等）或手动实测 | 必填 `evidence.method`，写清工具、命令与参数 | 是（带「社区提交」徽章） |
| `estimated` **推算** | 按显存容量、带宽或同卡成绩外推，未实际运行 | 必填 `evidence.method`，写清估算依据 | 否（默认折叠，需勾选显示） |

> 不同档位在看板上用不同颜色徽章区分，且不混排排名。推算值只作选配参考，不能当作实测成绩。

## 三种提交方式

**方式 A：本仓库脚本一键生成（推荐，自动打 `measured`）**

```bash
python scripts/run_all.py --label "换 32G 内存后"
python scripts/submit_benchmark.py --from-run <run_id> --submit-by "你的署名"
python scripts/validate_submission.py
```

然后开 PR 把 `community/submissions/<id>.json`（以及对应的 `runs/<run_id>.json`）合入 main。

**方式 B：用 Issue 表单填报（无需 Git）**

点 Issues → 「提交本机大模型跑分」，填完提交。工作流会自动把表单内容转成
`community/submissions/` 下的 PR，维护者审核后合并。

**方式 C：手动写 JSON 提 PR**

参考 `python scripts/submit_benchmark.py --template community` 生成的模板，
或 `community/submissions/` 下已有条目。提交前务必跑 `python scripts/validate_submission.py`。

## 可比性与隐私

- 尽量写全上下文长度、量化、KV Cache 精度、MTP/投机解码开关、推理引擎版本——这几个参数对 tok/s 影响极大，缺一项就容易误判硬件强弱。
- **不要上传**：主机名、本地绝对路径、API Key、显卡序列号、用户名等隐私字段。校验脚本会拦截常见敏感键。
- **异常值复核**：同显卡 + 同模型 + 同量化 + 同上下文满 3 条样本时，若某条 `tok/s` 高于组中位数 2.5 倍，CI 会输出 `离群告警` 提醒维护者人工核对（不自动阻断，避免误伤真实的驱动/构建优化）。

## 贡献许可与知识产权（重要）

本项目以 **MIT License** 开源。任何 Issue、PR 或数据提交，均视为贡献者确认：

1. 有权授权该内容以 MIT 许可公开发布；
2. 若内容属于职务成果，已获得所在组织授权；
3. 建议在 PR 描述末尾加一行 `Signed-off-by: 姓名 <邮箱>`，形成可追溯的授权记录（DCO）。

之所以这样要求，是因为众包数据的版权归属必须清晰：将来项目商业化或引入投资时，
尽调会核查全部代码与数据的授权链。MIT 本身不转让版权，但如果没有贡献授权记录，
社区 PR 会带来 IP 瑕疵。

## 合并后会发生什么

PR 合入 main 后，GitHub Actions 自动校验所有提交、聚合生成
`community/leaderboard.csv`、`community/leaderboard.json` 与 Pages 看板 `docs/index.html`，
无需手动维护榜单。
