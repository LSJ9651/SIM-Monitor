from __future__ import annotations

import os

import uvicorn

from .factory import create_app

app = create_app()


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.environ.get("SIM_HOST", "127.0.0.1"),
        port=int(os.environ.get("SIM_PORT", "8000")),
        log_level=os.environ.get("SIM_LOG_LEVEL", "INFO").lower(),
    )
