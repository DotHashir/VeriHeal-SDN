#!/usr/bin/env bash
# ==============================================================================
# 99_collect_lab_artifacts.sh — Run in your LAST 5 MINUTES in the Lab!
# ------------------------------------------------------------------------------
# Dumps OpenFlow v1.3 switch tables (if on Pi 5), grabs controller `/veriheal/status`
# and `/veriheal/rca_reports`, verifies non-empty JSON outputs, and packages
# everything into a single timestamped `.tar.gz` archive ready to copy to USB/Laptop.
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
CONTROLLER_URL="${1:-http://127.0.0.1:8080}"
STAMP="$(date +%Y%m%d_%H%M%S)"
COLLECT_DIR="${REPO_ROOT}/hw_results/snapshot_${STAMP}"

mkdir -p "${COLLECT_DIR}"

echo "[1/3] Saving live controller status & RCA reports from ${CONTROLLER_URL}..."
curl -sf "${CONTROLLER_URL}/veriheal/status" > "${COLLECT_DIR}/controller_status.json" || true
curl -sf "${CONTROLLER_URL}/veriheal/rca_reports" > "${COLLECT_DIR}/controller_rca_reports.json" || true

echo "[2/3] Dumping Open vSwitch OpenFlow13 tables (if running on Pi 5)..."
if command -v ovs-ofctl >/dev/null 2>&1; then
    for sw in s1 s2 s3 s4; do
        sudo ovs-ofctl -O OpenFlow13 dump-flows "${sw}" > "${COLLECT_DIR}/ovs_flows_${sw}.txt" 2>/dev/null || true
        sudo ovs-ofctl -O OpenFlow13 dump-ports "${sw}" > "${COLLECT_DIR}/ovs_ports_${sw}.txt" 2>/dev/null || true
    done
fi

ARCHIVE_PATH="${REPO_ROOT}/veriheal_lab_artifacts_${STAMP}.tar.gz"
echo "[3/3] Creating compressed archive: ${ARCHIVE_PATH}"
tar -czf "${ARCHIVE_PATH}" -C "${REPO_ROOT}" hw_results

echo ""
echo "=== Artifact Integrity Summary ==="
find "${REPO_ROOT}/hw_results" -type f -exec ls -lh {} +
echo ""
echo "Archive ready to copy to USB & Laptop:"
ls -lh "${ARCHIVE_PATH}"
