"""Entry point: `uvicorn main:app` (Cloud Run) or `python main.py` (local, port from $PORT, default 8080)."""

import os

from dotenv import load_dotenv

load_dotenv()  # local development only; on Cloud Run the variables come from the service config

from src.api.app import app  # noqa: E402

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
