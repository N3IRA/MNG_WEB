#!/bin/sh
set -e

# ==============================================================================
# Script de Entrada para Contenedor Docker (Django MNG_WEB)
# Soporta PostgreSQL (DB_HOST o DATABASE_URL en Render) y SQLite
# ==============================================================================

if [ "$DB_ENGINE" = "django.db.backends.postgresql" ] && [ -n "$DB_HOST" ]; then
    DB_PORT_CHECK="${DB_PORT:-5432}"
    echo "==> Verificando conexión a PostgreSQL ($DB_HOST:$DB_PORT_CHECK)..."
    ATTEMPTS=0
    until nc -z "$DB_HOST" "$DB_PORT_CHECK" || [ "$ATTEMPTS" -ge 60 ]; do
        ATTEMPTS=$((ATTEMPTS + 1))
        sleep 1
    done
    if [ "$ATTEMPTS" -ge 60 ]; then
        echo "==> Advertencia: Tiempo de espera agotado verificando $DB_HOST:$DB_PORT_CHECK, continuando..."
    else
        echo "==> Base de datos PostgreSQL conectada y lista."
    fi
fi

echo "==> Aplicando migraciones de base de datos..."
python manage.py migrate --noinput

echo "==> Recolectando archivos estáticos..."
python manage.py collectstatic --noinput || true

echo "==> Iniciando servidor..."
exec "$@"
