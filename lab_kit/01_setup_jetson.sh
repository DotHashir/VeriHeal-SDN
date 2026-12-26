#!/usr/bin/env bash
# ==============================================================================
# 01_setup_jetson.sh — Run on NVIDIA Jetson Orin Nano in the Lab
# ------------------------------------------------------------------------------
# 1. Sets MAXN power profile + locks max GPU/CPU clocks (`nvpmodel` + `jetson_clocks`)
# 2. Optionally frees ~1.2 GB unified RAM by pausing desktop GUI (`--headless`)
# 3. Installs/starts Ollama, imports pre-downloaded GGUFs offline, and warms up GPU
# 4. Launches VeriHeal-SDN Ryu OpenFlow v1.3 Controller on 0.0.0.0:6653 & :8080
#
# Usage:
#   bash lab_kit/01_setup_jetson.sh [--bundle-dir /path/to/offline_usb_bundle] [--model qwen2.5-coder:7b] [--headless]
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BUNDLE_DIR="${REPO_ROOT}/offline_usb_bundle"
MODEL_NAME="qwen2.5-coder:7b"
HEADLESS=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --bundle-dir) BUNDLE_DIR="$2"; shift 2 ;;
        --model) MODEL_NAME="$2"; shift 2 ;;
        --headless) HEADLESS=1; shift ;;
        *) shift ;;
    esac
done

echo "=== [1/5] Configuring Jetson Orin Nano Power & Memory ==="
if command -v nvpmodel >/dev/null 2>&1; then
    sudo nvpmodel -m 0 || true
fi
if command -v jetson_clocks >/dev/null 2>&1; then
    sudo jetson_clocks || true
fi
if [[ "${HEADLESS}" -eq 1 ]]; then
    echo "Stopping desktop display manager (gdm3) to reclaim ~1.2 GB unified RAM..."
    sudo systemctl stop gdm3 || true
fi
free -h

echo "=== [2/5] Starting Ollama Service ==="
if ! command -v ollama >/dev/null 2>&1; then
    if [[ -f "${BUNDLE_DIR}/ollama-linux-arm64.tgz" ]]; then
        echo "Installing Ollama offline from ${BUNDLE_DIR}/ollama-linux-arm64.tgz..."
        sudo tar -C /usr -xzf "${BUNDLE_DIR}/ollama-linux-arm64.tgz"
    else
        echo "[WARN] ollama not installed and offline tarball not found. Installing via official script..."
        curl -fsSL https://ollama.com/install.sh | sh
    fi
fi

if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    nohup env OLLAMA_HOST=0.0.0.0:11434 ollama serve > "${REPO_ROOT}/ollama_server.log" 2>&1 &
    sleep 3
fi

echo "=== [3/5] Importing & Warming Up Quantized LLM (${MODEL_NAME}) ==="
if [[ -d "${BUNDLE_DIR}/models" ]]; then
    pushd "${BUNDLE_DIR}/models" >/dev/null
    if [[ -f "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf" ]]; then
        ollama create qwen2.5-coder:7b -f "${REPO_ROOT}/lab_kit/modelfiles/Modelfile.qwen2.5-coder-7b"
    fi
    if [[ -f "Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf" ]]; then
        ollama create llama3.1:8b -f "${REPO_ROOT}/lab_kit/modelfiles/Modelfile.llama3.1-8b"
    fi
    if [[ -f "Llama-3.2-3B-Instruct-Q4_K_M.gguf" ]]; then
        ollama create llama3.2:3b -f "${REPO_ROOT}/lab_kit/modelfiles/Modelfile.llama3.2-3b"
    fi
    popd >/dev/null
fi

if ! ollama list | awk '{print $1}' | grep -qx "${MODEL_NAME}"; then
    echo "Model ${MODEL_NAME} not yet registered locally; pulling from registry..."
    ollama pull "${MODEL_NAME}"
fi

echo "Warming up ${MODEL_NAME} into Jetson GPU memory (prevents cold-start timeout)..."
curl -s http://127.0.0.1:11434/api/generate \
    -d "{\"model\": \"${MODEL_NAME}\", \"prompt\": \"Return {}\", \"format\": \"json\", \"stream\": false, \"keep_alive\": \"45m\"}" >/dev/null

echo "=== [4/5] Starting Background Jetson Telemetry Logger (tegrastats) ==="
mkdir -p "${REPO_ROOT}/hw_results"
if command -v tegrastats >/dev/null 2>&1; then
    pkill -f "tegrastats --interval" || true
    nohup tegrastats --interval 500 > "${REPO_ROOT}/hw_results/jetson_tegrastats.log" 2>&1 &
    echo "Logging GPU/RAM/Power every 500ms -> hw_results/jetson_tegrastats.log"
fi

echo "=== [5/5] Launching VeriHeal-SDN Ryu OpenFlow v1.3 Controller ==="
export OLLAMA_HOST="http://127.0.0.1:11434"
export OLLAMA_MODEL="${MODEL_NAME}"
export OLLAMA_TIMEOUT_S="30.0"
export VERIHEAL_MODE="P"

if [[ -f "${BUNDLE_DIR}/veriheal_ryu_arm64.tar" ]] && command -v docker >/dev/null 2>&1; then
    docker load -i "${BUNDLE_DIR}/veriheal_ryu_arm64.tar"
    exec docker run --rm -it --network host \
        -e OLLAMA_HOST="${OLLAMA_HOST}" \
        -e OLLAMA_MODEL="${OLLAMA_MODEL}" \
        -e VERIHEAL_MODE="P" \
        -v "${REPO_ROOT}:/app" \
        veriheal-ryu:arm64
else
    if [[ ! -d "${REPO_ROOT}/.venv_ryu" ]]; then
        PY_BIN="$(command -v python3.9 || command -v python3.10 || command -v python3)"
        echo "Creating controller virtualenv using ${PY_BIN}..."
        "${PY_BIN}" -m venv "${REPO_ROOT}/.venv_ryu"
        "${REPO_ROOT}/.venv_ryu/bin/pip" install "pip<24.1" "setuptools<67.6.0" "wheel<0.40.0"
        "${REPO_ROOT}/.venv_ryu/bin/pip" install \
            "eventlet==0.30.2" "dnspython==1.16.0" "ryu==4.34" "networkx==3.1" "requests==2.31.0"
    fi
    cd "${REPO_ROOT}"
    exec "${REPO_ROOT}/.venv_ryu/bin/ryu-manager" \
        --observe-links \
        --ofp-tcp-listen-port 6653 \
        --wsapi-host 0.0.0.0 \
        --wsapi-port 8080 \
        controller.py
fi
