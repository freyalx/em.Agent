#!/bin/sh
set -eu

: "${DATABASE_URL:?请设置工作台的 DATABASE_URL}"
export PGCONNECT_TIMEOUT=3
python - <<'PY'
import os
import time

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

engine = create_engine(os.environ["DATABASE_URL"])
for attempt in range(30):
    try:
        with engine.connect() as db:
            db.exec_driver_sql("SELECT 1")
        break
    except OperationalError:
        if attempt == 29:
            raise SystemExit("无法连接数据库，请检查 PostgreSQL 服务和登录配置。")
        if attempt == 0:
            print("正在等待 PostgreSQL 就绪…", flush=True)
        time.sleep(2)
engine.dispose()
PY

python -m alembic upgrade head
if [ "$#" -eq 0 ]; then
    set -- python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
fi
exec "$@"
