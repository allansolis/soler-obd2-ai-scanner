# Mejoras aplicadas y qué se puede agregar

> Estado de la herramienta tras esta sesión. Separa lo que **ya está hecho y
> probado** de lo que **se puede agregar**, con el límite honesto de cada
> pieza. Nada se declara terminado si no corre verde en el banco de pruebas.

---

## Lo que se construyó esta sesión (hecho y probado)

Trece commits, nueve módulos, ~81 aserciones en verde con `python tests/run_all.py`.

### Núcleo de diagnóstico (leer / diagnosticar / mapear)

| Módulo | Qué hace | Prueba |
|---|---|---|
| `backend/obd/elm327_transport.py` | Transporte UDS sobre ISO-TP con un ELM327; aprende la dirección de respuesta real (offset +0x60 Mercedes) | Contra el emulador ELM327 real |
| `backend/obd/discovery.py` | Sondea direcciones CAN y mapea los módulos vivos; identifica por DID estándar | 12/12 |
| `backend/obd/mb_modules.py` | 74 direcciones de diagnóstico (EZS, SAM, KOMBI, caja) + 27 DIDs del W204 | Extraído de fuentes MIT/CC |
| `backend/obd/odx_decoder.py` | Decodifica el diálogo crudo a señales con nombre y unidad, vía odxtools | 11/11 con PDX real |

### Mantenimiento con barreras (arreglar / resetear)

| Módulo | Qué hace | Barrera |
|---|---|---|
| `backend/obd/ecu_backup.py` | Punto de restauración por UDS 0x23, con hash, antes de escribir | `require_backup()` bloquea toda escritura sin red |
| `backend/obd/reset_manager.py` | Reinicio (0x11) y reset de adaptaciones (0x31) | Backup + voltaje + confirmación exacta + auditoría |
| `backend/obd/security_access.py` | Catálogo seed-key (IC204) sin copiar tablas sin licencia | Guarda de odómetro: rechaza bajar el km |
| `clear_dtcs` en `dtc.py` | Borra códigos | Confirmación exacta + voltaje mínimo |

### Optimización (la segunda mitad de la herramienta)

| Módulo | Qué hace | Prueba |
|---|---|---|
| `backend/optimization/accel.py` | Ranura de aceleración low-rank enchufable + banco de medición | 13/13 |
| `backend/optimization/anomaly.py` | Anomalías de telemetría: deriva, salto, oscilación, PCA | 13/13 |
| `backend/optimization/inverse_design.py` | Búsqueda de diseño inverso con baselines clásicos | 8/8 |
| `backend/optimization/estimation.py` | Distribución + riesgo de cola + convicción medida | 9/9 |

### Integración

- **MCP**: 19 herramientas para el agente (5 nuevas: anomalías, backup, reset, estimación, catálogo seed-key).
- **API**: router `/api/optimization/*` verificado con TestClient.
- **Frontend**: vista `OptimizationLab` en React, ruta `/optimization`.

---

## El principio que recorre todo: verificar antes de confiar

Cada pieza que acelera o toma un atajo **se niega a correr hasta demostrar que da el mismo resultado que la vía exacta**:

- `LowRankBackend` → `verify_against(numpy)` antes de usarse.
- `PluggableBackend` (diseño inverso) → `prove_against(baseline)`: solo se adopta si gana, medido.
- `EstimationEngine` → convicción **medida**, no declarada; se niega a inventar señal donde no la hay.

Es la disciplina de tu propio reporte de MiniQuant: *"la ventaja demostrada es capacidad, no un speedup medido."* Está codificada en las interfaces, no es una promesa.

---

## Lo que se puede agregar (ordenado por valor y claridad)

### Alto valor, camino claro

1. **`EcuMapReader` con A2L** — leer los mapas de la ECU por UDS 0x23 usando `pya2l` (parser abierto). Es el "mapeo de computadora" de verdad, leído del módulo. Falta solo el A2L del ME 9.7 del W204 (como el `.pdx`, vive en Xentry).
2. **Migrar el ISO-TP** de `strip_isotp` casero a `odxtools.isotp_state_machine`, que ya maneja control de flujo y multiframe probado. Menos código nuestro, más robusto.
3. **Diccionario de PID y fórmulas** mirando obdium como referencia (GPL: mirar, no copiar) para traducir lecturas crudas a magnitudes con unidad.
4. **Flasheo de mapas con barreras** — escribir una calibración optimizada a la ECU. El andamiaje ya existe (`flash_base.py`, `checksum_fixers.py`, `memory_map.py`); falta atarlo al transporte **detrás de backup + voltaje + confirmación**, como el reset. Es escritura pesada: la red de backup no es opcional ahí.

### Enchufable cuando traigas el código

5. **Kernel low-rank / TPU del MiniQuant** → entra en `accel.py` por `load_kernel()`. Debe pasar `verify_against()` y el benchmark mide el speedup real. Vive en la parte de optimización, no en el escáner.
6. **Herramienta cuántica de diseño inverso** → entra en `inverse_design.py` por `load_kernel()`. Debe ganarle al baseline con `prove_against()` para adoptarse.
7. **Toolkit de física para anomalías** (Hurst, espectro, PCA del reporte) → ya hay una primera versión en `anomaly.py`; se puede extender con los diagnósticos del reporte.

### Lo honesto sobre lo cuántico

El MiniQuant, leído su código, es **álgebra lineal de bajo rango sobre TPU vía JAX**, no computación cuántica. Acelera cargas de álgebra grande y comprimible — que existen en la optimización de mapas, no en el escáner. Las ranuras 5 y 6 están listas para recibirlo, con la condición de que **mida mejor** antes de adoptarse. No lo cataloguo como "aceleración cuántica" porque su propio reporte dice que el speedup a escala es pregunta abierta.

---

## Límites honestos que conviene tener presentes

- **El `.pdx` y el A2L del W204 no están** (ni en Drive ni públicos; viven en Xentry). Sin ellos, el decodificador y el lector de mapas funcionan en modo genérico. Con ellos, dan el salto completo.
- **El ELM327 clon** puede fallar en multiframe y control de flujo. Si el sondeo da puro timeout pero OBD-II genérico responde, el límite es el adaptador, no el código. Un OBDLink MX+ lo resuelve.
- **Escribir a la ECU siempre tiene riesgo.** Las barreras lo bajan mucho, pero flasheo y reset son de banco, con voltaje estable. La red de backup es lo que separa "reversible" de "ladrillo".
- **Las direcciones de módulo son de generaciones previas al W204.** Son candidatas de alta probabilidad; cada una se confirma sondeando tu carro.

---

## Y lo de siempre, porque importa

Todo esto es la herramienta. **Tu W204 sigue con el problema de voltaje** — el tablero se reinicia, no es la caja. Multímetro en los bornes mientras parpadea: ese número destraba el diagnóstico real, y ninguna de estas piezas lo reemplaza.
