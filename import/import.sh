#!/usr/bin/env bash
set -e

export SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

cd "$SCRIPT_DIR/.."

echo "Flushing database..."
docker compose exec memorymaptoolkit python manage.py flush --no-input

echo "Creating admin user..."
docker compose exec memorymaptoolkit python manage.py createsuperuser --noinput --username admin --email admin@example.com 2>/dev/null || true
docker compose exec memorymaptoolkit python manage.py shell -c "
from django.contrib.auth.models import User
u = User.objects.get(username='admin')
u.set_password('admin')
u.save()
"

cd "$SCRIPT_DIR"

echo "Importing metadata..."
uv run jupyter execute metadati.ipynb

echo "Importing quotes..."
uv run jupyter execute belege.ipynb

echo "Importing chronotopi..."
shopt -s nullglob
chrono_files=("$SCRIPT_DIR"/../data/nuove\ schede/chronotopoi_*.xlsx)
if [ ${#chrono_files[@]} -eq 0 ]; then
    echo "No chronotopoi_*.xlsx files found in data/nuove schede" >&2
    exit 1
fi
for chrono_file in "${chrono_files[@]}"; do
    echo "Processing chronotopi file: $(basename "$chrono_file")"
    CHRONOTOPI_FILE="$(basename "$chrono_file")" \
        uv run jupyter nbconvert --execute --to markdown --stdout chronotopi.ipynb
done

echo "Synchronizing data translation catalogs..."
docker compose exec -T -u root memorymaptoolkit python import/sync_translation_catalogs.py
docker compose exec -T -u root memorymaptoolkit python manage.py compilemessages

echo "Import complete."