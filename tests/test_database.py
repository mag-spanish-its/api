from alembic import command
from alembic.config import Config


def test_migrations_match_the_table_classes():
    """Fails when a table class was changed without a new migration."""
    command.check(Config("alembic.ini"))
