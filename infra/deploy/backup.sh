#!/bin/bash
# Back up the database to /opt/zds/backups, keeping 14 days. Cron runs it nightly,
# and deploy.sh runs it before every deploy. Restore, with the api and worker stopped:
#   gunzip -c FILE | docker exec -i zds-db-1 psql -U zds -d zds
set -euo pipefail
umask 077
file="/opt/zds/backups/zds-$(date +%Y%m%d-%H%M%S).sql.gz"
docker exec zds-db-1 pg_dump -U zds --clean --if-exists zds | gzip > "$file.part"
mv "$file.part" "$file"
find /opt/zds/backups -name 'zds-*.sql.gz' -mtime +14 -delete
