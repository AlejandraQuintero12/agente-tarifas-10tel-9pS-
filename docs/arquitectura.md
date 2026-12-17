# Arquitectura del Agente de Tarifas 10TEL

## 1. Grafo de agentes (LangGraph)

```mermaid
flowchart TD
    START([Usuario]) --> C{coordinador<br/>clasifica intención}
    C -->|precios, routing,<br/>límites, histórico, anomalías| INFO[informacion<br/>agente + 5 herramientas]
    C -->|analizar, comparar,<br/>investigar a fondo| ANA[analisis<br/>Investigador → Analista → Redactor]
    C -->|informe ejecutivo<br/>estructurado| REP[reporte<br/>salida Pydantic]
    C -->|saludos, ayuda| CONV[conversacion]
    INFO --> END([Respuesta])
    ANA --> END
    REP --> END
    CONV --> END

    INFO -.usa.-> T[tarifas_motor.py<br/>determinista]
    ANA -.usa.-> T
    REP -.usa.-> T
```

### Herramientas del nodo `informacion`
- `consultar_tarifas` — precios por destino (más barato / más caro / rango / proveedor)
- `verificar_routing` — routing por destino o routing plan (prioridad vs %)
- `consultar_limites` — límites diarios/mensuales en segundos y minutos
- `consultar_historico` — cambios de tarifa recientes
- `detectar_anomalias` — cambios atípicos y precios fuera de rango

## 2. Arquitectura del sistema

```mermaid
flowchart LR
    U[Interfaz web 10TEL] --> API[FastAPI / main.py]

    subgraph Rutas
      API --> CH[/chat, /agent/]
      API --> PR[/procesar/]
      API --> ST[/stats/]
      API --> HE[/health, /descargar/]
    end

    CH --> G[graph.py<br/>grafo de agentes]
    G --> TOOLS[tools.py]
    TOOLS --> TM[tarifas_motor.py]
    PR --> PP[procesar_pl.py] --> MV[mvts_rate_changes.py]
    ST --> SM[stats_motor.py]
    SM --> TM

    subgraph Datos MVTS
      BASE[(base_consulta.parquet)]
      HIST[(historico_tarifas.csv)]
      IDX[(destinos_index.csv)]
      RP[(routing_plans.csv)]
    end

    TM --> BASE
    TM --> HIST
    TM --> IDX
    TM --> RP
    SM --> BASE
    MV --> DP[(dial_peer_*.csv<br/>solo local)]
```

## 3. Principio de diseño: LLM coordina, código decide

El LLM **nunca** produce cifras. Su rol es: clasificar la intención, hacer las preguntas
guiadas, elegir la herramienta correcta y redactar la respuesta en lenguaje natural. **Todos
los números** (tarifas, routing, límites, variaciones, márgenes, ahorros) los calcula código
Python determinista (`tarifas_motor.py`, `stats_motor.py`, `mvts_rate_changes.py`) directamente
sobre los datos reales de MVTS. Esto elimina las alucinaciones de precios, el riesgo crítico en
operaciones de tarifas.

## 4. Loop de datos: la operación determinista alimenta al agente

El "cambio de tarifas" es determinista, pero **produce un análisis de cambios** (el RESUMEN)
y ese resultado actualiza la base y el histórico, que son la materia prima del agente
conversacional. No son mundos separados: forman un ciclo.

```mermaid
flowchart TB
    subgraph FILES["Operaciones con archivos (determinista)"]
      PL[PL del proveedor] --> CT[cambio de tarifas<br/>mvts_rate_changes]
      CT --> OUT[OPEN + CLOSE<br/>cargar a MVTS]
      CT --> RES[RESUMEN de cambios<br/>análisis: billing/precio/<br/>códigos/destinos + alertas RP]
      STA[Stats del switch] --> AT[análisis de tráfico<br/>stats_motor] --> RUT[rutas más baratas]
    end
    OUT --> APL[aplicar_cambios]
    RES --> APL
    APL --> BASE[(base_consulta.parquet)]
    APL --> HIST[(historico_tarifas.csv)]
    BASE -->|alimenta| G[Agente conversacional<br/>grafo: info / análisis / reporte]
    HIST -->|alimenta| G
    BASE -->|compara| AT
```

**Lectura**: un PL entra → el cambio determinista genera los archivos de carga y el análisis
de qué cambió → `aplicar_cambios` actualiza la base y el histórico → el agente ya puede
consultar los precios nuevos, analizarlos, reportarlos y detectar anomalías sobre ellos.
