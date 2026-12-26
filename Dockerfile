# Multi-arch (linux/arm64 for Jetson Orin Nano & linux/amd64 for Laptop)
# Pins Python 3.9 + setuptools<67.6.0 + eventlet==0.30.2 so ryu==4.34 runs cleanly.
FROM python:3.9-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OLLAMA_HOST=http://127.0.0.1:11434 \
    OLLAMA_MODEL=qwen2.5-coder:7b \
    OLLAMA_TIMEOUT_S=30.0 \
    VERIHEAL_MODE=P

WORKDIR /app

RUN pip install --no-cache-dir "pip<24.1" "setuptools<67.6.0" "wheel<0.40.0" && \
    pip install --no-cache-dir \
        "eventlet==0.30.2" \
        "dnspython==1.16.0" \
        "ryu==4.34" \
        "networkx==3.1" \
        "requests==2.31.0" \
        "pytest==7.4.0"

COPY . /app

EXPOSE 6653 8080

CMD ["ryu-manager", "--observe-links", "--ofp-tcp-listen-port", "6653", "--wsapi-port", "8080", "veriheal/controller.py"]
