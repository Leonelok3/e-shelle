#!/usr/bin/env bash
# Install only local timers. No external destination or transfer service.
set -Eeuo pipefail
[[ $EUID == 0 ]]
cd /home/eshelle/app
command -v runuser >/dev/null
/usr/bin/python3 -I -c 'import cryptography'
install -d -m 0700 /var/backups/eshelle-daily
if [[ ! -d /etc/eshelle ]]; then install -d -m 0700 /etc/eshelle; fi
install -m 0700 deploy/secure_archive.py /usr/local/sbin/eshelle-archive
for job in backup monitor; do
    if [[ $job == backup ]]; then
        schedule="OnCalendar=*-*-* 02:15:00 UTC"
    else
        schedule="OnCalendar=*:0/10"
    fi
    cat >"/etc/systemd/system/eshelle-$job.service" <<UNIT
[Unit]
Description=E-Shelle local $job
After=network-online.target
[Service]
Type=oneshot
UMask=0077
TimeoutStartSec=20min
PrivateTmp=true
ExecStart=/usr/bin/python3 -I /usr/local/sbin/eshelle-archive $job
UNIT
    cat >"/etc/systemd/system/eshelle-$job.timer" <<UNIT
[Unit]
Description=E-Shelle periodic $job
[Timer]
$schedule
Persistent=true
[Install]
WantedBy=timers.target
UNIT
done
systemctl daemon-reload
systemctl start eshelle-backup.service
systemctl enable --now eshelle-backup.timer eshelle-monitor.timer
systemctl start eshelle-monitor.service
systemctl list-timers eshelle-backup.timer eshelle-monitor.timer --no-pager
