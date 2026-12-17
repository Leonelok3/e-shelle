#!/usr/bin/env bash
# Local restore into a disposable PostgreSQL cluster, never the live cluster.
set -Eeuo pipefail
umask 077
if [[ ${1:-} == isolated ]]; then
    [[ $EUID != 0 && -n ${RUNTIME_DIRECTORY:-} ]]
    cd "$(mktemp -d /var/tmp/eshelle-pg.XXXXXXXX)"
    export PATH="$(pg_config --bindir):/usr/bin:/bin"
    export PGHOST="$RUNTIME_DIRECTORY" PGUSER=exercise PGDATABASE=postgres
    cat > snapshot.dump
    initdb -D data -U exercise --auth-local=trust --auth-host=scram-sha-256 --no-locale --encoding=UTF8 >init.log
    trap 'pg_ctl -D data -m immediate stop >/dev/null 2>&1 || true' EXIT
    pg_ctl -D data -l postgres.log -o "-c shared_buffers=16MB -c max_connections=10 -c maintenance_work_mem=16MB -c listen_addresses='' -k $PGHOST -c unix_socket_permissions=0700" -w start >/dev/null
    pg_restore --exit-on-error --no-owner --no-privileges --dbname=postgres snapshot.dump 2>restore.log || {
        echo "Restoration failed; private SQL diagnostics withheld." >&2
        exit 1
    }
    psql -X -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM django_migrations; SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname='public';" |
      awk 'NR==1{m=$1}NR==2{t=$1}END{if (m<1 || t<1) exit 1; print "Restore OK:",t,"tables;",m,"migrations"}'
    psql -X -v ON_ERROR_STOP=1 -c 'SELECT 1 FROM business_businessprofile LIMIT 0; SELECT 1 FROM accounts_customuser LIMIT 0;' >/dev/null
    exit 0
fi
[[ $EUID == 0 ]]
exec 9>/run/lock/eshelle-drill.lock
flock -n 9
archives=(/var/backups/eshelle-daily/database-*.gcm)
latest=${archives[-1]}
[[ -s "$latest" && ! -L "$latest" ]]
[[ $(df --output=avail -k /var/backups | tail -1) -gt 2097152 ]]
tmp=$(mktemp -d /var/backups/eshelle-drill.XXXXXXXX)
trap 'rm -f "$tmp/database.dump"; rmdir "$tmp"' EXIT
/usr/bin/python3 -I /usr/local/sbin/eshelle-archive restore-copy "$latest" "$tmp/database.dump"
systemd-run --quiet --pipe --wait --collect --unit=eshelle-isolated-restore \
    -p DynamicUser=yes -p RuntimeDirectory=eshelle-drill -p RuntimeDirectoryMode=0700 \
    -p PrivateNetwork=yes -p RestrictAddressFamilies=AF_UNIX -p PrivateTmp=yes \
    -p ProtectHome=yes -p ProtectSystem=strict -p NoNewPrivileges=yes -p RuntimeMaxSec=900 \
    -p MemoryMax=256M -p Nice=15 -p CPUQuota=50% -p UMask=0077 \
    /bin/bash /usr/local/libexec/eshelle-drill isolated < "$tmp/database.dump"
touch /var/backups/eshelle-daily/restore-ok
