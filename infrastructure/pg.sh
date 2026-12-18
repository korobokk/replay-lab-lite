set -eu
if [ "$MODE" = "replica" ] && [ ! -s "$PGDATA/PG_VERSION" ]; then
  export PGPASSWORD="$POSTGRES_PASSWORD"
  until pg_isready -h pg -U postgres; do sleep 2; done
  pg_basebackup -h pg -U postgres -D "$PGDATA" -R -X stream -c fast
fi
exec docker-entrypoint.sh postgres -c wal_level=replica -c wal_keep_size=128MB -c shared_buffers=64MB
