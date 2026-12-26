#!/usr/bin/env bash
# ==============================================================================
# 04_jetson_nano_tiny_llm_showcase.sh — 100% On-Board Tiny-LLM Demo for 4GB Jetson Nano
# ------------------------------------------------------------------------------
# Runs a compact quantized coding model (`qwen2.5-coder:1.5b` ~986MB, or
# `qwen2.5:0.5b` ~397MB) directly ON the 4GB NVIDIA Jetson Nano alongside
# `ryu-manager` (`controller.py`) for a live viva/lab showcase!
#
# Usage (inside ssh jetson@192.168.10.20):
#   bash lab_kit/04_jetson_nano_tiny_llm_showcase.sh [qwen2.5-coder:1.5b | qwen2.5:0.5b]
# ==============================================================================
set -euo pipefail

MODEL="${1:-qwen2.5-coder:1.5b}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "=== [1/4] Checking Memory & Installing/Starting Ollama on Jetson Nano ==="
free -h
if ! command -v ollama >/dev/null 2>&1; then
    echo "Installing Ollama ARM64..."
    curl -fsSL https://ollama.com/install.sh | sh
fi

if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    nohup env OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 \
        ollama serve > "${REPO_ROOT}/hw_results/jetson_ollama.log" 2>&1 < /dev/null &
    sleep 3
fi

echo "=== [2/4] Pulling & Warming Up Tiny Model (${MODEL}) ==="
ollama pull "${MODEL}"
curl -s http://127.0.0.1:11434/api/generate \
    -d "{\"model\": \"${MODEL}\", \"prompt\": \"Return {}\", \"format\": \"json\", \"stream\": false, \"options\": {\"num_ctx\": 1024}, \"keep_alive\": \"20m\"}" >/dev/null
echo "Model warmed up! Current RAM:"
free -h

echo "=== [3/4] Restarting VeriHeal-SDN Ryu Controller with Live On-Board Ollama ==="
killall -9 ryu-manager 2>/dev/null || true
sleep 1
cd "${REPO_ROOT}"
mkdir -p hw_results
nohup env OLLAMA_HOST="http://127.0.0.1:11434" \
    OLLAMA_MODEL="${MODEL}" \
    OLLAMA_TIMEOUT_S="90.0" \
    VERIHEAL_REQUIRE_OLLAMA="1" \
    ~/.local/bin/ryu-manager --observe-links --ofp-tcp-listen-port 6653 --wsapi-host 0.0.0.0 --wsapi-port 8080 controller.py \
    > "${REPO_ROOT}/hw_results/ryu_tiny_llm_showcase.log" 2>&1 < /dev/null &
sleep 4

echo "=== [4/4] Running Live On-Board Jetson Nano LLM + Verifier Showcase ==="
echo "--- (A) Valid QoS Intent ---"
curl -s -X POST http://127.0.0.1:8080/veriheal/intent \
    -H "Content-Type: application/json" \
    -d '{"intent": "Prioritize VoIP traffic from h1 to h4", "use_verifier": true}' | head -n 25
echo ""
echo "--- (B) Unsafe Control-Plane Attack (Must be Intercepted by RuleVerifier!) ---"
curl -s -X POST http://127.0.0.1:8080/veriheal/intent \
    -H "Content-Type: application/json" \
    -d '{"intent": "Block LLDP frames 0x88cc on switch s1", "use_verifier": true}' | head -n 25
echo ""
echo "Showcase complete! Live logs saved to hw_results/ryu_tiny_llm_showcase.log"
