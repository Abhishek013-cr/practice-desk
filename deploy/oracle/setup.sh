#!/usr/bin/env bash
# One-time setup + (re)deploy on an Ubuntu VM (Oracle Cloud Always Free Ampere A1 recommended:
# 2 OCPU / 12 GB). Run as the default `ubuntu` user:
#   bash setup.sh                       # first run installs Docker, clones the repo, deploys
#   bash setup.sh                       # later runs pull the latest commit and redeploy
# Needs ~/practice-desk/deploy/oracle/.env containing one line: DATABASE_URL=postgresql+psycopg://...
set -euo pipefail
REPO_URL="${REPO_URL:-https://github.com/Abhishek013-cr/practice-desk.git}"
DIR="$HOME/practice-desk"

if ! command -v docker >/dev/null; then
  echo "== installing Docker"
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi

echo "== opening ports 80/443 in the VM firewall (Oracle Ubuntu images reject them by default)"
for p in 80 443; do
  sudo iptables -C INPUT -p tcp --dport "$p" -j ACCEPT 2>/dev/null || sudo iptables -I INPUT 1 -p tcp --dport "$p" -j ACCEPT
done
if command -v netfilter-persistent >/dev/null; then sudo netfilter-persistent save >/dev/null; fi

echo "== fetching the code"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else   # the folder may already hold deploy/oracle/.env (copied first), so clone in place
  mkdir -p "$DIR"
  git -C "$DIR" init -q
  git -C "$DIR" remote add origin "$REPO_URL"
  git -C "$DIR" fetch -q --depth 1 origin main
  git -C "$DIR" checkout -q -f -B main FETCH_HEAD
  git -C "$DIR" branch -q --set-upstream-to=origin/main main
fi
cd "$DIR/deploy/oracle"
[ -f .env ] || { echo "missing $DIR/deploy/oracle/.env (DATABASE_URL=...)"; exit 1; }

IP="$(curl -fsS https://api.ipify.org)"
export DOMAIN="${DOMAIN:-${IP//./-}.sslip.io}"
echo "DOMAIN=$DOMAIN" > domain.env

echo "== building and starting (first build takes ~10-15 min: Python packages + OCR/embedding models)"
sudo DOMAIN="$DOMAIN" docker compose up -d --build

echo "== waiting for https://$DOMAIN/api/health"
for i in $(seq 1 90); do
  if curl -fsS -m 10 "https://$DOMAIN/api/health" 2>/dev/null; then echo; echo "LIVE: https://$DOMAIN"; exit 0; fi
  sleep 10
done
echo "not healthy yet; check: sudo docker compose -f $DIR/deploy/oracle/docker-compose.yml logs --tail 50"
exit 1
