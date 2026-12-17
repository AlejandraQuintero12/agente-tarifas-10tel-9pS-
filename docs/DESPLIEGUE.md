# Guía de despliegue — Railway

El agente está desplegado en **Railway**, conectado al repositorio de GitHub. Cada `push`
a `main` dispara un redespliegue automático.

- **App en vivo:** https://agente-tarifas-10tel-production.up.railway.app/
- **Repositorio:** https://github.com/AlejandraQuintero12/agente-tarifas-10tel

---

## 1. Archivos de despliegue

### `Procfile`
Le dice a Railway cómo arrancar el servicio:

```
web: uvicorn main:app --host 0.0.0.0 --port $PORT
```

- `web:` → proceso web (recibe tráfico HTTP).
- `uvicorn main:app` → levanta la app FastAPI definida en `main.py`.
- `--host 0.0.0.0` → escucha en todas las interfaces (obligatorio en contenedor).
- `--port $PORT` → **Railway inyecta `$PORT`** automáticamente; no se fija a mano.

### `railway.toml`
Configuración explícita del build y el deploy:

```toml
[build]
builder = "NIXPACKS"              # Railway detecta Python e instala requirements.txt

[deploy]
startCommand = "uvicorn main:app --host 0.0.0.0 --port $PORT"   # coincide con el Procfile
healthcheckPath = "/health"       # endpoint que Railway consulta para saber si el servicio vive
healthcheckTimeout = 30           # segundos de espera del health check
restartPolicyMaxRetries = 3       # reintentos antes de marcar el deploy como fallido
```

### `.railwayignore`
Excluye del despliegue lo pesado/local (los `dial_peer_*.csv` de ~3 GB, `.venv`, cachés,
backups y carpetas de staging). Se sube solo lo necesario (~23 MB, incluido
`base_consulta.parquet`).

---

## 2. Variables de entorno en Railway

Se configuran en el **panel de Railway → servicio → pestaña Variables** (NO en el repositorio;
el `.env` no se sube). Las que necesita el agente:

| Variable | Valor | Obligatoria |
|---|---|---|
| `LLM_PROVIDER` | `groq` | Sí |
| `GROQ_API_KEY` | tu clave de Groq (`gsk_...`) | Sí |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Sí |
| `GROQ_MODEL_ESTRUCTURADO` | `openai/gpt-oss-120b` | Recomendada (nodo reporte) |
| `AGENT_NAME` | `Asistente de Tarifas 10TEL` | Recomendada |
| `AGENT_ROLE` | `asistente de operaciones de tarifas VoIP de 10TEL` | Recomendada |
| `API_DEBUG` | `False` | Opcional |

> **No configures `PORT`**: Railway lo asigna solo como `$PORT` y el `Procfile`/`railway.toml`
> ya lo usan. Fijarlo a mano rompe el arranque.

---

## 3. Paso a paso (despliegue desde GitHub)

1. Entra a **https://railway.app** e inicia sesión (puedes usar tu cuenta de GitHub).
2. **New Project** → **Deploy from GitHub repo**.
3. Autoriza a Railway a ver tus repos y selecciona **`agente-tarifas-10tel`**.
4. Cuando lo ofrezca, elige **Add Variables** y agrega las de la tabla de arriba
   (nombre exacto, valor sin comillas ni espacios). Luego **Deploy**.
5. Railway detecta Python (Nixpacks), instala `requirements.txt` y arranca con el `Procfile`.
   Espera a que el deploy quede en **verde / Active** (1–3 min).
6. **Genera la URL pública:** servicio → **Settings → Networking → Generate Domain**.
   Railway te da un dominio `*.up.railway.app`.
7. Abre la URL y prueba el agente.

### Redespliegue
Al estar conectado a GitHub, cada `git push` a `main` **redespliega solo**. Si cambias una
**variable**, Railway también redespliega; si no lo hace, fuérzalo en
**Deployments → ⋯ → Redeploy**.

---

## 4. Alternativa por CLI

Desde la carpeta del proyecto:

```bash
npm i -g @railway/cli        # instalar la CLI (una vez)
railway init                 # crear el proyecto
railway variable set LLM_PROVIDER=groq GROQ_API_KEY=gsk_xxx GROQ_MODEL=openai/gpt-oss-120b
railway up                   # comprime y sube el directorio, y despliega
railway domain               # añade/muestra la URL pública
```

---

## 5. Solución de problemas

| Síntoma | Causa | Solución |
|---|---|---|
| `Error 500: api_key must be set ... GROQ_API_KEY` en la URL pública | Falta `GROQ_API_KEY` en Railway, o el deploy es anterior a agregarla | Agrega/actualiza la variable en el panel y **redesplega** |
| El encabezado muestra el rol como `desconocido` | El deploy no tomó `AGENT_ROLE` | Verifica las variables en el **servicio** correcto y redesplega |
| El build falla al instalar dependencias | Falta/desactualizado `requirements.txt` | Revisa que `requirements.txt` esté en la raíz del repo |
| Localmente la clave no carga tras cambiarla | El proceso tenía el `.env` viejo cargado | Reinicia `uvicorn`; el código usa `load_dotenv(override=True)` para que el `.env` mande |

> **Nota de alcance:** las funciones de consulta, routing, anomalías y análisis de rutas
> corren en Railway con el `base_consulta.parquet`. El **procesamiento de PLs** (cambio de
> tarifas) y la reconstrucción de la base necesitan los dial peers (~3 GB) y corren **solo
> en local**.
