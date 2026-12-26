#!/usr/bin/env bash
mkdir -p ~/VeriHeal-SDN/hw_results
cd ~/VeriHeal-SDN
killall -9 ryu-manager 2>/dev/null || true
killall -9 tegrastats 2>/dev/null || true
nohup tegrastats --interval 500 > ~/VeriHeal-SDN/hw_results/jetson_tegrastats_e2.log 2>&1 < /dev/null &
nohup ~/.local/bin/ryu-manager --observe-links --ofp-tcp-listen-port 6653 --wsapi-host 0.0.0.0 --wsapi-port 8080 controller.py > ~/VeriHeal-SDN/hw_results/ryu_controller_e2.log 2>&1 < /dev/null &
sleep 3
tail -n 10 ~/VeriHeal-SDN/hw_results/ryu_controller_e2.log
