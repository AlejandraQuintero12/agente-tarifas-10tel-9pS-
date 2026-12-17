"""
============================================================
  main.py — Servidor FastAPI principal
  Seminario: Agentes de IA · Sesión 6 (Despliegue)

  Punto de entrada de la aplicación.
  Registra todos los routers, sirve el frontend de chat
  (frontend/index.html) y configura la API.

  Un solo despliegue en Railway sirve las dos cosas:
    - La interfaz de chat en  /
    - La API REST en          /chat, /agent, /health...
    - La documentación en     /docs

  Arrancar el servidor:
      uvicorn main:app --reload --port 8000

  Ver documentación Swagger:
      http://localhost:8000/docs

  ✏️ MODIFICA AQUÍ: título, descripción y versión de la API
============================================================
"""

import os, base64, secrets
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from routes.chat   import router as chat_router
from routes.agent  import router as agent_router
from routes.health import router as health_router
from routes.procesar import router as procesar_router
from routes.stats import router as stats_router
from routes.cambios import router as cambios_router

load_dotenv(override=True)

# ═══════════════════════════════════════════════════════════
#  ✏️ MODIFICA AQUÍ — Metadata de tu API
#  Esto aparece en la documentación Swagger
# ═══════════════════════════════════════════════════════════
NOMBRE_AGENTE = os.getenv("AGENT_NAME", "Asistente")

app = FastAPI(
    title=f"API — {NOMBRE_AGENTE}",
    description=f"""
## Agente Inteligente: {NOMBRE_AGENTE}

API REST para interactuar con el agente de IA construido durante el seminario.

### Endpoints disponibles:
- **POST /chat** — Conversar con el agente (con memoria por sesión)
- **POST /agent** — Ejecutar tareas específicas con contexto
- **GET /health** — Verificar estado del servicio
- **GET /health/detail** — Estado detallado con herramientas

### Documentación:
- Swagger UI: `/docs`
- ReDoc: `/redoc`
    """,
    version="1.0.0",
    # ✏️ MODIFICA AQUÍ: cambia los metadatos
    contact={
        "name":  "Seminario Agentes IA",
        "email": "tu@email.com",
    },
    license_info={
        "name": "MIT",
    },
)

# ═══════════════════════════════════════════════════════════
#  CORS — permite que frontends externos llamen a la API
#  ✏️ MODIFICA AQUÍ: restringe los orígenes en producción
# ═══════════════════════════════════════════════════════════
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],       # ✏️ en producción: ["https://tusitioweb.com"]
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ═══════════════════════════════════════════════════════════
#  CONTROL DE ACCESO — usuario y contraseña (HTTP Basic Auth)
#  Se activa SOLO si defines APP_USER y APP_PASSWORD (variables
#  de entorno / Railway). Sin ellas, el agente queda abierto.
#  /health se excluye para que el health check de Railway pase.
# ═══════════════════════════════════════════════════════════
APP_USER = os.getenv("APP_USER", "")
APP_PASSWORD = os.getenv("APP_PASSWORD", "")


@app.middleware("http")
async def control_acceso(request: Request, call_next):
    if not (APP_USER and APP_PASSWORD):
        return await call_next(request)                      # sin credenciales -> abierto
    if request.url.path.startswith("/health"):
        return await call_next(request)                      # health check de Railway
    cabecera = request.headers.get("Authorization", "")
    if cabecera.startswith("Basic "):
        try:
            usuario, _, clave = base64.b64decode(cabecera[6:]).decode("utf-8").partition(":")
        except Exception:
            usuario = clave = ""
        if secrets.compare_digest(usuario, APP_USER) and secrets.compare_digest(clave, APP_PASSWORD):
            return await call_next(request)                  # credenciales correctas
    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="10TEL"'})


# ═══════════════════════════════════════════════════════════
#  ROUTERS — registra todos los endpoints
# ═══════════════════════════════════════════════════════════
app.include_router(health_router, tags=["Monitoreo"])
app.include_router(chat_router,   tags=["Chat"])
app.include_router(agent_router,  tags=["Agente"])
app.include_router(procesar_router)
app.include_router(stats_router)
app.include_router(cambios_router)


# ═══════════════════════════════════════════════════════════
#  FRONTEND — sirve la interfaz de chat en la ruta raíz
#  El archivo vive en frontend/index.html; ver ese archivo
#  para modificar la interfaz visual del chat.
# ═══════════════════════════════════════════════════════════
FRONTEND_INDEX = Path(__file__).parent / "frontend" / "index.html"


@app.get("/", tags=["Info"])
async def root():
    """GET / — sirve la interfaz de chat (frontend/index.html)"""
    return FileResponse(FRONTEND_INDEX, media_type="text/html; charset=utf-8")


@app.get("/10tel-logo.png", include_in_schema=False)
async def logo_10tel():
    """Sirve el logo de 10TEL para el frontend."""
    return FileResponse(Path(__file__).parent / "frontend" / "10tel-logo.png", media_type="image/png")


@app.get("/api", tags=["Info"])
async def info():
    """GET /api — información básica de la API, en JSON"""
    return {
        "api":      f"Agente IA — {NOMBRE_AGENTE}",
        "version":  "1.0.0",
        "docs":     "/docs",
        "health":   "/health",
    }


# ═══════════════════════════════════════════════════════════
#  ARRANQUE DIRECTO
#  Ejecuta con:  python main.py
#  O con:        uvicorn main:app --reload
# ═══════════════════════════════════════════════════════════
if __name__ == "__main__":
    import uvicorn
    host  = os.getenv("API_HOST", "0.0.0.0")
    port  = int(os.getenv("API_PORT", "8000"))
    debug = os.getenv("API_DEBUG", "True").lower() == "true"

    print(f"\n{'─'*50}")
    print(f"  🚀 Servidor arrancando...")
    print(f"  Agente:  {NOMBRE_AGENTE}")
    print(f"  URL:     http://localhost:{port}")
    print(f"  Docs:    http://localhost:{port}/docs")
    print(f"{'─'*50}\n")

    uvicorn.run("main:app", host=host, port=port, reload=debug)
