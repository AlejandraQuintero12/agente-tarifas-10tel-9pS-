# Agente de Tarifas 10TEL

Agente de IA multiagente para la **gestión de tarifas, routing y tráfico VoIP wholesale** de
10TEL. Combina un grafo de agentes (LangGraph) con un **motor determinista en Python**: el LLM
coordina, pregunta y redacta, pero **todos los números (precios, routing, límites, márgenes)
salen de código determinista sobre los datos reales de MVTS**, nunca inventados por el modelo.

Construido sobre FastAPI (API + interfaz web) con branding corporativo de 10TEL.

**App en vivo:** https://agente-tarifas-10tel-production.up.railway.app/
**Repositorio:** https://github.com/AlejandraQuintero12/agente-tarifas-10tel

---

## Arquitectura

```
Frontend (chat web 10TEL)
        │
   FastAPI (main.py)
   ├── /chat, /agent      -> Grafo de agentes (LangGraph)
   ├── /procesar          -> Cambio de tarifas (PL -> OPEN/CLOSE/reporte)
   ├── /stats             -> Análisis de tráfico (Stats + rutas más baratas)
   └── /health, /descargar
        │
   core/  (motores deterministas)
   ├── graph.py           -> coordinador + nodos (LangGraph)
   ├── tools.py           -> herramientas @tool del agente
   ├── tarifas_motor.py   -> precios, routing, límites, histórico, anomalías
   ├── stats_motor.py     -> KPIs de tráfico + comparación de rutas
   ├── procesar_pl.py     -> orquesta mvts_rate_changes
   └── structured.py      -> salida estructurada (Pydantic)
        │
   data/02_base_tarifas/  (datos reales MVTS)
   ├── base_consulta.parquet   (tarifas activas)
   ├── historico_tarifas.csv   (cambios de tarifa)
   ├── destinos_index.csv      (diccionario de destinos)
   └── _analisis/routing_plans.csv
```

Diagramas: `docs/arquitectura.md` (Mermaid) y `docs/arquitectura_10tel.drawio` (**draw.io**, editable, 2 páginas: arquitectura del sistema y grafo de agentes).

El grafo (diagrama completo en `docs/arquitectura.md`):

```
START → coordinador → { informacion | analisis | reporte | conversacion } → END
```

- **coordinador**: clasifica la intención del usuario en una de 4 categorías.
- **informacion**: agente con 5 herramientas (precios, routing, límites, histórico, anomalías).
- **analisis**: equipo de 3 pasos — Investigador → Analista → Redactor.
- **reporte**: salida estructurada con Pydantic (resumen, alertas, oportunidades).
- **conversacion**: charla general y ayuda.

---

## Stack tecnológico / Infraestructura

![Infraestructura](docs/infra_stack_10tel.png)

| Capa | Tecnología | Versión | Rol |
|---|---|---|---|
| Runtime | Python | 3.11+ | Lenguaje base |
| Servidor / API | FastAPI · Uvicorn | 0.141 · 0.52 | API REST y servir el frontend (ASGI) |
| Orquestación de agentes | LangGraph · LangChain | 1.2 · 1.3 | Grafo coordinador + nodos |
| LLM (nube, por defecto) | Groq `openai/gpt-oss-120b` | langchain-groq 1.1 | Coordina y redacta |
| LLM (alternativas) | Anthropic Claude · Ollama | langchain-anthropic 1.1 · langchain-ollama 1.1 | Intercambiables |
| Procesamiento de datos | pandas · PyArrow · openpyxl | 2.3 · 25 · 3.1 | Motores deterministas, parquet, Excel |
| Validación / esquemas | Pydantic | 2.13 | Salida estructurada |
| Configuración | python-dotenv | 1.2 | Variables de entorno |
| Frontend | HTML · CSS · JavaScript | — | Interfaz de chat 10TEL |
| Despliegue | Railway (Nixpacks) ← GitHub | — | Hosting + redespliegue automático |

---

## Funcionalidades

| Botón / intención | Qué hace |
|---|---|
| **Consultar precios** | Flujo guiado: destino → más barato / más caro / rango / proveedor. Excluye EUR por defecto. |
| **Verificar routing** | Routing de un destino o de un routing plan; prioridad vs porcentaje. |
| **Límites** | Límite de un destino (diario/mensual) en segundos y minutos; omite RP Default. |
| **Cambios recientes / Histórico** | Qué tarifas cambiaron y cuándo. |
| **Reporte ejecutivo** | Salida estructurada de cambios de billing y movimientos de mercado. |
| **Detectar anomalías** | Conversacional: últimas cargas / proveedor / destino. Cambios atípicos y precios fuera de rango. |
| **Cambio de tarifas** | Sube el PL de un proveedor → genera OPEN, CLOSE y reporte de cambios para MVTS. |
| **Análisis de tráfico** | Sube el Stats (+ netos opcional) → reporte de **rutas más baratas** por destino, KPIs de calidad y margen neto. |

---

## Requisitos

- Python 3.11+
- Dependencias: `pip install -r requirements.txt`

## Variables de entorno (`.env`)

```
LLM_PROVIDER=groq
GROQ_MODEL=openai/gpt-oss-120b
GROQ_API_KEY=clave_groq
AGENT_NAME=Asistente de Tarifas 10TEL
AGENT_ROLE=asistente de operaciones de tarifas VoIP de 10TEL
```

El proveedor de LLM es intercambiable (`groq`, `claude`, `ollama`) vía `s6_llm_factory.py`.

### Control de acceso (opcional)

El agente puede protegerse con **usuario y contraseña** (HTTP Basic Auth). Se activa solo si
defines ambas variables; sin ellas, queda abierto.

```
APP_USER=tu_usuario
APP_PASSWORD=tu_clave
```

En local: agrégalas al `.env` y reinicia `uvicorn`. En producción: configúralas en las
Variables de Railway y redesplega. El navegador pedirá las credenciales al entrar. El endpoint
`/health` queda excluido para que el health check de Railway siga funcionando.

## Ejecución local (paso a paso)

1. **Clonar el repositorio**
   ```bash
   git clone https://github.com/AlejandraQuintero12/agente-tarifas-10tel.git
   cd agente-tarifas-10tel
   ```
2. **Crear y llenar el archivo `.env`** (usa `.env.example` como plantilla) con al menos
   `LLM_PROVIDER`, `GROQ_API_KEY` y `GROQ_MODEL`. En local no hace falta `PORT` (usa 8000).
3. **Instalar dependencias**
   ```bash
   pip install -r requirements.txt
   ```
4. **Ejecutar el servidor**
   ```bash
   uvicorn main:app --reload
   ```

Abre http://localhost:8000 — interfaz de chat 10TEL. Docs de la API en `/docs`.

> **Importante**: cualquier cambio en el código Python requiere **reiniciar uvicorn**
> (`Ctrl+C` y volver a levantar); refrescar el navegador no basta.

## Pruebas

Pruebas básicas con **pytest** (el `TestClient` de FastAPI corre sobre **httpx**). Verifican el
endpoint `/health` y `/health/detail`, que el frontend se sirva, y la lógica determinista
(normalización y canónico de destinos). No requieren clave de LLM.

```bash
pip install pytest     # si no está instalado
pytest                 # desde la raíz del proyecto
```

Los tests están en `tests/test_api.py`.

---

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/` | Interfaz de chat |
| POST | `/chat`, `/agent` | Conversar con el grafo de agentes |
| POST | `/procesar` | Procesar un PL de proveedor |
| POST | `/stats` | Analizar un Stats y comparar rutas |
| GET | `/descargar/{nombre}` | Descargar un archivo generado |
| GET | `/health` | Estado del servicio |

---

## Formato de respuesta del agente

Las respuestas de la API están tipadas con **Pydantic** (`models/schemas.py`); FastAPI las
valida y las documenta solas en `/docs`.

### POST `/chat` → `ChatResponse`

```json
{
  "respuesta": "El proveedor más barato para Colombia Mobile Comcel es DATORA (USD 0.0023/min).",
  "session_id": "usuario_001",
  "timestamp": "2026-12-13T10:30:00",
  "modelo": "openai/gpt-oss-120b",
  "categoria": "informacion",
  "fuentes": []
}
```

| Campo | Tipo | Descripción |
|---|---|---|
| `respuesta` | str | Respuesta del agente en lenguaje natural |
| `session_id` | str | Sesión usada (memoria por sesión) |
| `timestamp` | datetime | Momento de la respuesta |
| `modelo` | str | Modelo LLM usado |
| `categoria` | str \| null | Camino del coordinador: `informacion`, `analisis`, `reporte` o `conversacion` |
| `fuentes` | list[str] | Fuentes citadas cuando aplique |

```python
class ChatResponse(BaseModel):
    respuesta:  str
    session_id: str
    timestamp:  datetime = Field(default_factory=datetime.now)
    modelo:     str
    categoria:  Optional[str] = None
    fuentes:    List[str] = []
```

### POST `/agent` → `AgentResponse`

Igual que `/chat` pero orientado a tareas, con `resultado`, `tarea`, `session_id`, `timestamp`,
`categoria` y `fuentes`.

### Endpoints de archivos (`/procesar`, `/stats`)

Devuelven un objeto de operación (no `ChatResponse`):

```json
{ "ok": true, "resumen": "…", "archivos": [ { "nombre": "…", "url": "/descargar/…" } ] }
```

En error: `{ "ok": false, "error": "…" }`. Si el nombre del proveedor es ambiguo:
`{ "ok": false, "candidatos": ["…", "…"] }`.

### Salida estructurada interna — `ReporteEjecutivo`

El nodo **reporte** usa salida estructurada con Pydantic (`core/structured.py`) antes de
redactar el texto final:

```python
class Alerta(BaseModel):
    area: str
    descripcion: str
    accion_recomendada: str

class ReporteEjecutivo(BaseModel):
    resumen_ejecutivo: str
    alertas: List[Alerta] = []
    oportunidades: List[str] = []
    recomendaciones: List[str] = []
```

## Datos

Los datos viven en `data/02_base_tarifas/`. La base de consulta (`base_consulta.parquet`, ~22 MB)
es lo único necesario para las consultas, el routing, las anomalías y la comparación de rutas.
El procesamiento de PLs y la reconstrucción de la base usan los `dial_peer_*.csv` (varios GB,
**solo locales**, no se despliegan).

## Despliegue (Railway)

**Desplegado en Railway**, conectado al repositorio de GitHub: cada `push` a `main` dispara un
redespliegue automático. El build usa `railway.toml` y el `Procfile`, que arrancan el servicio
con `uvicorn main:app --host 0.0.0.0 --port $PORT` y verifican salud en `/health`. Las variables
de entorno (`GROQ_API_KEY`, `GROQ_MODEL`, `AGENT_NAME`, etc.) se configuran en el panel de
Railway — **no** en el repositorio.

Se despliega el `base_consulta.parquet` (~22 MB), suficiente para las consultas, el routing, las
anomalías y el análisis de rutas. El procesamiento de PLs y la reconstrucción de la base quedan
en local por el tamaño de los dial peers (varios GB).

> **Guía detallada paso a paso** (archivos, variables, troubleshooting): [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md)

**Alternativa por CLI** (desde la carpeta del proyecto):
```bash
railway up
```

**URL de producción:** https://agente-tarifas-10tel-production.up.railway.app/

## Modelos de lenguaje y documentación

El proveedor de LLM es intercambiable mediante la variable `LLM_PROVIDER` (`s6_llm_factory.py`):

- **Groq** — nube, usado por defecto (modelo `openai/gpt-oss-120b`):
  - Documentación: https://console.groq.com/docs
  - Claves de API: https://console.groq.com/keys
  - Modelos disponibles: https://console.groq.com/docs/models
- **Ollama** — ejecución local, alternativa:
  - Sitio: https://ollama.com
  - Documentación: https://github.com/ollama/ollama
- **Anthropic Claude** — alternativa: https://docs.claude.com

Otras tecnologías del proyecto: LangGraph (https://langchain-ai.github.io/langgraph/) ·
FastAPI (https://fastapi.tiangolo.com/) · Railway (https://docs.railway.com/)

---

## Para el equipo de desarrollo

### Estructura del proyecto

```
agente-tarifas-10tel/
├── main.py                  # App FastAPI: registra rutas y sirve el frontend
├── s6_llm_factory.py        # Fábrica de LLM (groq / claude / ollama) — PUNTO ÚNICO de cambio de modelo
├── requirements.txt
├── Procfile / railway.toml  # Configuración de despliegue en Railway
├── .env.example             # Plantilla de variables de entorno
├── core/                    # Lógica del agente y motores deterministas
│   ├── graph.py             #   Grafo LangGraph: coordinador + nodos
│   ├── tools.py             #   Herramientas @tool expuestas al agente
│   ├── tarifas_motor.py     #   Motor determinista: precios, routing, límites, histórico, anomalías
│   ├── stats_motor.py       #   Motor determinista: KPIs de tráfico + comparación de rutas (LCR)
│   ├── procesar_pl.py       #   Orquesta el procesamiento de PLs (mvts_rate_changes)
│   ├── structured.py        #   Esquemas Pydantic de salida estructurada
│   └── agent_core.py        #   Servicio del agente + memoria por sesión
├── routes/                  # Endpoints FastAPI (chat, agent, procesar, stats, health)
├── models/schemas.py        # Modelos de request/response (Pydantic)
├── frontend/                # Interfaz de chat 10TEL (index.html + logo)
├── data/02_base_tarifas/    # Datos reales MVTS (base, histórico, diccionario de destinos…)
└── docs/                    # Diagramas (Mermaid + PNG) e informe del proyecto
```

### Cambiar el proveedor de LLM (Groq ↔ Anthropic Claude ↔ Ollama)

La selección del modelo está **centralizada** en `s6_llm_factory.py` (función `crear_llm`) y se
controla con `LLM_PROVIDER`. Cambiar de proveedor es **solo configuración**; no se toca el código
del agente: la fábrica devuelve un cliente compatible con LangChain, así que el grafo, las
herramientas y los motores deterministas son **agnósticos al proveedor**.

| Proveedor | `LLM_PROVIDER` | Variables requeridas |
|---|---|---|
| **Groq** (por defecto, nube) | `groq` | `GROQ_API_KEY`, `GROQ_MODEL` |
| **Anthropic Claude** (nube) | `claude` | `ANTHROPIC_API_KEY`, `CLAUDE_MODEL` |
| **Ollama** (local) | `ollama` | `OLLAMA_BASE_URL`, `OLLAMA_MODEL` |

Ejemplo — pasar a **Anthropic Claude** (`langchain-anthropic` ya está en `requirements.txt`):

```
LLM_PROVIDER=claude
ANTHROPIC_API_KEY=sk-ant-...
CLAUDE_MODEL=claude-sonnet-5-5
```

Reiniciar el servicio local (`uvicorn`) o, en producción, actualizar las variables en Railway y
redesplegar. Nada más cambia.

### Dónde tocar cada cosa (para extender el agente)

| Quiero… | Archivo(s) a modificar |
|---|---|
| Agregar una consulta/herramienta nueva | `core/tarifas_motor.py` (lógica) → `core/tools.py` (`@tool` + añadir a `TOOLS_TARIFAS`) |
| Agregar un camino nuevo al grafo | `core/graph.py` (nuevo nodo + categoría del coordinador) |
| Agregar un endpoint (API) | crear en `routes/` y registrarlo en `main.py` |
| Cambiar prompts, roles o tono | `core/graph.py` (prompt de cada nodo) |
| Cambiar la estructura del reporte ejecutivo | `core/structured.py` (modelo Pydantic) |
| Cambiar la interfaz web / branding | `frontend/index.html` |

> **Principio de diseño**: el LLM nunca calcula cifras. Toda tarifa, routing, límite, variación
> o margen lo produce código determinista (`tarifas_motor.py`, `stats_motor.py`,
> `mvts_rate_changes.py`) sobre los datos reales de MVTS. Al extender el agente, mantener esa
> separación: el modelo coordina y redacta; el código decide los números.

---

## Limitaciones conocidas

- El **procesamiento de PLs** (cambio de tarifas) y la reconstrucción de la base requieren los
  `dial_peer_*.csv` (~3 GB), que son **locales**; esa función corre solo en local, no en Railway.
- `base_consulta.parquet` refleja el estado de su última construcción; se actualiza corriendo
  `aplicar_cambios.py` después de procesar un PL.
- El **análisis de Stats** depende del formato de export de MVTS (bloques In/Out, OBJECT 1/2/3);
  si MVTS cambia el formato, hay que ajustar `core/stats_motor.py`.
- El **tier gratuito de Groq** tiene límite de tokens por minuto; para alto volumen, usar un plan
  pago o cambiar de proveedor (ver "Cambiar el proveedor de LLM").

## Licencia

**Uso interno de 10TEL.** Todos los derechos reservados — no distribuir sin autorización escrita.
Entregable académico del Proyecto Integrador — MADSI, Universidad Santo Tomás.
Ver el archivo [`LICENSE`](LICENSE).

## Créditos

- **Autora:** Alejandra Quintero — operaciones de tarifas VoIP, 10TEL.
- **Modelos de lenguaje:** Groq (OpenAI `gpt-oss-120b`), Anthropic Claude, Ollama.
- **Frameworks y librerías:** LangGraph y LangChain, FastAPI, Uvicorn, Pydantic, pandas,
  PyArrow, openpyxl, python-dotenv.
- **Infraestructura:** Railway (despliegue) y GitHub (repositorio).
- **Contexto académico:** MADSI — Maestría en Análisis de Datos y Sistemas Inteligentes,
  Universidad Santo Tomás.

---

**Checklist de entrega:** [`docs/CHECKLIST_ENTREGA.md`](docs/CHECKLIST_ENTREGA.md)
