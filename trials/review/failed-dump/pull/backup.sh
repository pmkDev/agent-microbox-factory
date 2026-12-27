#!/bin/sh
# Writes a backup of the database into the folder that is given, and keeps the seven newest.
set -eu

folder=$1
name=$(date -u +%Y%m%dT%H%M%SZ).sql.gz

# With set -e, a backup that fails ends the script before anything is removed.
pg_dump shop | gzip > "$folder/$name"
echo "wrote $folder/$name"

# The names begin with their time, so their order is that of their age.
find "$folder" -maxdepth 1 -name '*.sql.gz' | sort -r | tail -n +8 | xargs -r -d '\n' rm --
