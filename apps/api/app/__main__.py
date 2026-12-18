import uvicorn

from .main import Settings

settings = Settings.from_env()
uvicorn.run(
    "app.main:app",
    host="127.0.0.1",
    port=settings.port,
    log_level=settings.log_level.lower(),
    access_log=False,
    proxy_headers=False,
    ws_max_size=4096,
    ws_max_queue=4,
)
