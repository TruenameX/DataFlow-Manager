"""Upgrade only the identity-attested v05 synthetic service stand."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/v05'))
from live_support import Stand
from sqlalchemy import create_engine
from alembic import command
from alembic.config import Config
from dataflow_manager.security.network_policy import PinnedDestination
stand=Stand(18)
assert stand.port!=5432
engine=create_engine('postgresql+psycopg://',creator=lambda:stand.connect(stand.database))
try:
    with engine.begin() as connection:
        config=Config(str(ROOT/'alembic.ini'));config.attributes['connection']=connection
        command.upgrade(config,'head')
finally:engine.dispose()
print('PASS registered own service stand upgraded')
