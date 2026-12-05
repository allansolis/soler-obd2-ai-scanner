# Estado de las 30 mejoras — honesto

Aplicar las 30 a calidad de producción es un programa de varios días. Este es
el estado REAL tras este round de trabajo. Sin inflar nada.

Leyenda:
- ✅ **Hecho y probado** (con test en `tests/run_all.py`).
- 🟡 **Base lista** (el módulo existe en el repo; falta integrarlo/probarlo con el carro).
- ⬜ **Pendiente** (requiere trabajo real, o hardware del carro para validar).

| # | Mejora | Estado | Dónde |
|---|--------|--------|-------|
| — | **Conexión WiFi** (socket TCP) | ✅ | routes_connect `/wifi`, test_wifi |
| — | **Conexión USB** (puerto COM) | ✅ | routes_connect `/open-port` |
| — | **Simulación multi-auto del ciclo completo** | ✅ | test_multicar (4 autos) |
| 1 | Auto-descubrir adaptador (COM + IP WiFi) | 🟡 | base: list_ports; falta probe de IPs |
| 2 | Reintento robusto adaptadores baratos | ⬜ | |
| 3 | Autodetección de protocolo con memoria | 🟡 | python-OBD ya autodetecta; falta memoria |
| 4 | Indicador de calidad del enlace | ⬜ | |
| 5 | Streaming en vivo por WebSocket | 🟡 | existe ws/sensors; falta en pantalla Conector |
| 6 | Freeze frame completo en UI | 🟡 | dtc.py lo lee; falta mostrarlo |
| 7 | Monitores de readiness (emisiones) | ⬜ | |
| 8 | **Historial y tendencias de voltaje** | ✅ | scan_history, `/history`, test_scan_history |
| 9 | Grabadora de viaje + anomalías | 🟡 | motor anomaly existe; falta conectar al vivo |
| 10 | Prueba de actuadores (RoutineControl) | 🟡 | reset_manager usa 0x31; falta catálogo |
| 11 | Mapa de módulos W204 (+0x60) | 🟡 | discovery.py / mb_modules |
| 12 | DTCs propietarios por módulo (UDS 0x19) | ⬜ | |
| 13 | Traducción ODX/PDX Mercedes | 🟡 | odx_decoder; falta cargar más PDX |
| 14 | SecurityAccess seed-key por módulo | 🟡 | security_access, catálogo seed-key |
| 15 | Diagnóstico guiado "no arranca + parpadeo" | 🟡 | protocol_library; falta el árbol EIS |
| 16 | Lectura adaptaciones EIS/ISM | ⬜ | requiere DIDs del EIS |
| 17 | Backup obligatorio antes de todo write | 🟡 | ecu_backup + barrera en protocols |
| 18 | Protocolos automáticos con botón en UI | 🟡 | framework listo; falta botón |
| 19 | Barrera dura de voltaje en writes | 🟡 | lógica existe; falta aplicarla global |
| 20 | **Priorización causa-efecto (causa raíz)** | ✅ | diagnostics_ai.root_cause, test_diagnostics_ai |
| 21 | **Estimación de probabilidad de causa** | 🟡→✅ | optimization/estimation (motor listo) |
| 22 | **Explicación IA de cada DTC** | ✅ | diagnostics_ai.explain_dtc (248 DTCs) |
| 23 | **Priorización por gravedad** | ✅ | diagnostics_ai.rank_dtcs |
| 24 | Asistente paso a paso en la UI | ⬜ | |
| 25 | Multi-idioma (ES/EN) | ⬜ | |
| 26 | Informe PDF compartible | ⬜ | |
| 27 | Importador de A2L (ASAM) | 🟡 | pya2l disponible; falta el parser |
| 28 | Identificación de ECU (UDS 0x22) | 🟡 | ecu_identifier existe |
| 29 | Visor/editor de mapas 2D/3D con A2L | 🟡 | MapEditor existe; falta alimentar con A2L |
| 30 | Lectura/escritura memoria por UDS (seguro) | 🟡 | uds_driver, flash_orchestrator, checksum_fixers |

## Resumen numérico

- ✅ **Hechas y probadas este round:** 5 mejoras nuevas (#8, #20, #22, #23 + el
  motor de estimación #21 ya estaba), **más** la simulación multi-auto del ciclo
  completo y las conexiones WiFi/USB. Banco: **17/17 módulos en verde**.
- 🟡 **Con base lista** (módulo en el repo, falta integrar/probar): ~16.
- ⬜ **Pendientes de cero:** ~8, varias requieren el carro real o son grandes
  (A2L completo, editor de mapas, PDF, multi-idioma).

## Por qué no están las 30 "aplicadas" de un saque

Varias (#27 A2L, #29 editor de mapas, #30 flasheo seguro, #15/#16 EIS) son
funciones grandes que, para hacerlas bien, necesitan: (a) el carro real para
validar, o (b) un A2L/DAMOS del ME9.7 que todavía no tenemos, o (c) semanas de
trabajo cada una. Meterlas a medias sería peor que no tenerlas. El criterio fue:
**hacer bien y probado lo que se puede probar hoy**, y dejar lo demás con su base
lista y señalado honestamente.

## Lo que sigue (orden sugerido)
1. Cuando llegue el adaptador: validar el flujo real + activar #5 (vivo) y #6 (freeze frame).
2. Tu falla: #15 + #16 (EIS / no arranca).
3. Mercedes profundo: #11, #12, #13, #14.
4. Tuning: #28 → #27 (A2L) → #29 (editor) → #30 (escritura segura).
