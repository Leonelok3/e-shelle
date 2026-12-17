#!/usr/bin/env bash
# Optional manual transfer. No default destination and no scheduled execution.
set -Eeuo pipefail
[[ $EUID == 0 && ${1:-} == --approved-transfer ]] || exit 2
[[ -s /etc/eshelle/backup-ssh.conf && -s /etc/eshelle/backup-known-hosts ]] || exit 3
archives=(/var/backups/eshelle-daily/database-????????T??????Z.gcm)
archive=${archives[-1]}
[[ -f $archive && ! -L $archive ]]
exec scp -B -F /etc/eshelle/backup-ssh.conf -o StrictHostKeyChecking=yes \
    -o UserKnownHostsFile=/etc/eshelle/backup-known-hosts "$archive" eshelle-vault:incoming/
