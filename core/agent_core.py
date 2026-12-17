"""
core/agent_core.py — El agente de tarifas 10TEL, encapsulado como servicio.

Reúne el sistema en un servicio que FastAPI expone:
  - Memoria de conversación por sesión (buffer o window).
  - Herramientas deterministas (precios, routing, límites, histórico, anomalías).
  - Equipo multiagente para análisis (investigador → analista → redactor).
  - Salida estructurada con Pydantic (reporte ejecutivo).
  - Coordinador que decide el camino (LangGraph).

Patrón Singleton: una sola instancia se crea al arrancar el servidor y se
reutiliza en todas las peticiones.
"""

import os
from dotenv import load_dotenv
from langchain_community.chat_message_histories import ChatMessageHistory

from core.graph import construir_grafo
from core.tools import TOOLS_BASE

load_dotenv(override=True)

NOMBRE_AGENTE = os.getenv("AGENT_NAME", "Asistente")


class AgentService:
    """Servicio que encapsula el grafo del agente completo."""

    def __init__(self):
        """Inicializa el servicio: historiales por sesión, modelo/proveedor/memoria desde el
        entorno, y construye el grafo una sola vez.
        """
        self._historiales: dict[str, ChatMessageHistory] = {}
        self._modelo = os.getenv("GROQ_MODEL", os.getenv("OLLAMA_MODEL", "desconocido"))
        self._proveedor = os.getenv("LLM_PROVIDER", "groq")
        # Tipo de memoria: "buffer" (recuerda toda la conversación)
        # o "window" (solo los últimos N mensajes, ver MEMORY_WINDOW_SIZE)
        self._memory_type = os.getenv("MEMORY_TYPE", "buffer")
        self._window = int(os.getenv("MEMORY_WINDOW_SIZE", "8"))
        self._grafo = construir_grafo()
        print(f"✅ AgentService listo — {self._proveedor}/{self._modelo} · memoria={self._memory_type}")

    def _obtener_historial(self, session_id: str) -> ChatMessageHistory:
        """Devuelve (creando si hace falta) el historial de la sesión; en modo 'window' lo recorta
        a los últimos N mensajes.
        """
        if session_id not in self._historiales:
            self._historiales[session_id] = ChatMessageHistory()
        historial = self._historiales[session_id]
        if self._memory_type == "window" and len(historial.messages) > self._window:
            historial.messages = historial.messages[-self._window:]
        return historial

    def chat(self, mensaje: str, session_id: str = "default", idioma: str = "auto") -> dict:
        """Procesa un mensaje por el grafo completo del agente.

        El coordinador decide el camino: conversación, información (consultas con
        herramientas), análisis multiagente o reporte estructurado.
        Devuelve {respuesta, categoria, fuentes}.
        """
        historial = self._obtener_historial(session_id)

        estado_inicial = {
            "entrada_usuario": mensaje,
            "historial": historial.messages,
            "categoria": "",
            "respuesta_final": "",
            "fuentes": [],
            "idioma": idioma,
        }

        try:
            resultado = self._grafo.invoke(estado_inicial)
        except Exception as e:
            raise RuntimeError(f"Error en el agente: {e}")

        respuesta = resultado["respuesta_final"]
        historial.add_user_message(mensaje)
        historial.add_ai_message(respuesta)

        return {
            "respuesta": respuesta,
            "categoria": resultado.get("categoria", ""),
            "fuentes": resultado.get("fuentes", []),
        }

    def ejecutar_tarea(self, tarea: str, contexto: str = None, session_id: str = "default") -> dict:
        """Ejecuta una tarea específica con contexto opcional (POST /agent)."""
        entrada = tarea
        if contexto:
            entrada = f"Contexto: {contexto}\n\nTarea: {tarea}"
        return self.chat(entrada, session_id)

    def limpiar_sesion(self, session_id: str) -> bool:
        """Borra el historial de una sesión. Devuelve True si existía."""
        if session_id in self._historiales:
            del self._historiales[session_id]
            return True
        return False

    @property
    def nombre(self) -> str:
        """Nombre del agente (AGENT_NAME)."""
        return NOMBRE_AGENTE

    @property
    def proveedor(self) -> str:
        """Proveedor LLM activo (LLM_PROVIDER)."""
        return self._proveedor

    @property
    def modelo(self) -> str:
        """Modelo LLM activo."""
        return self._modelo

    @property
    def herramientas(self) -> list:
        """Nombres de las herramientas disponibles para el agente."""
        return [t.name for t in TOOLS_BASE]


# Instancia global (Singleton) — se crea una sola vez al arrancar el servidor
agente_service = AgentService()
