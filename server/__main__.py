import os

import uvicorn

from server.app import create_app

uvicorn.run(create_app(), host=os.environ.get("SHOP_HOST", "127.0.0.1"),
            port=int(os.environ.get("SHOP_PORT", "8000")))
