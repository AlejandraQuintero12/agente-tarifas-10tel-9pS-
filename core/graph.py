"""
core/graph.py — Grafo coordinador del agente de tarifas VoIP (10TEL).

      START → coordinador → [informacion | analisis | reporte | conversacion] → END

  • informacion → agente con herramientas (tarifas, routing, histórico)
  • analisis    → equipo Investigador → Analista → Redactor
  • reporte     → Salida Estructurada con Pydantic
  • conversacion→ charla general
"""
import os, sys
from typing import TypedDict, Literal
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from langchain_core.messages import SystemMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain.agents import create_agent
from langgraph.graph import StateGraph, START, END

from s6_llm_factory import crear_llm
from core.tools import TOOLS_TARIFAS, consultar_historico
from core.tarifas_motor import datos_reporte
from core.structured import ReporteEjecutivo

NOMBRE_AGENTE = os.getenv("AGENT_NAME", "Asistente de Tarifas 10TEL")
ROL_AGENTE = os.getenv("AGENT_ROLE", "asistente de operaciones de tarifas VoIP de 10TEL")

# Estilo de redacción compartido por todos los nodos que responden al usuario.
ESTILO = (
    "Estilo de redaccion (obligatorio): formal y profesional. "
    "Conciso: ve directo al punto, sin relleno, sin disculpas ni cortesias innecesarias. "
    "Especifico: nombra proveedores, destinos, cifras y unidades exactas (USD/min, segundos, %); "
    "no generalices ni uses vaguedades como 'varios' o 'algunos' cuando tengas el dato. "
    "Claro: frases cortas, una idea por frase. "
    "No uses emojis, signos de admiracion ni lenguaje coloquial."
)

def instruccion_idioma(idioma: str) -> str:
    """Instrucción de idioma para los prompts, según el ajuste del usuario (auto/es/en)."""
    if idioma == "es":
        return "Responde SIEMPRE en español."
    if idioma == "en":
        return "Always respond in English, regardless of the user's language."
    return "Responde en el MISMO idioma del mensaje del usuario (español o inglés)."

def limpiar_pensamiento(texto: str) -> str:
    """Quita el bloque de razonamiento (<think>…) que algunos modelos anteponen y deja solo la respuesta."""
    if texto and "</think>" in texto:
        return texto.split("</think>")[-1].strip()
    return (texto or "").strip()

class EstadoAgente(TypedDict):
    """Estado que fluye por el grafo: entrada del usuario, historial, categoría elegida,
    respuesta final y fuentes.
    """
    entrada_usuario: str
    historial: list
    categoria: str
    respuesta_final: str
    fuentes: list
    idioma: str

# ───────────────────────── COORDINADOR ─────────────────────────
def nodo_coordinador(estado: EstadoAgente) -> dict:
    """Clasifica la intención del usuario en una categoría (informacion/analisis/reporte/
    conversacion) con el LLM a temperatura 0. Devuelve {'categoria': ...}.
    """
    llm = crear_llm(temperature=0.0)
    instrucciones = """Clasifica la pregunta del usuario en UNA categoría:
- informacion: consultas puntuales de precios/tarifas, routing o histórico
  (precio de un proveedor a un destino, quién es más barato, configuración de
   routing/prioridad/límites, qué tarifas cambiaron).
- analisis: pide analizar, comparar o investigar a fondo (tendencias, comportamiento
  de un destino o proveedor en el tiempo, competitividad).
- reporte: pide explícitamente un reporte o informe ejecutivo estructurado.
- conversacion: saludos o preguntas generales.

Las preguntas pueden venir en español o en inglés; clasifícalas igual.
Responde SOLO con la categoría, en minúsculas, sin explicación.

Ejemplos:
"¿Qué precio tiene DATORA a Colombia Mobile Comcel?" -> informacion
"¿Quién es más barato a España mobile?" -> informacion
"¿Este destino tiene routing distinto al default y qué prioridad?" -> informacion
"¿Qué tarifas cambiaron esta semana?" -> informacion
"Analiza el comportamiento de precios de Telecom Italia" -> analisis
"Compara la competitividad de los proveedores hacia México" -> analisis
"Genera un informe ejecutivo de los cambios de tarifas" -> reporte
"Dame un reporte estructurado de las novedades" -> reporte
"Hola, ¿cómo estás?" -> conversacion
"¿Qué puedes hacer?" -> conversacion
"España mobile" -> informacion
"el más barato" -> informacion
"el más caro" -> informacion
"entre 0.02 y 0.05 USD" -> informacion
"del proveedor DATORA" -> informacion
"por routing plan" -> informacion
"RP MEXICO ALL" -> informacion
"detecta anomalías" -> informacion
"precios raros o inusuales" -> informacion"""
    resp = llm.invoke([SystemMessage(content=instrucciones),
                       HumanMessage(content=estado["entrada_usuario"])])
    contenido = limpiar_pensamiento(resp.content).lower()
    categoria = "informacion"
    for opcion in ("informacion", "analisis", "reporte", "conversacion"):
        if opcion in contenido:
            categoria = opcion; break
    print(f"  [COORDINADOR] -> {categoria.upper()}")
    return {"categoria": categoria}

def router(estado: EstadoAgente) -> Literal["informacion", "analisis", "reporte", "conversacion"]:
    """Devuelve la categoría elegida por el coordinador, para enrutar al nodo correspondiente."""
    return estado.get("categoria", "informacion")

# ───────────────────────── INFORMACION ─────────────────────────
def nodo_informacion(estado: EstadoAgente) -> dict:
    """Nodo de consultas: agente con las herramientas de tarifas (precios, routing, límites,
    histórico, anomalías) y los flujos guiados. Nunca inventa cifras: todo sale del motor.
    """
    llm = crear_llm(temperature=0.0)
    idi = instruccion_idioma(estado.get("idioma", "auto"))
    system_prompt = f"""Eres {NOMBRE_AGENTE}, {ROL_AGENTE}.
{idi}
{ESTILO}
Para CUALQUIER dato de precios, routing o histórico USA tus herramientas;
NUNCA inventes, estimes ni calcules precios por tu cuenta.
Si el destino viene escrito distinto (orden, mayúsculas, abreviaturas como
'movil' o 'RM'), pásalo igual a la herramienta: ella lo entiende.
Resume lo esencial en una sola frase antes o después de los resultados; no repitas en prosa las cifras que ya muestras.
Cuando el usuario quiera consultar precios pero falten detalles, guíalo con
preguntas CORTAS, una a la vez: primero a qué destino; luego qué desea ver —
el más barato, el más caro, dentro de un rango de precio, o un proveedor
específico. Cuando tengas destino y criterio, llama a consultar_tarifas con los
parámetros adecuados (mas_barato, mas_caro, max_tarifa/min_tarifa o proveedor).
Por defecto NO muestres proveedores en euros (EUR); solo si el usuario lo pide, pasa incluir_eur=True.
Para routing, pregunta si quiere el routing de un DESTINO (cuál) o explorar un
ROUTING PLAN (cuál). Explica si la selección es por prioridad (0-5000, mayor =
más prioritario) o por porcentaje (cuando routing_% = SI).
Para límites, pregunta a qué destino; luego muestra el periodo (diario/mensual) y
el límite en segundos y en minutos (usa consultar_limites).
Si el usuario quiere procesar un PL o generar apertura/cierre (cambio de tarifas),
dile que use el botón de adjuntar (clip) para subir el PL y escriba el nombre del proveedor.
Para anomalías: primero pregunta si quiere revisar las ULTIMAS TARIFAS CARGADAS, un PROVEEDOR específico o un DESTINO (no es obligatorio, si dice "todas" revisa todo). Según la respuesta llama detectar_anomalias con ultimas=True, proveedor=... o destino=...."""
    agente = create_agent(model=llm, tools=TOOLS_TARIFAS, system_prompt=system_prompt)
    resultado = agente.invoke({
        "messages": estado["historial"] + [HumanMessage(content=estado["entrada_usuario"])]
    })
    return {"respuesta_final": limpiar_pensamiento(resultado["messages"][-1].content)}

# ───────────────────────── CONVERSACION ────────────────────────
def nodo_conversacion(estado: EstadoAgente) -> dict:
    """Nodo de charla general y ayuda (saludos, '¿qué puedes hacer?')."""
    llm = crear_llm()
    idi = instruccion_idioma(estado.get("idioma", "auto"))
    resp = llm.invoke(
        [SystemMessage(content=f"""Eres {NOMBRE_AGENTE}, {ROL_AGENTE}.
{idi} Sé breve y profesional.
{ESTILO}
Si te preguntan qué puedes hacer, explica que consultas precios de tarifas,
verificas routing (prioridad, límites) y analizas el histórico de cambios de los proveedores.""")]
        + estado["historial"]
        + [HumanMessage(content=estado["entrada_usuario"])]
    )
    return {"respuesta_final": limpiar_pensamiento(resp.content)}

# ───────────── ANALISIS — Investigador → Analista → Redactor ─────────────
def nodo_analisis(estado: EstadoAgente) -> dict:
    """Nodo de análisis en 3 pasos: Investigador (reúne datos con herramientas) → Analista
    (interpreta) → Redactor (redacta la respuesta final).
    """
    idi = instruccion_idioma(estado.get("idioma", "auto"))
    print("  [INVESTIGADOR] recopilando datos...")
    investigador = create_agent(
        model=crear_llm(temperature=0.2), tools=TOOLS_TARIFAS,
        system_prompt="""Eres un investigador de tarifas VoIP. Usa tus herramientas
para reunir datos reales (precios, routing, histórico) relevantes a la pregunta
ANTES de concluir nada. Responde en español, en puntos clave.""")
    investigacion = limpiar_pensamiento(investigador.invoke({
        "messages": [HumanMessage(content=f"Investiga con datos: {estado['entrada_usuario']}")]
    })["messages"][-1].content)

    print("  [ANALISTA] interpretando...")
    analisis = limpiar_pensamiento(crear_llm(temperature=0.4).invoke([
        SystemMessage(content="""Eres un analista de tarifas. A partir de los datos,
identifica tendencias, riesgos y oportunidades (proveedores caros/baratos, destinos
con alta variación, cambios relevantes). Prioriza los hallazgos. Responde en español."""),
        HumanMessage(content=f"Pregunta: {estado['entrada_usuario']}\n\n"
                              f"Datos recopilados:\n{investigacion}\n\nAnaliza y concluye."),
    ]).content)

    print("  [REDACTOR] redactando...")
    redaccion = limpiar_pensamiento(crear_llm(temperature=0.5).invoke([
        SystemMessage(content=f"""Eres {NOMBRE_AGENTE}. Convierte el análisis en una
respuesta final para el usuario. {idi}
{ESTILO}
Estructura: primero la conclusión; luego los hallazgos con su evidencia (cifras y nombres exactos)."""),
        HumanMessage(content=f"Pregunta original: {estado['entrada_usuario']}\n\n"
                              f"Análisis:\n{analisis}\n\nRedacta la respuesta final."),
    ]).content)
    return {"respuesta_final": redaccion}

# ───────────────────────── REPORTE (Pydantic) ─────────────────────────
def nodo_reporte(estado: EstadoAgente) -> dict:
    """Nodo de reporte ejecutivo: salida estructurada con Pydantic (ReporteEjecutivo) sobre los
    datos de datos_reporte (cambios de billing y de destinos con routing plan).
    """
    modelo_estructurado = os.getenv("GROQ_MODEL_ESTRUCTURADO", os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"))
    llm_estructurado = crear_llm(temperature=0.3, modelo=modelo_estructurado).with_structured_output(ReporteEjecutivo)
    datos = datos_reporte()
    idi = instruccion_idioma(estado.get("idioma", "auto"))
    prompt = ChatPromptTemplate.from_messages([
        ("system", """Eres el analista de 10TEL. Genera un reporte ejecutivo ENFOCADO SOLO EN:
1) CAMBIOS DE BILLING como movimientos de mercado (si varios proveedores cambiaron su esquema de billing, hacia cuál y en cuántos destinos).
2) CAMBIOS EN DESTINOS QUE TIENEN UN ROUTING PLAN (no Default).
Usa ÚNICAMENTE los datos entregados; NO inventes proveedores, destinos ni cifras.
Si una sección no tiene datos, dilo explícitamente. {idi} Estilo formal y conciso: frases cortas, cifras y nombres exactos, sin relleno ni emojis; cada punto debe ser accionable."""),
        ("human", "Solicitud: {solicitud}\n\nDatos del histórico de cambios:\n{datos}"),
    ])
    reporte: ReporteEjecutivo = (prompt | llm_estructurado).invoke({
        "solicitud": estado["entrada_usuario"], "datos": datos, "idi": idi})
    salida = f"REPORTE EJECUTIVO — Tarifas VoIP 10TEL\n\n{reporte.resumen_ejecutivo}\n"
    if reporte.alertas:
        salida += "\nALERTAS:\n" + "".join(f"  - [{a.area}] {a.descripcion}\n    -> {a.accion_recomendada}\n" for a in reporte.alertas)
    if reporte.oportunidades:
        salida += "\nOPORTUNIDADES:\n" + "\n".join(f"  - {o}" for o in reporte.oportunidades) + "\n"
    if reporte.recomendaciones:
        salida += "\nRECOMENDACIONES:\n" + "\n".join(f"  - {r}" for r in reporte.recomendaciones)
    return {"respuesta_final": salida}

# ───────────────────────── GRAFO ─────────────────────────
def construir_grafo():
    """Arma y compila el grafo LangGraph:
    START → coordinador → (informacion | analisis | reporte | conversacion) → END.
    """
    g = StateGraph(EstadoAgente)
    g.add_node("coordinador", nodo_coordinador)
    g.add_node("informacion", nodo_informacion)
    g.add_node("conversacion", nodo_conversacion)
    g.add_node("analisis", nodo_analisis)
    g.add_node("reporte", nodo_reporte)
    g.add_edge(START, "coordinador")
    g.add_conditional_edges("coordinador", router, {
        "informacion": "informacion", "analisis": "analisis",
        "reporte": "reporte", "conversacion": "conversacion"})
    for n in ("informacion", "analisis", "reporte", "conversacion"):
        g.add_edge(n, END)
    return g.compile()
