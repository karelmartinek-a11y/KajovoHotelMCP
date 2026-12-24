"""Uvicorn factory used only by local API test subprocesses."""

import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy.engine import make_url


def _local_connections(event, args):
    if event == "socket.connect":
        target = args[1]
        if not isinstance(target, tuple) or target[0] not in {"127.0.0.1", "::1"}:
            raise PermissionError("External connection blocked in the API fixture")


async def _no_notifications():
    return None


def create():
    url = make_url(os.environ["KAJOVO_API_DATABASE_URL"])
    if url.get_backend_name() != "sqlite" or not url.database or not Path(url.database).is_absolute():
        raise ValueError("An isolated SQLite file is required")
    private = tempfile.TemporaryDirectory(prefix="hotel-api-fixture-")
    root = Path(private.name)
    os.environ.update(
        KAJOVO_API_ENVIRONMENT="test",
        KAJOVO_API_BREAKFAST_SCHEDULER_ENABLED="false",
        KAJOVO_API_BREAKFAST_RUNTIME_ARTIFACT_DIR=str(root / "runtime-artifacts"),
        KAJOVO_API_BREAKFAST_WHATSAPP_CONFIG_PATH=str(root / "breakfast-whatsapp.json"),
        KAJOVO_API_LOST_FOUND_WHATSAPP_ENABLED="false",
        KAJOVO_API_LOST_FOUND_WHATSAPP_TOKEN_FILE="",
        KAJOVO_API_SMTP_ENABLED="false",
        KAJOVO_API_MEDIA_ROOT=os.environ.get("KAJOVO_API_MEDIA_ROOT") or str(root / "media"),
        KAJOVO_API_FIREBASE_SERVICE_ACCOUNT_JSON_B64="",
        KAJOVO_API_WEB_PUSH_VAPID_PRIVATE_KEY="",
    )
    sys.addaudithook(_local_connections)
    from app import main

    main.breakfast_whatsapp_loop = _no_notifications
    main.app.state.fixture_directory = private
    return main.app
