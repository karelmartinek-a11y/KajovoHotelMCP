#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/infra/.env}"
COMPOSE_FILE_BASE="${COMPOSE_FILE_BASE:-$ROOT_DIR/infra/compose.prod.yml}"
COMPOSE_FILE_HOST="${COMPOSE_FILE_HOST:-$ROOT_DIR/infra/compose.prod.hotel-hcasc.yml}"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-kajovo-prod}"
DEPLOY_NETWORK="${DEPLOY_NETWORK:-deploy_hotelapp_net}"
LOG_FILE="${LOG_FILE:-/var/log/hotelapp/deploy.log}"
EXPECTED_BRANCH="${EXPECTED_BRANCH:-main}"
EXPECTED_TAG="${EXPECTED_TAG:-}"
ALLOW_DB_REINIT="${ALLOW_DB_REINIT:-0}"
VERIFY_SCRIPT="${VERIFY_SCRIPT:-$ROOT_DIR/infra/verify/verify-deploy.sh}"
RUN_VERIFY_SCRIPT="${RUN_VERIFY_SCRIPT:-1}"
RESET_DB_ON_DEPLOY="${RESET_DB_ON_DEPLOY:-false}"
SKIP_GIT_SYNC="${SKIP_GIT_SYNC:-true}"
DEPLOY_SOURCE_SHA="${DEPLOY_SOURCE_SHA:-}"
HOST_NGINX_TEMPLATE="${HOST_NGINX_TEMPLATE:-$ROOT_DIR/infra/reverse-proxy/production-host.conf}"
HOST_NGINX_SITE_PATH="${HOST_NGINX_SITE_PATH:-/etc/nginx/sites-available/hotel.hcasc.cz.conf}"
HOST_NGINX_ENABLED_PATH="${HOST_NGINX_ENABLED_PATH:-/etc/nginx/sites-enabled/hotel.hcasc.cz.conf}"
HOST_NGINX_SYNC_HELPER="${HOST_NGINX_SYNC_HELPER:-/usr/local/bin/kajovo-sync-hotel-nginx}"
HOTEL_DEPLOY_SCOPE="${HOTEL_DEPLOY_SCOPE:-full}"

require_cmd() {
  local name="$1"
  if ! command -v "$name" >/dev/null 2>&1; then
    echo "Chybi pozadovany command: $name" >&2
    exit 1
  fi
}

if [[ "$SKIP_GIT_SYNC" != true || "$EXPECTED_BRANCH" != main || -n "$EXPECTED_TAG" ||
      "${GITHUB_ACTIONS:-}" == true || ! "$DEPLOY_SOURCE_SHA" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Vyžadován je artefakt z main s úplným SHA přenesený přímo z vývojového počítače." >&2
  exit 1
fi

require_cmd docker
require_cmd curl
require_cmd tar
require_cmd mktemp

compose_cmd() {
  COMPOSE_PROJECT_NAME="$COMPOSE_PROJECT_NAME" \
    docker compose -f "$COMPOSE_FILE_BASE" -f "$COMPOSE_FILE_HOST" --env-file "$ENV_FILE" "$@"
}

docker_build_with_snapshot_retry() {
  local build_log
  local status
  build_log="$(mktemp)"

  set +e
  compose_cmd build --pull "$@" 2>&1 | tee "$build_log"
  status=${PIPESTATUS[0]}
  set -e

  if [[ "$status" -eq 0 ]]; then
    rm -f "$build_log"
    return 0
  fi

  if grep -Eq "failed to prepare extraction snapshot|parent snapshot .* does not exist" "$build_log"; then
    echo "Detekovan poskozeny Docker build cache snapshot -> provadim builder/image prune a opakuji build."
    docker builder prune -af || true
    docker image prune -af || true
    compose_cmd build --pull "$@"
    rm -f "$build_log"
    return 0
  fi

  rm -f "$build_log"
  return "$status"
}

wait_for_container_health() {
  local service="$1"
  local timeout_seconds="${2:-180}"
  local elapsed=0
  while [[ "$elapsed" -lt "$timeout_seconds" ]]; do
    local container_id
    container_id="$(compose_cmd ps -q "$service")"
    if [[ -n "$container_id" ]]; then
      local health
      health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$container_id" 2>/dev/null || true)"
      if [[ "$health" == "healthy" || "$health" == "running" ]]; then
        echo "$service healthy ($health)"
        return 0
      fi
      echo "Waiting for $service health, current=$health"
    fi
    sleep 5
    elapsed=$((elapsed + 5))
  done
  echo "Service $service did not become healthy in ${timeout_seconds}s" >&2
  return 1
}

prepare_api_media_volume() {
  echo "Pripravuji zapisovatelny /app/data volume pro API..."
  compose_cmd up -d api
  compose_cmd exec -T --user root api sh -lc '
    mkdir -p /app/data/media/issues /app/data/media/lost-found /app/data/media/reports /app/data/media/inventory
    chown -R appuser:appuser /app/data
  '
}

reconcile_runtime_schema() {
  local sql
  # Dorovname stary produkcni schema drift u SMTP tabulky i v pripade,
  # kdy byla databaze drive adoptovana pomoci `alembic stamp head`.
  sql="$(cat <<'SQL'
DO $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM information_schema.tables
    WHERE table_schema = 'public'
      AND table_name = 'portal_smtp_settings'
  ) THEN
    ALTER TABLE public.portal_smtp_settings
      ADD COLUMN IF NOT EXISTS last_tested_at TIMESTAMPTZ NULL,
      ADD COLUMN IF NOT EXISTS last_test_connected BOOLEAN NULL,
      ADD COLUMN IF NOT EXISTS last_test_send_attempted BOOLEAN NULL,
      ADD COLUMN IF NOT EXISTS last_test_success BOOLEAN NULL,
      ADD COLUMN IF NOT EXISTS last_test_recipient VARCHAR(255) NULL,
      ADD COLUMN IF NOT EXISTS last_test_error TEXT NULL;
  END IF;

  IF EXISTS (
    SELECT 1
    FROM information_schema.tables
    WHERE table_schema = 'public'
      AND table_name = 'inventory_movements'
  ) THEN
    ALTER TABLE public.inventory_movements
      ADD COLUMN IF NOT EXISTS card_id INTEGER NULL,
      ADD COLUMN IF NOT EXISTS card_item_id INTEGER NULL,
      ADD COLUMN IF NOT EXISTS quantity_pieces INTEGER NOT NULL DEFAULT 0;
  END IF;
END
$$;
SQL
)"

  echo "Dorovnavam kompatibilni runtime schema drift..."
  PGPASSWORD="${POSTGRES_PASSWORD:-}" \
    compose_cmd exec -T postgres \
    psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "$sql"

  PGPASSWORD="${POSTGRES_PASSWORD:-}" \
    compose_cmd exec -T postgres \
    psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 <<'SQL'
CREATE INDEX IF NOT EXISTS ix_inventory_movements_card_id
  ON public.inventory_movements (card_id);
CREATE INDEX IF NOT EXISTS ix_inventory_movements_card_item_id
  ON public.inventory_movements (card_item_id);
SQL
}

reconcile_alembic_version_storage() {
  local sql
  sql="$(cat <<'SQL'
DO $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM information_schema.tables
    WHERE table_schema = 'public'
      AND table_name = 'alembic_version'
  ) THEN
    IF EXISTS (
      SELECT 1
      FROM information_schema.columns
      WHERE table_schema = 'public'
        AND table_name = 'alembic_version'
        AND column_name = 'version_num'
        AND COALESCE(character_maximum_length, 0) < 128
    ) THEN
      ALTER TABLE public.alembic_version
        ALTER COLUMN version_num TYPE VARCHAR(128);
    END IF;
  END IF;
END
$$;
SQL
)"

  echo "Dorovnavam uloziste Alembic revizi pro delsi revision ID..."
  PGPASSWORD="${POSTGRES_PASSWORD:-}" \
    compose_cmd exec -T postgres \
    psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "$sql"
}

verify_host_log_retention() {
  local template="$ROOT_DIR/infra/ops/logrotate-hotelapp.conf"
  local destination="/etc/logrotate.d/kajovo-hotelapp"
  if [[ "$(id -u)" -eq 0 ]]; then
    install -D -m 0644 "$template" "$destination"
  fi
  if ! cmp -s "$template" "$destination"; then
    echo "Host log retention is missing or differs; provision the repository logrotate template with existing host administration access." >&2
    exit 1
  fi
}

sync_host_nginx_config() {
  if [[ ! -f "$HOST_NGINX_TEMPLATE" ]]; then
    echo "Chybi host-level Nginx sablona: $HOST_NGINX_TEMPLATE" >&2
    exit 1
  fi

  echo "Synchronizuji host-level Nginx konfiguraci pro hotel.hcasc.cz..."
  if [[ "$(id -u)" -eq 0 ]]; then
    install -D -m 0644 "$HOST_NGINX_TEMPLATE" "$HOST_NGINX_SITE_PATH"
    if [[ ! -L "$HOST_NGINX_ENABLED_PATH" ]]; then
      ln -sfn "$HOST_NGINX_SITE_PATH" "$HOST_NGINX_ENABLED_PATH"
    fi
    nginx -t
    systemctl reload nginx
    return 0
  fi

  if [[ -x "$HOST_NGINX_SYNC_HELPER" ]] && sudo -n "$HOST_NGINX_SYNC_HELPER" \
    "$HOST_NGINX_TEMPLATE" \
    "$HOST_NGINX_SITE_PATH" \
    "$HOST_NGINX_ENABLED_PATH"; then
    return 0
  fi

  echo "Deploy uzivatel nema prava pro host-level Nginx sync a helper $HOST_NGINX_SYNC_HELPER neni dostupny pres sudo -n." >&2
  exit 1
}

http_check() {
  local url="$1"
  local label="$2"
  local expected="${3:-200}"
  local code
  if ! code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$url")"; then
    echo "$label failed: HTTP transport error" >&2
    return 1
  fi
  if [[ "$code" != "$expected" ]]; then
    echo "$label failed: expected HTTP $expected got $code" >&2
    return 1
  fi
  echo "$label PASS ($code)"
}

docker info >/dev/null
docker compose version >/dev/null
docker network inspect "$DEPLOY_NETWORK" >/dev/null

if [[ ! -f "$ENV_FILE" ]]; then
  mkdir -p "$(dirname "$ENV_FILE")"
  : > "$ENV_FILE"
  echo "Chybi $ENV_FILE -> vytvarim prazdny env file a pokracuji s compose defaults."
fi

export POSTGRES_USER="kajovo"
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-}"
export POSTGRES_DB="kajovo_hotel"

if [[ -z "$POSTGRES_PASSWORD" ]]; then
  echo "POSTGRES_PASSWORD je prazdne -> pouziji POSTGRES_HOST_AUTH_METHOD=trust a prihlaseni bez hesla."
  export POSTGRES_HOST_AUTH_METHOD="trust"
  export KAJOVO_API_DATABASE_URL="postgresql+psycopg://${POSTGRES_USER}@kajovo_postgres:5432/${POSTGRES_DB}"
else
  export KAJOVO_API_DATABASE_URL="postgresql+psycopg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@kajovo_postgres:5432/${POSTGRES_DB}"
fi

cd "$ROOT_DIR"

current_branch="$EXPECTED_BRANCH"
commit_sha="$DEPLOY_SOURCE_SHA"
echo "Deploy branch=$current_branch sha=$commit_sha (artifact mode)"

if [[ "$RESET_DB_ON_DEPLOY" != "true" && "$RESET_DB_ON_DEPLOY" != "false" ]]; then
  echo "Neplatna hodnota RESET_DB_ON_DEPLOY='$RESET_DB_ON_DEPLOY' (povoleno: true/false)." >&2
  exit 1
fi

if [[ "$HOTEL_DEPLOY_SCOPE" != "full" && "$HOTEL_DEPLOY_SCOPE" != "api-admin" ]]; then
  echo "Invalid deployment scope" >&2
  exit 1
fi

if [[ "$HOTEL_DEPLOY_SCOPE" == "full" && "$RESET_DB_ON_DEPLOY" == "false" ]]; then
  postgres_id="$(compose_cmd ps -aq postgres)"
  if [[ -n "$postgres_id" ]]; then
    running_postgres_version="$(docker exec "$postgres_id" postgres --version)"
    target_postgres_image="$(compose_cmd config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["postgres"]["image"])')"
    python3 "$ROOT_DIR/scripts/check_postgres_deploy_version.py" "$running_postgres_version" "$target_postgres_image"
  fi
fi

if [[ "$HOTEL_DEPLOY_SCOPE" == "api-admin" ]]; then
  [[ "$RESET_DB_ON_DEPLOY" == "false" ]] || { echo "API/admin cannot reset the database" >&2; exit 1; }
  protected_dir="$(mktemp -d)"
  protected_image_guard=""
  protected_image_tag=""
  trap 'if [[ -n "$protected_image_guard" ]]; then docker rm "$protected_image_guard" >/dev/null; fi; if [[ -n "$protected_image_tag" ]]; then docker image rm "$protected_image_tag" >/dev/null; fi; rm -rf "$protected_dir"' EXIT
  protected_before="$protected_dir/before.txt"
  protected_after="$protected_dir/after.txt"
  # Freeze the already running, CI-verified image before tags change during the build.
  snapshot_image="$(docker inspect "$(compose_cmd ps -q api)" --format '{{.Image}}')"
  protected_image_tag="kajovo-deploy-snapshot:${commit_sha}-$$"
  docker image tag "$snapshot_image" "$protected_image_tag"
  # An ID alone is not a GC reference after API replacement. This container never starts.
  protected_image_guard="$(docker create --pull=never --network=none --read-only --cap-drop=ALL \
    --security-opt=no-new-privileges:true --label com.docker.compose.project= \
    --label com.docker.compose.service= --entrypoint=python "$snapshot_image" -c pass)"
  protected_state() {
    docker inspect "$(compose_cmd ps -q postgres)" "$(compose_cmd ps -q web)" \
      --format '{{.Id}} {{.Image}} {{.State.StartedAt}}'
    python3 "$ROOT_DIR/scripts/protected_runtime_snapshot.py" --docker-image "$snapshot_image"
  }
  protected_state > "$protected_before"
  wait_for_container_health postgres 30
  docker_build_with_snapshot_retry api admin
  # Independent, additive Dagmar/Mail migration; the hotel Alembic checkpoint is unchanged.
  compose_cmd run --rm --no-deps api python -c 'from app.services.dagmar_adapter import migrate; migrate()'
  compose_cmd up -d --no-deps --force-recreate api admin
  wait_for_container_health api 180
  wait_for_container_health admin 180
  http_check "http://127.0.0.1:${API_PORT:-8202}/ready" "API readiness"
  http_check "http://127.0.0.1:${API_PORT:-8202}/api/health" "API health"
  http_check "http://127.0.0.1:${ADMIN_PORT:-8083}/healthz" "Admin health"
  protected_state > "$protected_after"
  mkdir -p "$ROOT_DIR/artifacts/deploy-runtime"
  cp "$protected_before" "$ROOT_DIR/artifacts/deploy-runtime/protected-before.txt"
  cp "$protected_after" "$ROOT_DIR/artifacts/deploy-runtime/protected-after.txt"
  cmp "$protected_before" "$protected_after" || { echo "Protected runtime changed during API/admin deployment" >&2; exit 1; }
  cat > "$ROOT_DIR/artifacts/deploy-runtime/latest.json" <<JSON
{"deployed_at":"$(date -u +%FT%TZ)","branch":"$current_branch","sha":"$commit_sha","scope":"api-admin","artifact_mode":"$SKIP_GIT_SYNC","checks":{"protected_runtime":"complete_unchanged","snapshot_transport":"docker_readonly","api_ready":"200","api_health":"200","admin_healthz":"200"}}
JSON
  exit 0
fi

if [[ "$RESET_DB_ON_DEPLOY" == "true" ]]; then
  echo "POZOR: RESET_DB_ON_DEPLOY=true -> provadim destruktivni reset DB volume."
  compose_cmd down -v --remove-orphans || true
  docker volume rm -f "${COMPOSE_PROJECT_NAME}_postgres_data" || true
  docker volume create --name "${COMPOSE_PROJECT_NAME}_postgres_data" >/dev/null
else
  echo "Nedestruktivni deploy: zachovavam databazove volume."
  compose_cmd down --remove-orphans || true
fi

compose_cmd up -d postgres

echo "Cekam na stabilni start Postgresu..."
ready=0
streak=0
for i in {1..60}; do
  if PGPASSWORD="${POSTGRES_PASSWORD:-}" \
     compose_cmd exec -T postgres \
     pg_isready -U "$POSTGRES_USER" -d postgres >/dev/null 2>&1; then
    streak=$((streak + 1))
    if [[ "$streak" -ge 3 ]]; then
      ready=1
      break
    fi
  else
    streak=0
  fi
  sleep 2
done

if [[ "$ready" -ne 1 ]]; then
  echo "Postgres neni stabilne dostupny ani po 120 s" >&2
  compose_cmd logs postgres --tail=50 || true
  exit 1
fi

set +e
sql_do="DO \$\$BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$POSTGRES_USER') THEN
    CREATE ROLE $POSTGRES_USER LOGIN SUPERUSER ${POSTGRES_PASSWORD:+PASSWORD '$POSTGRES_PASSWORD'};
  ELSE
    ALTER ROLE $POSTGRES_USER WITH LOGIN ${POSTGRES_PASSWORD:+PASSWORD '$POSTGRES_PASSWORD'};
  END IF;
  IF NOT EXISTS (SELECT FROM pg_database WHERE datname = '$POSTGRES_DB') THEN
    CREATE DATABASE $POSTGRES_DB OWNER $POSTGRES_USER;
  END IF;
END\$\$;"
sql_ok=0
for i in {1..10}; do
  echo "Nastavuji roli a DB (pokus $i/10)..."
  if PGPASSWORD="${POSTGRES_PASSWORD:-}" \
     compose_cmd exec -T postgres \
     psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 -c "$sql_do"; then
    sql_ok=1
    break
  fi
  echo "SQL neproslo, cekam a zkusim znovu ($i/10)..."
  sleep 3
done
set -e
if [[ "$sql_ok" -ne 1 ]]; then
  echo "Nepodarilo se vytvorit roli/databazi po 10 pokusech." >&2
  exit 1
fi

compose_cmd rm -f -s api web admin

docker_build_with_snapshot_retry

set +e
migration_ok=0
for i in {1..10}; do
  echo "Aplikuji Alembic migrace jako jediny zdroj DB schema (pokus $i/10)..."
  has_alembic_version="$(
    PGPASSWORD="${POSTGRES_PASSWORD:-}" \
      compose_cmd exec -T postgres \
      psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
      "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = 'alembic_version');" \
      2>/dev/null | tr -d '[:space:]'
  )"
  existing_app_tables="$(
    PGPASSWORD="${POSTGRES_PASSWORD:-}" \
      compose_cmd exec -T postgres \
      psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
      "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version';" \
      2>/dev/null | tr -d '[:space:]'
  )"
  if [[ "$has_alembic_version" != "t" && "${existing_app_tables:-0}" =~ ^[0-9]+$ && "${existing_app_tables:-0}" -gt 0 ]]; then
    echo "Detekovano existujici schema bez alembic_version -> adoptuji schema pomoci alembic stamp head."
    if ! compose_cmd run --rm api alembic stamp head; then
      sleep 2
      continue
    fi
  fi
  if [[ "$has_alembic_version" == "t" ]]; then
    if ! reconcile_alembic_version_storage; then
      sleep 2
      continue
    fi
  fi
  if compose_cmd run --rm api alembic upgrade head; then
    migration_ok=1
    break
  fi
  sleep 2
done
set -e
if [[ "$migration_ok" -ne 1 ]]; then
  echo "Aplikace Alembic migraci selhala." >&2
  exit 1
fi

reconcile_runtime_schema

compose_cmd up -d --force-recreate postgres

echo "Overuji DB po recreate postgres..."
ready=0
streak=0
for i in {1..60}; do
  if PGPASSWORD="${POSTGRES_PASSWORD:-}" \
     compose_cmd exec -T postgres \
     pg_isready -U "$POSTGRES_USER" -d postgres >/dev/null 2>&1; then
    streak=$((streak + 1))
    if [[ "$streak" -ge 3 ]]; then
      ready=1
      break
    fi
  else
    streak=0
  fi
  sleep 2
done
if [[ "$ready" -ne 1 ]]; then
  echo "Postgres po recreate neni stabilne dostupny ani po 120 s" >&2
  exit 1
fi

set +e
sql_ok=0
for i in {1..10}; do
  echo "Final DB sync (pokus $i/10)..."
  if PGPASSWORD="${POSTGRES_PASSWORD:-}" \
     compose_cmd exec -T postgres \
     psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 -c "$sql_do"; then
    sql_ok=1
    break
  fi
  sleep 2
done
set -e
if [[ "$sql_ok" -ne 1 ]]; then
  echo "Final DB sync selhal." >&2
  exit 1
fi

compose_cmd up -d --force-recreate api web admin
prepare_api_media_volume
verify_host_log_retention
sync_host_nginx_config

wait_for_container_health postgres 180
wait_for_container_health api 180
wait_for_container_health web 180
wait_for_container_health admin 180

http_check "http://127.0.0.1:${API_PORT:-8202}/ready" "API readiness"
http_check "http://127.0.0.1:${API_PORT:-8202}/api/health" "API health"
http_check "http://127.0.0.1:${WEB_PORT:-8080}/healthz" "Web health"
http_check "http://127.0.0.1:${ADMIN_PORT:-8083}/healthz" "Admin health"

deploy_artifact_dir="$ROOT_DIR/artifacts/deploy-runtime"
mkdir -p "$deploy_artifact_dir"
cat > "$deploy_artifact_dir/latest.json" <<JSON
{
  "deployed_at": "$(date -u +%FT%TZ)",
  "branch": "$current_branch",
  "sha": "$commit_sha",
  "artifact_mode": "$SKIP_GIT_SYNC",
  "checks": {
    "postgres": "healthy",
    "api_ready": "200",
    "api_health": "200",
    "web_healthz": "200",
    "admin_healthz": "200"
  }
}
JSON

printf '%s HOTEL web: deploy z monorepa (%s, branch=%s)\n' "$(date '+%F %T')" "$commit_sha" "$current_branch" >> "$LOG_FILE"
