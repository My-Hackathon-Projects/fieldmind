from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from server.security import add_security_headers
from server.settings import settings

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
add_security_headers(app)


@app.get("/api/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


app.mount("/", StaticFiles(directory=str(settings.web_dir), html=True), name="web")
