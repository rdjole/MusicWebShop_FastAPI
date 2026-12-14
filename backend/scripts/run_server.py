"""Start the local API on the configured host/port, using HTTPS when a certificate is configured.

Usage (from the ``backend`` folder):  python -m scripts.run_server
"""

import uvicorn

from app.core.config import Settings, settings


def build_uvicorn_options(config: Settings) -> dict:
    """Translate settings into ``uvicorn.run`` arguments (RuntimeError if TLS is misconfigured)."""
    config.validate_tls()
    options = {
        "app": "app.main:app",
        "host": config.host,
        "port": config.port,
        "reload": config.is_development,
    }
    if config.https_enabled:
        options["ssl_certfile"] = config.ssl_certfile
        options["ssl_keyfile"] = config.ssl_keyfile
    return options


def main() -> None:
    try:
        options = build_uvicorn_options(settings)
    except RuntimeError as error:
        raise SystemExit(str(error))

    print(f"API:     {settings.base_url}/api")
    print(f"Swagger: {settings.base_url}/docs")
    uvicorn.run(**options)


if __name__ == "__main__":
    main()
