"""Run the Bark web server: `python -m bark.web`."""

import logging

import uvicorn

from bark.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "bark.web.app:create_app",
        factory=True,
        host=settings.web_host,
        port=settings.web_port,
        reload=False,
    )


if __name__ == "__main__":
    main()
