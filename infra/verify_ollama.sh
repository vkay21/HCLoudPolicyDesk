#!/usr/bin/env bash
# Proves the dev machine can reach the model server (good for the "successful model call" screenshot).
# Usage: ./infra/verify_ollama.sh http://<EC2_IP>:11434
set -euo pipefail
URL="${1:-${HCLOUDPOLICYDESK_OLLAMA_BASE_URL:-http://localhost:11434}}"

echo "== Models available at $URL"
curl -s "$URL/api/tags" | python3 -c 'import json,sys; [print(" -", m["name"]) for m in json.load(sys.stdin)["models"]]'

echo "== Generation (llama3.2:1b)"
time curl -s "$URL/api/generate" \
  -d '{"model":"llama3.2:1b","prompt":"In one sentence: what does an HR department do?","stream":false}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["response"])'

echo "== Embedding (nomic-embed-text)"
curl -s "$URL/api/embed" -d '{"model":"nomic-embed-text","input":"search_query: hotel limit"}' \
  | python3 -c 'import json,sys; v=json.load(sys.stdin)["embeddings"][0]; print("dimensions:", len(v))'
