#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]]
cd /home/eshelle/app
install -D -m 0755 deploy/restore_drill.sh /usr/local/libexec/eshelle-drill
cat >/etc/systemd/system/eshelle-drill.service <<'UNIT'
[Unit]
Description=E-Shelle isolated local PostgreSQL recovery test
After=eshelle-backup.service
[Service]
Type=oneshot
TimeoutStartSec=20min
ExecStart=/usr/local/libexec/eshelle-drill
UNIT
cat >/etc/systemd/system/eshelle-drill.timer <<'UNIT'
[Unit]
Description=Weekly E-Shelle recovery test
[Timer]
OnCalendar=Sun *-*-* 03:30:00 UTC
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl start eshelle-drill.service
systemctl enable --now eshelle-drill.timer
install -m 0700 deploy/secure_archive.py /usr/local/sbin/eshelle-archive
systemctl start eshelle-monitor.service
