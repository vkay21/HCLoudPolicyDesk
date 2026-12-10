#!/usr/bin/env bash
# One-shot demo preparation for HCloudPolicyDesk (macOS).
#
#   Part 1  Local Ollama: install, pull models, run app checks + evaluation on llama3.2:1b
#   Part 2  AWS: key pair, S3 + security group + EC2 (infra/aws_setup.sh), wait for models
#   Part 3  Verify the EC2 model call, point the app at EC2, evaluate against EC2
#
# Every output is saved in docs/evidence/ so you can screenshot it and paste numbers into the report.
#
# Usage (from the project folder, with the virtual environment active):
#   ./scripts/prepare_demo.sh            # everything
#   ./scripts/prepare_demo.sh local      # Part 1 only
#   ./scripts/prepare_demo.sh aws        # Parts 2 and 3 only
set -euo pipefail

PART="${1:-all}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EVID="$ROOT/docs/evidence"
mkdir -p "$EVID"
cd "$ROOT"

say()  { printf "\n\033[1;34m==> %s\033[0m\n" "$*"; }
ok()   { printf "\033[1;32m    ✓ %s\033[0m\n" "$*"; }
die()  { printf "\033[1;31m    ✗ %s\033[0m\n" "$*"; exit 1; }

say "Checking prerequisites"
[ -n "${VIRTUAL_ENV:-}" ] || die "Activate the environment first:  source .venv/bin/activate"
command -v hcloudpolicydesk >/dev/null || die "Package not installed. Run:  pip install -e \".[aws,dev]\""
ok "Python environment: $VIRTUAL_ENV"

# --------------------------------------------------------------------------------------------- Part 1
if [ "$PART" = "all" ] || [ "$PART" = "local" ]; then
  say "Part 1 - Ollama on this Mac"
  if ! command -v ollama >/dev/null; then
    command -v brew >/dev/null || die "Homebrew missing. Install Ollama from https://ollama.com/download then re-run."
    brew install ollama
  fi
  ok "Ollama installed: $(ollama --version 2>/dev/null | head -1)"

  if ! curl -sf http://localhost:11434/api/tags >/dev/null; then
    (brew services start ollama >/dev/null 2>&1) || (nohup ollama serve >/tmp/ollama.log 2>&1 &)
    for i in $(seq 1 30); do curl -sf http://localhost:11434/api/tags >/dev/null && break; sleep 1; done
  fi
  curl -sf http://localhost:11434/api/tags >/dev/null || die "Ollama did not start. Try running 'ollama serve' in another window."
  ok "Ollama is running on http://localhost:11434"

  say "Pulling models (first time: ~1.6 GB, a few minutes)"
  ollama pull llama3.2:1b
  ollama pull nomic-embed-text

  export HCLOUDPOLICYDESK_BACKEND=ollama HCLOUDPOLICYDESK_OLLAMA_BASE_URL=http://localhost:11434
  say "Health check"
  hcloudpolicydesk health | tee "$EVID/local_health.json"
  say "Building the knowledge base with nomic-embed-text"
  hcloudpolicydesk ingest | tee "$EVID/local_ingest.json"

  say "Running the five demo scenarios on llama3.2:1b"
  {
    for q in "How many vacation days do I get after two years?" \
             "Can I claim a 420 dollar hotel for a two-day trip?" \
             "I cannot log in to the VPN from home." \
             "I have a question about my trip next month." \
             "Can you approve my 9,000 dollar purchase of new servers?"; do
      echo "### $q"
      python - "$q" <<'PY'
import json, sys, time
from hcloudpolicydesk.service import HCloudPolicyDesk
o = HCloudPolicyDesk().submit(sys.argv[1])
r = o.report or {}
print(json.dumps({"status": o.status, "department": o.state.get("category"),
                  "routing_rule": (o.state.get("routing") or {}).get("rule"),
                  "question": o.question, "summary": r.get("summary"),
                  "recommendation": r.get("recommendation"),
                  "references": r.get("policy_references"),
                  "notes": [b for b in r.get("breakdown", []) if "Grounding" in b or "unavailable" in b],
                  "seconds": round(o.elapsed_s, 1)}, indent=2))
PY
    done
  } 2>&1 | tee "$EVID/local_scenarios.txt"

  say "Evaluation on llama3.2:1b (local) - this takes several minutes on CPU"
  hcloudpolicydesk eval --dataset test_set    | tee "$EVID/local_eval_test_set.json"
  hcloudpolicydesk eval --dataset holdout_set | tee "$EVID/local_eval_holdout_set.json"
  cp data/eval/results/*_ollama.md "$EVID/" 2>/dev/null || true
  ok "Part 1 done. Results: docs/evidence/"
fi

# --------------------------------------------------------------------------------------------- Part 2
if [ "$PART" = "all" ] || [ "$PART" = "aws" ]; then
  say "Part 2 - AWS"
  command -v aws >/dev/null || { command -v brew >/dev/null && brew install awscli; }
  command -v aws >/dev/null || die "AWS CLI missing: https://aws.amazon.com/cli/"
  aws sts get-caller-identity >/dev/null 2>&1 || die "AWS CLI not signed in. Run 'aws configure' (access key, secret, region ca-central-1)."
  ok "AWS account: $(aws sts get-caller-identity --query Account --output text)"

  export AWS_REGION="${AWS_REGION:-$(aws configure get region || echo ca-central-1)}"
  export KEY_NAME="${KEY_NAME:-hcloudpolicydesk-key}"
  if ! aws ec2 describe-key-pairs --region "$AWS_REGION" --key-names "$KEY_NAME" >/dev/null 2>&1; then
    mkdir -p ~/.ssh
    aws ec2 create-key-pair --region "$AWS_REGION" --key-name "$KEY_NAME" \
      --query KeyMaterial --output text > ~/.ssh/"$KEY_NAME".pem
    chmod 400 ~/.ssh/"$KEY_NAME".pem
    ok "Created key pair $KEY_NAME (saved to ~/.ssh/$KEY_NAME.pem)"
  fi

  if aws ec2 describe-security-groups --region "$AWS_REGION" --group-names hcloudpolicydesk-ollama-sg >/dev/null 2>&1; then
    die "AWS resources already exist (security group hcloudpolicydesk-ollama-sg). Skip to Part 3 with:  EC2_IP=<ip> ./scripts/prepare_demo.sh verify"
  fi
  ./infra/aws_setup.sh 2>&1 | tee "$EVID/aws_setup.txt"
  EC2_IP="$(grep -Eo 'Public IP: +[0-9.]+' "$EVID/aws_setup.txt" | awk '{print $3}')"
  BUCKET_URI="$(grep -Eo 's3://hcloud-policies-[0-9]+/policies/' "$EVID/aws_setup.txt" | head -1)"
  [ -n "$EC2_IP" ] || die "Could not read the EC2 IP from the setup output."
  export EC2_IP BUCKET_URI
fi

# --------------------------------------------------------------------------------------------- Part 3
if [ "$PART" = "all" ] || [ "$PART" = "aws" ] || [ "$PART" = "verify" ]; then
  [ -n "${EC2_IP:-}" ] || die "Set EC2_IP, e.g.  EC2_IP=3.96.12.34 ./scripts/prepare_demo.sh verify"
  URL="http://$EC2_IP:11434"
  say "Part 3 - Waiting for the EC2 instance to finish downloading models (up to 15 min)"
  for i in $(seq 1 90); do
    if curl -sf -m 5 "$URL/api/tags" | grep -q nomic-embed-text; then break; fi
    printf "."; sleep 10
  done; echo
  curl -sf -m 5 "$URL/api/tags" | grep -q nomic-embed-text || die "Models not ready at $URL yet. Re-run later:  EC2_IP=$EC2_IP ./scripts/prepare_demo.sh verify"
  ok "EC2 Ollama ready at $URL"

  say "Model call from this Mac to EC2 (screenshot this window)"
  ./infra/verify_ollama.sh "$URL" 2>&1 | tee "$EVID/ec2_model_call.txt"

  say "Pointing the app at EC2 (.env)"
  [ -f .env ] && cp .env ".env.backup.$(date +%s)"
  {
    echo "HCLOUDPOLICYDESK_BACKEND=ollama"
    echo "HCLOUDPOLICYDESK_OLLAMA_BASE_URL=$URL"
    echo "HCLOUDPOLICYDESK_GENERATION_MODEL=llama3.2:1b"
    echo "HCLOUDPOLICYDESK_EMBEDDING_MODEL=nomic-embed-text"
    [ -n "${BUCKET_URI:-}" ] && echo "HCLOUDPOLICYDESK_POLICIES_S3_URI=$BUCKET_URI"
  } > .env
  unset HCLOUDPOLICYDESK_BACKEND HCLOUDPOLICYDESK_OLLAMA_BASE_URL
  hcloudpolicydesk health | tee "$EVID/ec2_health.json"
  hcloudpolicydesk ingest | tee "$EVID/ec2_ingest.json"

  say "Evaluation against EC2 (these are the numbers for the technical report)"
  hcloudpolicydesk eval --dataset test_set    | tee "$EVID/ec2_eval_test_set.json"
  hcloudpolicydesk eval --dataset holdout_set | tee "$EVID/ec2_eval_holdout_set.json"
  mkdir -p "$EVID/ec2" && cp data/eval/results/*_ollama.* "$EVID/ec2/" 2>/dev/null || true

  cat <<EOF

==========================================================================
 All done. Evidence saved in docs/evidence/.

 Still to screenshot in the AWS console (EC2 → Instances / Security Groups):
   1. Instance "hcloudpolicydesk-ollama" running (t3.large)
   2. Security group inbound rules: 22 and 11434 from your IP only
   3. This terminal showing ec2_model_call.txt output

 Start the app against EC2:   streamlit run app/streamlit_app.py
 Stop EC2 when finished:      aws ec2 stop-instances --instance-ids <id from aws_setup.txt>
==========================================================================
EOF
fi
