import os

from l4d2_elo import create_app

os.environ.setdefault("L4D2_ENV", "production")
app = create_app()
