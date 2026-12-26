# VeriHeal-SDN Stage 3 Hardware Lab Playbook

Quick-reference guide for running Stage 3 hardware experiments on the **NVIDIA Jetson Orin Nano** + **Raspberry Pi 5** + **Laptop** testbed under limited lab time.

---

## 1. Network IP Plan (Plug All 3 Into the Same Lab Ethernet Switch)

| Device | Role | Recommended Static IP | Open Ports |
| :--- | :--- | :--- | :--- |
| **Laptop** | SSH Orchestrator / Wireshark | `192.168.10.10/24` | — |
| **NVIDIA Jetson Orin Nano** | Ollama LLM + Ryu Controller | `192.168.10.20/24` | `6653` (OpenFlow), `8080` (REST), `11434` (Ollama) |
| **Raspberry Pi 5** | Open vSwitch + Mininet + `tc-netem` + `iperf3` | `192.168.10.30/24` | — |

---

## 2. Exact Commands to Run in the Lab (Step-by-Step)

### Step A — Copy Offline Bundle from USB to Jetson & Pi 5 (5 min)
```bash
# From your Laptop:
scp offline_usb_bundle/veriheal_sdn_project.tar.gz jetson@192.168.10.20:~/
scp offline_usb_bundle/veriheal_sdn_project.tar.gz pi@192.168.10.30:~/
# If using offline GGUF models, also copy models + ollama tarball to Jetson:
scp -r offline_usb_bundle jetson@192.168.10.20:~/VeriHeal-SDN/
```

### Step B — Start Jetson Orin Nano Controller & Live Ollama (10 min)
```bash
ssh jetson@192.168.10.20
mkdir -p ~/VeriHeal-SDN && tar -xzf ~/veriheal_sdn_project.tar.gz -C ~/VeriHeal-SDN
cd ~/VeriHeal-SDN
tmux new -s controller
bash lab_kit/01_setup_jetson.sh --model qwen2.5-coder:7b --headless
```

### Step C — Start Raspberry Pi 5 OVS / Mininet Data Plane (5 min)
```bash
ssh pi@192.168.10.30
mkdir -p ~/VeriHeal-SDN && tar -xzf ~/veriheal_sdn_project.tar.gz -C ~/VeriHeal-SDN
cd ~/VeriHeal-SDN
tmux new -s dataplane
sudo bash lab_kit/02_setup_pi5.sh --controller-ip 192.168.10.20
```

### Step D — 15-Second Smoke Test (From Laptop)
```bash
python3 lab_kit/03_preflight_check.py --controller-url http://192.168.10.20:8080
```

### Step E — Run Stage 3 Hardware Benchmarks (Checkpointed After Every Trial!)
1. **Experiment E2 (Real `tc-netem` + `iperf3` Brownout Recovery — run in a 2nd terminal on Pi 5):**
   ```bash
   sudo python3 lab_kit/run_hw_e2.py --controller-url http://192.168.10.20:8080 --trials 5 --duration 30
   ```
2. **Experiment E1 (Live Jetson Ollama Intent Translation — run from Laptop or Jetson):**
   ```bash
   python3 lab_kit/run_hw_e1.py --controller-url http://192.168.10.20:8080 --models qwen2.5-coder:7b,llama3.1:8b --trials 5
   ```
3. **Experiment E3 (Jetson ARM64 Verifier Scalability + `tegrastats` Power/RAM — run on Jetson):**
   ```bash
   python3 lab_kit/run_hw_e3.py --trials 30
   ```

### Step F — Collect & Verify All Lab Artifacts Before Leaving (Last 5 min)
```bash
# Run on Pi 5 AND on Jetson:
bash lab_kit/99_collect_lab_artifacts.sh http://192.168.10.20:8080
# Copy the generated veriheal_lab_artifacts_*.tar.gz back to your Laptop AND USB drive!
```
