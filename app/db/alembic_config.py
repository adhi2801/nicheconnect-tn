"""Where Alembic's migrations are, wherever the process starts (item 97, D-100).

Kept apart from `app/db/prepare.py`, which opens the app's engine with the
app's settings: the monthly restore test (`app/db/restore_check.py`, item 90)
needs only the migration chain, never the engine or the settings, so its task
is given none of the API's keys (D-206, decision C).
"""

from pathlib import Path

from alembic.config import Config

ROOT = Path(__file__).resolve().parents[2]


def alembic_config() -> Config:
    """Alembic's configuration, its scripts found from this file, not the working directory."""
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    return config
