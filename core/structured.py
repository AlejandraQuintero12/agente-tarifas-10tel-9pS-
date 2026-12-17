"""core/structured.py — Esquemas Pydantic para la salida estructurada (reporte)."""
from typing import List
from pydantic import BaseModel, Field

class Alerta(BaseModel):
    """Una alerta o riesgo detectado en las tarifas."""
    area: str = Field(description="Ámbito afectado: proveedor, destino, routing, billing, etc.")
    descripcion: str = Field(description="Descripción concreta del riesgo o alerta de tarifas")
    accion_recomendada: str = Field(description="Acción concreta recomendada")

class ReporteEjecutivo(BaseModel):
    """Reporte ejecutivo estructurado de tarifas VoIP (10TEL)."""
    resumen_ejecutivo: str = Field(description="Resumen de los cambios/estado de tarifas en 2-3 oraciones")
    alertas: List[Alerta] = Field(default_factory=list, description="Alertas o riesgos detectados")
    oportunidades: List[str] = Field(default_factory=list, description="Oportunidades comerciales (proveedores competitivos, destinos para renegociar)")
    recomendaciones: List[str] = Field(default_factory=list, description="Recomendaciones priorizadas")
