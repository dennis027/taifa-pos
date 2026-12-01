"""Block UPDATE/DELETE on ledger tables at the database level (PostgreSQL only)."""
from django.db import migrations

TABLES = ["audit_auditlog", "inventory_stockmovement", "sync_syncinboundevent"]

FUNC = """
CREATE OR REPLACE FUNCTION taifa_block_mutation() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Table % is append-only (% blocked)', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;
"""


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(FUNC, params=None)
    for t in TABLES:
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {t}_immutable ON {t};")
        schema_editor.execute(
            f"CREATE TRIGGER {t}_immutable BEFORE UPDATE OR DELETE ON {t} "
            f"FOR EACH ROW EXECUTE FUNCTION taifa_block_mutation();"
        )


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for t in TABLES:
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {t}_immutable ON {t};")


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0001_initial"),
        ("inventory", "0001_initial"),
        ("sync", "0001_initial"),
    ]
    operations = [migrations.RunPython(forwards, backwards)]
