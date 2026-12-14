# ==============================================================================
# Dockerfile para MNG_WEB - Monagua Turismo (Django 6.1 + Python 3.13)
# Compatible con Docker Compose local y despliegue en Render
# ==============================================================================
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive

WORKDIR /app

# Dependencias del sistema para PostgreSQL (incluyendo pg_dump/psql para backups), Pillow y PDF
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    python3-dev \
    libpq-dev \
    postgresql-client \
    libjpeg-dev \
    zlib1g-dev \
    libfreetype6-dev \
    liblcms2-dev \
    libopenjp2-7 \
    libtiff-dev \
    libxml2-dev \
    libxslt1-dev \
    netcat-openbsd \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Instalar dependencias Python aprovechando caché de capas
COPY requirements.txt /app/
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copiar código fuente completo del proyecto (incluyendo App/, autenticacion/, backup/, core/, static/)
COPY . /app/

# Crear directorios requeridos para archivos estáticos y multimedia
RUN mkdir -p /app/staticfiles /app/media

# Normalizar saltos de línea LF (Unix) en el entrypoint y dar permisos de ejecución
RUN tr -d '\r' < /app/docker-entrypoint.sh > /app/docker-entrypoint.sh.tmp && \
    mv /app/docker-entrypoint.sh.tmp /app/docker-entrypoint.sh && \
    chmod +x /app/docker-entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]

# Por defecto levanta Gunicorn escuchando en $PORT (Render) o 8000 (Docker estándar)
CMD ["sh", "-c", "gunicorn core.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers ${WEB_CONCURRENCY:-2} --timeout 120"]
