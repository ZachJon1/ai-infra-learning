#!/bin/bash
# Day 73 updated educational example — Amazon Linux 2023 first-boot user data.
# Runs a loopback-only Python health server as a dedicated unprivileged user.
# This file is an IMPROVED example; the original transcript used User=nobody.
set -euo pipefail

useradd --system --home-dir /opt/ai-infra --shell /sbin/nologin aihealth 2>/dev/null || true
install -d -m 0755 -o aihealth -g aihealth /opt/ai-infra
printf '{"status":"ok","service":"day73"}\n' > /opt/ai-infra/health.json
chmod 0644 /opt/ai-infra/health.json
cat > /etc/systemd/system/day73-health.service <<'UNIT'
[Unit]
Description=Day 73 loopback health service
After=network.target

[Service]
Type=simple
User=aihealth
Group=aihealth
ExecStart=/usr/bin/python3 -m http.server 8080 --bind 127.0.0.1 --directory /opt/ai-infra
Restart=on-failure
RestartSec=2s
NoNewPrivileges=true
ProtectHome=true
ProtectSystem=strict
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now day73-health.service
