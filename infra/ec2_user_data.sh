#!/bin/bash
# EC2 user-data for the Ollama model server (Ubuntu Server 24.04, t3.large, 40-50 GB gp3).
# Installs Ollama, makes it listen on the network, and pulls the two models.
set -euxo pipefail

apt-get update -y
apt-get install -y curl

curl -fsSL https://ollama.com/install.sh | sh

# By default Ollama only listens on 127.0.0.1. Listen on all interfaces; access is restricted by the
# security group (port 11434 open ONLY to the developer / app server IP - Ollama has no authentication).
mkdir -p /etc/systemd/system/ollama.service.d
cat > /etc/systemd/system/ollama.service.d/override.conf <<'EOF'
[Service]
Environment="OLLAMA_HOST=0.0.0.0"
Environment="OLLAMA_KEEP_ALIVE=30m"
Environment="OLLAMA_NUM_PARALLEL=2"
EOF
systemctl daemon-reload
systemctl enable ollama
systemctl restart ollama

# Wait for the API, then pull models
for i in $(seq 1 30); do curl -sf http://localhost:11434/api/tags && break; sleep 2; done
sudo -u ollama ollama pull llama3.2:1b || ollama pull llama3.2:1b
sudo -u ollama ollama pull nomic-embed-text || ollama pull nomic-embed-text

# Warm-up call so the first user request is not slow
curl -s http://localhost:11434/api/generate -d '{"model":"llama3.2:1b","prompt":"ready?","stream":false}' > /var/log/ollama-warmup.json
