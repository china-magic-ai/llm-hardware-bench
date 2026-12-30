## 提交内容

- 来源档位：`measured` / `community` / `estimated`（三选一，须与 JSON 中 `source_tier` 一致）
- 硬件 / 模型 / 速度：
- 证据（`evidence.run_id` 或 `evidence.method`）：

## 自检清单

- [ ] 已运行 `python scripts/validate_submission.py` 且无错误
- [ ] `source_tier` 标记属实：`measured` 附 `runs/<run_id>.json`；`community` 写明测试方法；`estimated` 写明推算依据
- [ ] 未包含主机名、本地绝对路径、API Key、序列号或其他个人信息
- [ ] 同一硬件/模型/量化/参数，已尽量与看板现有条目保持可比口径
- [ ] 我确认有权贡献本条数据，并同意以 MIT 许可发布（如代表公司提交，已获授权）

Signed-off-by: （建议填写 `姓名 <邮箱>`，便于后续融资尽调时追溯贡献授权）
