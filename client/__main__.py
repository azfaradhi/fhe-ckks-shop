import uvicorn

from client.config import ClientConfig
from client.web import create_client_app


def main() -> None:
    config = ClientConfig.from_env()
    uvicorn.run(
        create_client_app(config),
        host=config.web_host,
        port=config.web_port,
    )


if __name__ == "__main__":
    main()
