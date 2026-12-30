@echo off
setlocal
title Strata - Qwen4-35B-A3B Balanced (http://127.0.0.1:8080)
set "STRATA_BIN=%LOCALAPPDATA%\Strata\terminal\current\bin"
set "PATH=%PATH%;%STRATA_BIN%"
set "HTTP_PROXY="
set "HTTPS_PROXY="
set "http_proxy="
set "https_proxy="
set "HF_ENDPOINT=https://hf-mirror.com"

echo ============================================================
echo  Strata + Qwen4-35B-A3B Balanced (22.6GB pack + 21.8GB PLE)
echo  Endpoint : http://127.0.0.1:8080/v1   (OpenAI ºÊ»›)
echo  Context  : 16384
echo  Data dir : D:\LLM\strata
echo  NOTE: 8080 ”Î start_llm.bat ≥ÂÕª£¨∆Ù∂Ø«∞«Îœ»Õ£µÙ llama-server°£
echo  Keep this window open. Ctrl+C stops the model.
echo ============================================================
echo.

call "%STRATA_BIN%\strata.cmd" launch --family qwen4-35b-a3b --model balanced --context 16k --vision off --access local --port 8080 --data-dir "D:\LLM\strata" --no-tui --yes

echo.
echo Strata stopped.
pause
