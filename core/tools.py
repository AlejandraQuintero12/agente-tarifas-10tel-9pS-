"""
core/tools.py — Herramientas del agente de tarifas VoIP.
El modelo SOLO interpreta la pregunta y redacta; los cálculos los hace Python.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from langchain_core.tools import tool
from core import tarifas_motor as M

@tool
def consultar_tarifas(destino: str = "", proveedor: str = "", max_tarifa: float = None,
                      min_tarifa: float = None, mas_barato: bool = False, mas_caro: bool = False, incluir_eur: bool = False) -> str:
    """Consulta precios de tarifas de los proveedores hacia un destino.
    Úsala para: precio de un proveedor a un destino, qué proveedores están por
    debajo/encima de un valor, cuál es el más barato, comparar proveedores.
    destino: nombre del destino (ej. 'Colombia Mobile Comcel', da igual el orden
    o la escritura). proveedor: filtra por un proveedor. max_tarifa/min_tarifa:
    límites de precio en moneda del proveedor. mas_barato=True: solo el más barato;
    mas_caro=True: solo el más caro.
    Por defecto EXCLUYE proveedores en euros (EUR); pon incluir_eur=True solo si el usuario pide ver los EUR."""
    return M.consultar_tarifas(destino or None, proveedor or None, max_tarifa, min_tarifa, barato=mas_barato, mas_caro=mas_caro, incluir_eur=incluir_eur)

@tool
def verificar_routing(destino: str = "", proveedor: str = "", plan: str = "", solo_con_routing: bool = False,
                      solo_con_limite: bool = False) -> str:
    """Verifica la configuración de routing de un destino/proveedor: si tiene un
    routing distinto al Default, su prioridad, si tiene routing por porcentaje, y
    si tiene límite de segundos (y su periodo diario/mensual).
    solo_con_routing=True muestra solo los que tienen plan distinto a Default.
    plan: nombre de un routing plan para ver qué destinos/proveedores lo usan.
    La prioridad va de 0 a 5000 (mayor = más prioritario); routing_% = SI indica reparto por porcentaje.
    solo_con_limite=True muestra solo los que tienen límite configurado."""
    return M.verificar_routing(destino or None, proveedor or None, plan=plan or None, solo_routing=solo_con_routing, solo_limite=solo_con_limite)

@tool
def consultar_historico(destino: str = "", proveedor: str = "", tipo: str = "",
                        dias: int = None, resumen: bool = False) -> str:
    """Consulta el histórico de cambios de tarifas: qué cambió, qué subió o bajó,
    cómo se comportó un destino/proveedor en el tiempo, mayores variaciones.
    tipo: 'AUMENTO' o 'BAJA' para filtrar. dias: solo cambios de los últimos N días.
    resumen=True da un resumen por proveedor (nº de subidas/bajas y variación media)."""
    return M.consultar_historico(destino or None, proveedor or None, tipo or None, dias, resumen=resumen)

@tool
def consultar_limites(destino: str = "", proveedor: str = "") -> str:
    """Consulta los límites de tráfico de un destino: el periodo (diario/mensual) y
    el límite en segundos Y en minutos. Úsala cuando pregunten por límites o topes de un destino."""
    return M.consultar_limites(destino or None, proveedor or None)

@tool
def detectar_anomalias(destino: str = "", proveedor: str = "", ultimas: bool = False, umbral_pct: int = 50) -> str:
    """Detecta anomalías en las tarifas (cambios con variación >= umbral_pct y precios fuera de
    rango por destino). Elige el ámbito según lo que pida la persona:
    - ultimas=True -> solo las últimas tarifas cargadas
    - proveedor="NOMBRE" -> un proveedor específico
    - destino="PAIS ..." -> un destino (además marca precios fuera de rango)
    Si no indica ámbito, revisa todo el histórico."""
    return M.detectar_anomalias(destino or None, proveedor or None, ultimas, umbral_pct)

TOOLS_TARIFAS = [consultar_tarifas, verificar_routing, consultar_limites, consultar_historico, detectar_anomalias]

TOOLS_BASE = TOOLS_TARIFAS  # alias para agent_core
