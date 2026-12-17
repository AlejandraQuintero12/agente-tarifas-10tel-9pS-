# Checklist de entrega — Agente de Tarifas 10TEL

Proyecto Integrador · MADSI — Universidad Santo Tomás

## Requisitos de documentación y despliegue

| # | Requisito | Estado | Dónde |
|---|---|---|---|
| 1 | Documentación interna (docstrings y comentarios) | ✅ | Docstrings en todos los módulos: `core/`, `routes/`, `models/`, `s6_llm_factory.py` |
| 2 | Diagrama de arquitectura | ✅ | `docs/arquitectura_10tel.drawio` (draw.io), `docs/arquitectura.md` (Mermaid), `docs/infra_stack_10tel.png` |
| 3 | Guía de despliegue (Procfile, railway.toml, variables, pasos) | ✅ | `docs/DESPLIEGUE.md` + sección en `README.md` |
| 4 | Pruebas (`tests/` con pytest) | ✅ | `tests/test_api.py` (6 pruebas: API + lógica determinista) |
| 5 | Formato de respuesta del agente (esquema JSON + Pydantic) | ✅ | `README.md` → "Formato de respuesta del agente"; `models/schemas.py` |
| 6 | Licencia y créditos | ✅ | `LICENSE` (uso interno 10TEL) + `README.md` → Licencia y Créditos |
| 7 | PDF de la presentación | ✅ | Presentación de 12 diapositivas (Gamma) — exportable a PDF |
| 8 | Enlace a la aplicación Railway | ✅ | `README.md` (App en vivo) — https://agente-tarifas-10tel-production.up.railway.app/ |
| 9 | Checklist de entrega | ✅ | Este documento |

## Requisitos funcionales del agente (rúbrica)

| Requisito | Estado | Dónde |
|---|---|---|
| Grafo coordinador + roles (investigador → analista → redactor) | ✅ | `core/graph.py` (nodo_coordinador, nodo_analisis) |
| Memoria de conversación | ✅ | `core/agent_core.py` (historial por sesión, buffer/window) |
| Herramientas del agente | ✅ | `core/tools.py` (precios, routing, límites, histórico, anomalías) |
| 3 tipos de consulta (información / análisis / reporte) | ✅ | `core/graph.py` (nodos informacion/analisis/reporte) |
| Respuesta estructurada (Pydantic) | ✅ | `core/structured.py` (ReporteEjecutivo) |
| Despliegue en la nube | ✅ | Railway (ver `docs/DESPLIEGUE.md`) |
| Documentación (README + diagramas + informe) | ✅ | `README.md`, `docs/` (arquitectura, informe, loop, infraestructura) |

## Entregables en `docs/`

- `README.md` — documentación principal.
- `docs/arquitectura.md` — diagramas Mermaid (grafo, sistema, loop de datos).
- `docs/arquitectura_10tel.drawio` — diagrama editable (draw.io).
- `docs/infra_stack_10tel.png` — diagrama de infraestructura/stack.
- `docs/grafo_agente_10tel.png`, `docs/loop_datos_10tel.png` — imágenes de apoyo.
- `docs/DESPLIEGUE.md` — guía de despliegue.
- `docs/Informe_Proyecto_10TEL.docx` — informe de 2 páginas.
- `docs/CHECKLIST_ENTREGA.md` — este checklist.
- `LICENSE` — licencia de uso interno.
