#!/bin/bash
# EC2 user data for the HCloudPolicyDesk model server (Ubuntu Server 24.04, t3.large, 50 GB gp3).
# Installs Ollama, makes it reachable on port 11434, and downloads the two models.
# This is the exact script used for the deployment shown in docs/screenshots/aws/.
set -eux
export HOME=/root

apt-get update -y
apt-get install -y curl

curl -fsSL https://ollama.com/install.sh | sh

# Ollama listens only on 127.0.0.1 by default. Listen on all interfaces; the security group
# restricts port 11434 to your IP only (Ollama has no password).
mkdir -p /etc/systemd/system/ollama.service.d
cat > /etc/systemd/system/ollama.service.d/override.conf <<'CONF'
[Service]
Environment="OLLAMA_HOST=0.0.0.0"
Environment="OLLAMA_KEEP_ALIVE=30m"
CONF
systemctl daemon-reload
systemctl enable ollama
systemctl restart ollama

# Wait until the API answers
for i in $(seq 1 60); do curl -sf http://localhost:11434/api/tags && break; sleep 2; done

# Download the models through the API (the ollama CLI needs a HOME directory, which user data may not have)
curl -s http://localhost:11434/api/pull -d '{"model":"llama3.2:1b","stream":false}'
curl -s http://localhost:11434/api/pull -d '{"model":"nomic-embed-text","stream":false}'

# Warm-up call so the first real request is fast
curl -s http://localhost:11434/api/generate -d '{"model":"llama3.2:1b","prompt":"ready?","stream":false}' > /var/log/ollama-warmup.json
