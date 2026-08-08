import os
from l4d2_elo import _load_local_env, create_app

_load_local_env()

HOST = os.getenv("L4D2_HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", os.getenv("L4D2_PORT", "5000")))

app = create_app()

if __name__ == "__main__":
    print(f"L5L Elo Web listo en {HOST}:{PORT}")

    app.run(
        host=HOST,
        port=PORT
    )
