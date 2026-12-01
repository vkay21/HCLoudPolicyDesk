#!/usr/bin/env bash
# One-shot AWS provisioning with the AWS CLI:
#   - S3 bucket for the policy PDFs (private, encrypted, versioned) + upload
#   - security group: SSH (22) and Ollama (11434) from YOUR IP only
#   - Ubuntu 24.04 t3.large EC2 instance (50 GB gp3) running ec2_user_data.sh
#
# Usage:  KEY_NAME=my-keypair ./infra/aws_setup.sh
# Requires: aws CLI v2 configured (aws configure), an existing EC2 key pair.
set -euo pipefail

REGION="${AWS_REGION:-ca-central-1}"
KEY_NAME="${KEY_NAME:?Set KEY_NAME to an existing EC2 key pair name}"
INSTANCE_TYPE="${INSTANCE_TYPE:-t3.large}"
SUFFIX="${SUFFIX:-$(date +%s)}"
BUCKET="hcloud-policies-${SUFFIX}"
SG_NAME="hcloudpolicydesk-ollama-sg"
HERE="$(cd "$(dirname "$0")" && pwd)"
MY_IP="$(curl -s https://checkip.amazonaws.com)/32"

echo ">> Region $REGION, your IP $MY_IP"

# ---------- S3: policy documents ----------
if [ "$REGION" = "us-east-1" ]; then
  aws s3api create-bucket --bucket "$BUCKET" --region "$REGION"
else
  aws s3api create-bucket --bucket "$BUCKET" --region "$REGION" \
    --create-bucket-configuration LocationConstraint="$REGION"
fi
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled
aws s3 cp "$HERE/../data/policies/" "s3://$BUCKET/policies/" --recursive --exclude "*" --include "*.pdf"
echo ">> Policies uploaded to s3://$BUCKET/policies/"

# ---------- Security group ----------
VPC_ID=$(aws ec2 describe-vpcs --region "$REGION" --filters Name=isDefault,Values=true \
  --query 'Vpcs[0].VpcId' --output text)
SG_ID=$(aws ec2 create-security-group --region "$REGION" --group-name "$SG_NAME" \
  --description "HCloudPolicyDesk Ollama server: SSH + Ollama from developer IP only" --vpc-id "$VPC_ID" \
  --query GroupId --output text)
aws ec2 authorize-security-group-ingress --region "$REGION" --group-id "$SG_ID" \
  --ip-permissions "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=$MY_IP,Description=SSH-dev}]" \
                   "IpProtocol=tcp,FromPort=11434,ToPort=11434,IpRanges=[{CidrIp=$MY_IP,Description=Ollama-dev-only}]"
echo ">> Security group $SG_ID (22 and 11434 from $MY_IP only - never 0.0.0.0/0)"

# ---------- EC2 ----------
AMI_ID=$(aws ssm get-parameter --region "$REGION" \
  --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
  --query Parameter.Value --output text)
INSTANCE_ID=$(aws ec2 run-instances --region "$REGION" --image-id "$AMI_ID" --instance-type "$INSTANCE_TYPE" \
  --key-name "$KEY_NAME" --security-group-ids "$SG_ID" \
  --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=50,VolumeType=gp3,Encrypted=true}' \
  --metadata-options HttpTokens=required \
  --user-data "file://$HERE/ec2_user_data.sh" \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=hcloudpolicydesk-ollama},{Key=Project,Value=HCloudPolicyDesk}]' \
  --query 'Instances[0].InstanceId' --output text)
aws ec2 wait instance-running --region "$REGION" --instance-ids "$INSTANCE_ID"
PUBLIC_IP=$(aws ec2 describe-instances --region "$REGION" --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)

cat <<EOF

==========================================================================
 Instance:  $INSTANCE_ID   ($INSTANCE_TYPE, $REGION)
 Public IP: $PUBLIC_IP
 Bucket:    s3://$BUCKET/policies/

 Model download takes ~3-5 minutes after boot. Then, from this machine:
   curl http://$PUBLIC_IP:11434/api/tags

 Put this in .env:
   HCLOUDPOLICYDESK_OLLAMA_BASE_URL=http://$PUBLIC_IP:11434
   HCLOUDPOLICYDESK_POLICIES_S3_URI=s3://$BUCKET/policies/

 Stop the instance when not in use (you pay for running hours):
   aws ec2 stop-instances --region $REGION --instance-ids $INSTANCE_ID
==========================================================================
EOF
