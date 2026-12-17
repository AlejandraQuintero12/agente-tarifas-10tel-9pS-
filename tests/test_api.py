"""Pruebas básicas de la API y de los motores deterministas (pytest + httpx).

El TestClient de FastAPI corre sobre httpx. No requiere clave de LLM: /health y la
lógica determinista no invocan al modelo.

Ejecutar desde la raíz del proyecto:  pytest
"""
from fastapi.testclient import TestClient
from main import app
from core import tarifas_motor as T

client = TestClient(app)


def test_health_ok():
    """GET /health responde 200 con estado 'ok' y datos del agente."""
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["agente"] and data["proveedor"]


def test_health_detail_lista_herramientas():
    """GET /health/detail incluye la lista de herramientas del agente."""
    r = client.get("/health/detail")
    assert r.status_code == 200
    assert isinstance(r.json()["herramientas"], list)


def test_frontend_se_sirve():
    """GET / devuelve la interfaz de chat (200)."""
    assert client.get("/").status_code == 200


def test_canon_independiente_del_orden_y_sinonimos():
    """El canónico de un destino unifica variantes de escritura (orden y M/RM -> MOBILE)."""
    assert T._canon("Colombia Mobile Comcel") == T._canon("COLOMBIA_M_COMCEL")
    assert T._canon("colombia comcel mobile") == T._canon("Colombia Mobile Comcel")


def test_norm_quita_acentos_y_simbolos():
    """La normalización quita acentos y símbolos y pasa AT&T -> ATT."""
    assert T._norm("AT&T México") == "ATT MEXICO"


def test_consulta_destino_inexistente():
    """Una consulta a un destino inexistente no revienta y avisa que no lo encontró."""
    out = T.consultar_tarifas(destino="destino_que_no_existe_zzz")
    assert "No encontré" in out
