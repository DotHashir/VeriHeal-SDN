#!/usr/bin/env bash
# ==============================================================================
# 00_prepare_offline_usb.sh — Run AT HOME on your laptop (with Wi-Fi) BEFORE lab
# ------------------------------------------------------------------------------
# Packages VeriHeal-SDN source code, Modelfiles, ARM64 Ollama binary, and
# quantized GGUF LLM weights into `./offline_usb_bundle/` so you can copy one
# folder onto a USB 3.2 drive / SSD and set up the lab with ZERO internet!
#
# Usage:
#   bash lab_kit/00_prepare_offline_usb.sh [--code-only | --with-models | --with-container]
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
OUT_DIR="${REPO_ROOT}/offline_usb_bundle"

WITH_MODELS=0
WITH_CONTAINER=0
for arg in "$@"; do
    case "$arg" in
        --with-models) WITH_MODELS=1 ;;
        --with-container) WITH_CONTAINER=1 ;;
        --all) WITH_MODELS=1; WITH_CONTAINER=1 ;;
        --code-only) WITH_MODELS=0; WITH_CONTAINER=0 ;;
    esac
done

mkdir -p "${OUT_DIR}/models" "${OUT_DIR}/modelfiles"

echo "[1/4] Archiving VeriHeal-SDN repository and lab_kit scripts..."
tar --exclude="offline_usb_bundle" --exclude="__pycache__" --exclude=".git" \
    -czf "${OUT_DIR}/veriheal_sdn_project.tar.gz" -C "${REPO_ROOT}" .
cp -f "${REPO_ROOT}"/lab_kit/modelfiles/Modelfile.* "${OUT_DIR}/modelfiles/"
echo "      -> Saved ${OUT_DIR}/veriheal_sdn_project.tar.gz"

if [[ "${WITH_MODELS}" -eq 1 ]]; then
    echo "[2/4] Downloading ARM64 Ollama binary + Q4_K_M GGUF weights (resumable)..."
    curl -L -C - -o "${OUT_DIR}/ollama-linux-arm64.tgz" \
        "https://github.com/ollama/ollama/releases/latest/download/ollama-linux-arm64.tgz"

    # Primary 7B Coder model (~4.7 GB, fits 8GB Jetson Orin Nano cleanly)
    curl -L -C - -o "${OUT_DIR}/models/Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf" \
        "https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/main/qwen2.5-coder-7b-instruct-q4_k_m.gguf"

    # Secondary 8B Llama-3.1 model (~4.9 GB, Proposal Section 4.i)
    curl -L -C - -o "${OUT_DIR}/models/Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf" \
        "https://huggingface.co/bartowski/Meta-Llama-3.1-8B-Instruct-GGUF/resolve/main/Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf"

    # Lightweight 3B fallback (~2.0 GB, safety net if lab unit is 4GB Orin Nano)
    curl -L -C - -o "${OUT_DIR}/models/Llama-3.2-3B-Instruct-Q4_K_M.gguf" \
        "https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF/resolve/main/Llama-3.2-3B-Instruct-Q4_K_M.gguf"
else
    echo "[2/4] Skipping 5GB model downloads (re-run with --with-models on home Wi-Fi to fetch ARM64 Ollama + GGUFs)."
fi

if [[ "${WITH_CONTAINER}" -eq 1 ]]; then
    echo "[3/4] Building offline ARM64 Ryu container image tarball..."
    if command -v podman >/dev/null 2>&1; then
        podman build --arch arm64 -t veriheal-ryu:arm64 "${REPO_ROOT}"
        podman save -o "${OUT_DIR}/veriheal_ryu_arm64.tar" veriheal-ryu:arm64
    elif command -v docker >/dev/null 2>&1; then
        docker buildx build --platform linux/arm64 -t veriheal-ryu:arm64 --output "type=docker,dest=${OUT_DIR}/veriheal_ryu_arm64.tar" "${REPO_ROOT}"
    else
        echo "      [WARN] Neither podman nor docker found; skipping container export."
    fi
else
    echo "[3/4] Skipping ARM64 container build (re-run with --with-container if desired)."
fi

echo "[4/4] Generating SHA-256 checksums for USB transfer integrity..."
(cd "${OUT_DIR}" && sha256sum veriheal_sdn_project.tar.gz > SHA256SUMS.txt)
echo ""
echo "Offline bundle ready at: ${OUT_DIR}"
ls -lh "${OUT_DIR}"
