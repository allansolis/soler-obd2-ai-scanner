# Extracción de repositorios — qué usar para el escáner Auto Soler

> Pasada sistemática por los 23 repositorios clonados. Para cada uno: qué
> pieza concreta sirve, cómo se usa, y la licencia que lo condiciona.
> La licencia manda: lo que es GPL contamina todo el proyecto si lo copiás;
> lo que es MIT/Apache se integra libre.

---

## Regla de oro: la licencia decide antes que la calidad

| Licencia | Repos | Qué podés hacer |
|---|---|---|
| **MIT / Apache 2.0** | odxtools, CarHackingTools, W203-canbus, ardep, go-mercedes-bot, obd2_development, vis | Integrar el código directo. Base del proyecto. |
| **CC BY-SA 4.0** | OBDb Mercedes-Benz-C-Class | Usar los **datos** con atribución; lo derivado va bajo la misma licencia. |
| **GPL** | obdium, ReDrive, litedash, OBD2_K-line_Reader/Library, ev3-scan | **Mirar, no copiar.** Copiar su código obliga a abrir todo el escáner. Sirven como referencia de algoritmo. |
| **Sin licencia / Reservados** | ic204, openStar, Vectune | No se puede usar el código. Solo catalogar la capacidad. |

---

## Lo que SÍ integramos (MIT / Apache / datos abiertos)

### 1. odxtools — el motor, y más de lo que creía
**MIT, oficial de Mercedes-Benz, 227 módulos Python.** Es la pieza central y resultó traer más de lo esperado:

- **`odxtools.isotp_state_machine`** — máquina ISO-TP completa (`IsoTpStateMachine`, `IsoTpActiveDecoder`). Significa que **no hace falta una librería ISO-TP aparte**: el reensamblado multiframe serio ya está acá, probado.
- **`odxtools.uds`** — helper con `sid_to_name()`, la enum completa `NegativeResponseCodes`, y `is_response_pending()` para manejar el 0x78. Reemplaza mi tabla de NRC hecha a mano.
- **CLI `snoop`** — decodifica tráfico UDS en vivo contra un archivo ODX.
- **CLI `decode` / `find` / `browse` / `compare`** — exploración de la base de diagnóstico.
- **`examples/somersault.pdx`** — ECU de demostración para probar toda la cadena **sin carro**.
- **Plantillas de los 9 formatos ODX** (`.odx-d`, `.odx-e`, `.odx-f` de flasheo, etc.).

**Cómo se usa:** `pip install odxtools`, y envolvés la respuesta cruda de `ELM327Transport` con su decodificador. Falta solo el `.pdx` del W204, que vive en Xentry.

### 2. OBDb/Mercedes-Benz-C-Class — los datos del W204
**CC BY-SA 4.0.** Cubre explícitamente el W204 2008-2014 (M272, 7G-Tronic). Ya extraídos a `mb_modules.py`: **27 DIDs** reales por servicio 0x22 (temperatura de radiador, nivel de tanque, presión de riel, odómetro en `hdr=60A`). Requiere atribución.

### 3. W203-canbus — el mapa de direcciones (ya extraído)
**MIT.** De aquí salieron las **74 direcciones de diagnóstico** (EZS 0x760, SAM, KOMBI, transmisión) y el hallazgo del offset +0x60. El `UDS_DIAG_2/` tiene además un flujo UDS real en C que sirve de referencia de secuencia. El `DAT_TRANSLATOR` son 12.665 líneas de señales CAN decodificadas: vale como diccionario de qué significa cada bit del bus.

### 4. CarHackingTools — arranque de banco
**MIT.** `toolinstall.sh` instala can-utils, SavvyCAN, Wireshark, SocketCAN de una. `MiscScripts/obd_info.py` y `CarInfo.py` son puntos de partida. Útil para el entorno de desarrollo, no para el producto.

### 5. ardep — sólo si hacés hardware
**Apache 2.0.** Firmware Zephyr + archivos KiCad de una placa CAN de desarrollo rápido. Guardado para la fase de hardware propio; hoy no se toca.

### 6. go-mercedes-bot / mercedes / vis — vehículo conectado (NO para el 2008)
**MIT.** Clientes de la Mercedes Connected Vehicle API (OAuth contra `api.mercedes-benz.com`). Solo sirven para autos conectados de fábrica (2016+). Tu W204 no aplica. Guardado para flota moderna.

---

## Lo que usamos SÓLO como referencia (GPL — mirar, no copiar)

### obdium — el más completo técnicamente
**Rust, GPL, 40 módulos / 13.956 líneas.** Tiene PID decodificados por sistema (`pid/engine.rs`, `fuel.rs`, `exhaust.rs`, `air.rs`, `sensors.rs`), un `dicts.rs` con ~900 entradas de diccionario, y tests rigurosos de DTC. **No se copia** (GPL contamina), pero es la mejor referencia de *fórmulas de conversión* y de qué PID existen. Lo que se saca es el conocimiento, no el código.

### ReDrive — UX de app OBD
**Dart/Flutter, GPL, 95 archivos.** Decodificadores de PID bien organizados y un patrón de polling limpio. Referencia de arquitectura de app móvil. GPL: no copiar.

### OBD2_K-line_Library / Reader — motores viejos
**Arduino, GPL.** `KLine_Protocol.h` implementa ISO9141 y el init a 5 baudios para ECU anteriores a CAN (pre-2008). Referencia si alguna vez querés cubrir carros muy viejos. GPL: referencia de secuencia, no copiar.

---

## Lo que sólo se cataloga (sin licencia)

### ic204 — seed-key del cluster W204
**Sin licencia — no vendorizable.** Catalogado en `security_access.py` con procedencia, procesador (NEC V850E1), niveles y 31 versiones de firmware. Las tablas **no se copian**; se enchufan desde afuera con `load_key_provider()` en el caso legítimo de reemplazo de cluster. La escritura de odómetro queda con guarda dura (rechaza bajar el km).

### openStar — arquitectura de referencia
**Sin licencia, ~2.100 líneas, el propio README dice "nonfunctional".** Vale como mapa de cómo se estructura una alternativa a DAS/Xentry (módulos hardware / diagnostics / filehandler para CBF/SMRD). No se copia.

---

## Descartados (no aplican al escáner)

Vectune (tuning de archivos, reservados), iFixAi (plataforma SaaS de otra cosa), litedash / ev3-scan / vehicle-info-card (apps de dashboard específicas), mercedes_car_info (app Flutter de consulta), lin_bus W213 / W124-webasto (hardware puntual de otros modelos), awesome-canbus (es el índice, no código — se guarda como mapa), foss (listas de licencias de Mercedes).

---

## Stack resultante

```
┌─ Fuente de datos ──────────────────────────────┐
│  ELM327Transport  ──►  somersault.pdx (demo)   │   ya anda
│                        .pdx del W204 (Xentry)   │   falta
├─ Transporte ───────────────────────────────────┤
│  odxtools.isotp_state_machine   (MIT)          │   reemplaza ISO-TP casero
├─ Protocolo ────────────────────────────────────┤
│  UDSDriver del repo + odxtools.uds (NRC, 0x78) │   ya anda
├─ Mapa del vehículo ────────────────────────────┤
│  mb_modules: 74 direcciones + 27 DIDs W204     │   ya integrado
│  discovery.py: sondeo con offset +0x60         │   ya integrado
├─ Decodificación ───────────────────────────────┤
│  odxtools.decode  +  referencia de fórmulas    │   siguiente paso
│  de obdium (mirar, no copiar)                  │
└─ Seguridad (caso de banco) ────────────────────┘
   security_access: catálogo + guarda de odómetro    ya integrado
```

## Próximos tres pasos concretos

1. **Capa `OdxDecoder`** sobre `ELM327Transport` usando `odxtools` con el `somersault.pdx` — se prueba toda la cadena sin carro, esta semana.
2. **Migrar el ISO-TP** de mi `strip_isotp` casero a `odxtools.isotp_state_machine`, que ya maneja control de flujo y multiframe de verdad.
3. **Diccionario de PID y fórmulas** mirando obdium como referencia (sin copiar), para traducir las lecturas a magnitudes con unidad.
