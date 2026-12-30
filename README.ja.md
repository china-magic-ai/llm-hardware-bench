# llm-hardware-bench · ローカルLLM向けハードウェア クラウドソーシング・ベンチマーク

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Pages](https://img.shields.io/badge/dashboard-online-brightgreen.svg)](https://china-magic-ai.github.io/llm-hardware-bench/)
[![Validate](https://github.com/china-magic-ai/llm-hardware-bench/actions/workflows/validate-submission.yml/badge.svg)](https://github.com/china-magic-ai/llm-hardware-bench/actions/workflows/validate-submission.yml)
[![Release](https://img.shields.io/github/v/release/china-magic-ai/llm-hardware-bench?display_name=tag)](https://github.com/china-magic-ai/llm-hardware-bench/releases/latest)
[![Stars](https://img.shields.io/github/stars/china-magic-ai/llm-hardware-bench?style=social)](https://github.com/china-magic-ai/llm-hardware-bench/stargazers)

[English](README.md) | [简体中文](README.zh-CN.md) | **日本語**

> *「自分のPCではどのローカルLLMが動くのか、どれくらい速いのか、コストに見合うのか？」*
> 自機をワンコマンドで計測し、公開ランキングへ結果を共有できます。

## できること

- **ローカル一括計測**：CPU / GPU / VRAM / RAM / ドライバを自動検出し、ストリーミング生成 `tok/s`・TTFT・PP 速度を計測。`prices.csv` と組み合わせてコストパフォーマンスを算出し、比較表と推移グラフを含む `report.html` を生成します。
- **クラウドソーシング版ランキング**：`Issue/PR フォーム → JSON 登録 → GitHub Actions 集計 → GitHub Pages ダッシュボード`。同じ GPU・モデル・量子化の実測値を横断比較できます。
- **3段階のデータ出所**：`measured`（実測）/ `community`（コミュニティ投稿）/ `estimated`（推定）。ダッシュボードで色分け表示され、`estimated` は既定で非表示・順位対象外です。

## プレビュー

**公開ランキング** — 出所バッジ、フィルタ、同構成ランキング：

![公開ランキング](assets/leaderboard.png)

**ローカル計測レポート** — 実行履歴、推移グラフ、コストパフォーマンス順位：

![ローカル計測レポート](assets/report.png)

**ベンチマーク・マーケット（ローカルコンソール）** — 構成類似度順、最適化ヒント、ワンクリック投稿：

![ベンチマーク・マーケット](assets/market.png)

> スクリーンショットは現在中国語UIですが、計測指標・ワークフローは言語に依存しません。

## ベンチマーク・マーケット：みんなの結果を見る、自分の結果を投稿する

`start_panel.bat` をダブルクリックしてローカルコンソールを開き、「**跑分市场**（ベンチマーク・マーケット）」タブへ切り替えます（`http://127.0.0.1:8010/#market` でも可）：

- **近似構成を優先表示**：自機の GPU / VRAM / RAM / CPU を読み取り、構成の類似度で並べ替え、「同一構成 / 近似 / その他」を表示。全ハードウェアのランキングへ切り替えも可能です。
- **最適化のヒント**：同一・近似構成のサンプルを比較し、ソフトウェア面の改善余地（同一GPU・モデル・量子化での速度差：KVキャッシュ精度、MTP、ドライバ、ビルド）、ハードウェア増強の効果（VRAM / RAM 容量帯）、量子化のトレードオフを提示します。
- **ワンクリック投稿**：ローカル計測履歴を選択 → `hostname`・モデルの絶対パス・設問ごとの出力を自動除去 → 数値のクロスチェック → GitHub API でブランチ作成＆PR作成（トークンは `.secrets/github_token` へ保存、gitignore 済み）。トークンがない場合は投稿ファイルのみ生成し、手動で PR または Issue フォームから投稿できます。
- **データ取得元**：Pages の `leaderboard.json` を優先取得し、オフライン時はローカル集計結果へフォールバック。出所3段階の扱いは Pages ダッシュボードと同一です。

## クイックスタート（ローカル計測）

ローカルの OpenAI 互換モデルサーバーを起動します（llama.cpp / Ollama / vLLM / Strata など、既定 `http://127.0.0.1:8080/v1`）：

```bash
python scripts/run_all.py --label "RAM 32GB 増設後"   # ハードウェア → 速度 → 保存 → レポート
python scripts/run_all.py --hw-only                   # ハードウェアのみ（モデル不要）
```

または `start_panel.bat` をダブルクリックして `http://127.0.0.1:8010/` を開き、ブラウザでモデルを選んで「開始」を押します。
モデルディレクトリは環境変数 `LLM_DIR` で指定できます（既定はリポジトリ直下の `llm/`）。詳細は [SKILL.md](SKILL.md)（中国語）参照。

> **正答率テスト用データセットについて**：本リポジトリには評価問題集を同梱していません。上流の C-Eval / CMMLU は CC BY-NC-SA 4.0（非商用）のため、MIT ライセンスのコードと一緒には配布していません。正答率を測る場合は上流ライセンスに従って `questions.json` を各自用意し、`scripts/bench_acc.py` を使用してください。用意しなくても速度計測と公開ランキングは利用できます。

## 結果をランキングへ投稿

**最短方法（Git 不要）**：[投稿フォーム](https://github.com/china-magic-ai/llm-hardware-bench/issues/new?template=benchmark-submission.yml)に入力すると、自動で検証用 PR が作成されメンテナーがレビューします。

またはローカルの実測履歴からエビデンス付き `measured` 投稿を生成：

```bash
# 1) 実測履歴から measured 投稿を生成（ホスト名などのプライバシー項目を自動除去）
python scripts/submit_benchmark.py --from-run <run_id> --submit-by "your-handle"
# 2) スキーマ / エビデンス / プライバシーを検証
python scripts/validate_submission.py
# 3) PR を作成、または GitHub の Issue テンプレート「提交本机大模型跑分」から投稿
```

`main` へマージされると、GitHub Actions が自動検証して以下を生成します：

- `community/leaderboard.csv` / `community/leaderboard.json`
- `docs/index.html`（Pages ダッシュボード：出所 / GPU / モデル / 量子化フィルタ、同構成ランキング）

出所3段階の定義・フィールド仕様・貢献ライセンスは [CONTRIBUTING.md](CONTRIBUTING.md)（中国語）、サンプルは [community/examples/](community/examples/) を参照してください。

## ライセンスと貢献の権利許諾

[MIT License](LICENSE) で公開しています。Issue / PR でデータを投稿した時点で、投稿者は MIT ライセンスでの公開権利があることを確認したものとみなします。
将来の商用化・デューデリジェンスに備え、PR 説明末尾へ `Signed-off-by: 名前 <メール>` の付記を推奨します。

## 連絡先・コラボレーション

オープンソース共同開発、実測データの共有、AI 一体機・業界向けソリューション、投資のご相談など、お気軽にどうぞ：

- **WeChat / WhatsApp**：`15588605664`
- **質問・提案・ベンチマークの議論**：[GitHub Discussions](https://github.com/china-magic-ai/llm-hardware-bench/discussions)

> 業務・技術のご相談は、用途と背景を簡単に添えていただけるとスムーズにやり取りできます。
