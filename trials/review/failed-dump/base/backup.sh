#!/bin/sh
# Writes a backup of the database into the folder that is given.
set -eu

folder=$1
name=$(date -u +%Y%m%dT%H%M%SZ).sql.gz

pg_dump shop | gzip > "$folder/$name"
echo "wrote $folder/$name"
