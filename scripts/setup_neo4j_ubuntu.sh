#!/usr/bin/env bash
# Install Neo4j Community Edition on an Ubuntu VM.
#
# Run ON THE VM (after `ssh you@your-vm`):
#     bash setup_neo4j_ubuntu.sh 'choose-a-strong-password'
#
# Neo4j will listen only on localhost; reach it from your laptop through an SSH tunnel
# (see README) rather than opening ports to the internet.
set -euo pipefail

PASSWORD="${1:?Usage: bash setup_neo4j_ubuntu.sh '<neo4j password>'}"

echo "==> Installing Java 21 and prerequisites"
sudo apt-get update -y
sudo apt-get install -y openjdk-21-jre-headless wget gnupg ca-certificates

echo "==> Adding the official Neo4j apt repository"
sudo mkdir -p /etc/apt/keyrings
wget -qO- https://debian.neo4j.com/neotechnology.gpg.key | sudo gpg --dearmor --yes -o /etc/apt/keyrings/neotechnology.gpg
echo "deb [signed-by=/etc/apt/keyrings/neotechnology.gpg] https://debian.neo4j.com stable latest" \
  | sudo tee /etc/apt/sources.list.d/neo4j.list > /dev/null

echo "==> Installing Neo4j"
sudo apt-get update -y
sudo apt-get install -y neo4j

echo "==> Setting the initial password"
sudo neo4j-admin dbms set-initial-password "$PASSWORD"

echo "==> Starting Neo4j and enabling it on boot"
sudo systemctl enable --now neo4j

echo "==> Waiting for Neo4j to come up"
for _ in $(seq 1 30); do
  if curl -s http://localhost:7474 > /dev/null; then
    echo "Neo4j is running (bolt://localhost:7687, browser http://localhost:7474)"
    exit 0
  fi
  sleep 2
done
echo "Neo4j did not respond yet; check: sudo systemctl status neo4j" >&2
exit 1
