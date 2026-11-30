"""Phase 2 verification: inspect the real MySQL schema."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # project root

from config import get_config
from sqlalchemy import create_engine, text

e = create_engine(get_config("development").SQLALCHEMY_DATABASE_URI)
with e.connect() as c:
    rows = c.execute(text(
        "SELECT table_name, engine, table_collation FROM information_schema.tables "
        "WHERE table_schema = DATABASE() ORDER BY table_name"
    )).all()
    print("TABLES IN rental_marketplace:", len(rows))
    for r in rows:
        print(f"  {r[0]:30s} {r[1]} {r[2]}")

    fk = c.execute(text(
        "SELECT COUNT(*) FROM information_schema.table_constraints "
        "WHERE constraint_type = 'FOREIGN KEY' AND table_schema = DATABASE()"
    )).scalar()
    ck = c.execute(text(
        "SELECT COUNT(*) FROM information_schema.table_constraints "
        "WHERE constraint_type = 'CHECK' AND table_schema = DATABASE()"
    )).scalar()
    un = c.execute(text(
        "SELECT COUNT(*) FROM information_schema.table_constraints "
        "WHERE constraint_type = 'UNIQUE' AND table_schema = DATABASE()"
    )).scalar()
    ix = c.execute(text(
        "SELECT COUNT(*) FROM information_schema.statistics WHERE table_schema = DATABASE()"
    )).scalar()
    print(f"Foreign keys: {fk} | CHECK: {ck} | UNIQUE: {un} | Index entries: {ix}")

    ver = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
    print("Alembic version:", ver)
