import os

import uvicorn

uvicorn.run("server.app:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8100")))
