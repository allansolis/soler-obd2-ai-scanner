# 30 mejoras para el escáner y el mapeo de ECU

Lista de mejoras concretas, divididas entre el **escáner/diagnóstico** y el
**mapeo de computadoras (tuning)**. Cada una dice qué hace y por qué suma.
Marco con *(base: X)* las que se apoyan en algo que ya existe en el repo.

---

## A. Conexión y hardware (escáner)

1. **Auto-descubrir el adaptador.** Escanear puertos COM y hacer ping a las IP
   típicas de ELM327 WiFi (192.168.0.10, 192.168.4.1, 10.0.0.1) y mostrar una
   lista para elegir — sin escribir el COM/IP a mano. *(base: routes_connect)*
2. **Reintento robusto para adaptadores baratos.** Timeouts adaptativos,
   control de flujo ISO-TP y reintento de multiframe: los clones fallan justo
   ahí. *(base: elm327_transport)*
3. **Autodetección de velocidad/protocolo** con prueba rápida de cada protocolo
   OBD y memoria del que funcionó para ese carro.
4. **Indicador de calidad del enlace** (latencia, tramas perdidas) para saber si
   un "timeout" es del adaptador o del carro.

## B. Lectura y diagnóstico

5. **Streaming en vivo por WebSocket** en la pantalla Conector: gráficos en
   tiempo real de RPM, voltaje, temperatura — no solo una foto. *(base: ws/sensors)*
6. **Freeze frame completo** mostrado junto a cada DTC (condiciones del momento
   de la falla). *(base: dtc.py)*
7. **Monitores de readiness** (emisiones): qué monitores están completos — clave
   para pasar la RTV/inspección.
8. **Historial y tendencias.** Guardar cada escaneo con fecha en SQLite y
   graficar la evolución (ver si el voltaje empeora semana a semana). *(base: database/db)*
9. **Grabadora de viaje + anomalías.** Loguear sensores en un manejo y marcar
   anomalías automáticamente. *(base: optimization/anomaly)*
10. **Prueba de actuadores** (relés, ventiladores, bomba) por UDS RoutineControl,
    con confirmación — para diagnosticar sin desarmar.

## C. Específico Mercedes W204 / M272

11. **Mapa de módulos del carro.** Sondear EZS/EIS, SAM delantero/trasero,
    KOMBI, caja 7G, ABS/ESP, airbag con el offset +0x60 y mostrarlos en un
    diagrama del auto. *(base: discovery.py, mb_modules)*
12. **DTCs propietarios por módulo** (UDS 0x19 ReadDTCInformation), no solo los
    genéricos P/C/B/U.
13. **Traducción ODX/PDX de Mercedes** para DIDs y DTCs propietarios → texto
    claro. *(base: odx_decoder)*
14. **SecurityAccess (seed-key) por módulo** antes de leer/escribir donde haga
    falta, con verificación. *(base: security_access, seed_key_catalog)*
15. **Diagnóstico del "no arranca + parpadeo".** Árbol guiado: voltaje → EIS/
    inmovilizador → señal de la llave → relés, con la IA proponiendo el próximo
    test. *(base: protocol_library, tu caso real)*
16. **Lectura de adaptaciones del EIS/ISM** (estado del inmovilizador y la llave)
    — directamente relacionado con que el carro no da marcha.

## D. Seguridad y backups

17. **Backup obligatorio antes de todo write**, con SHA-256 y versionado, y
    confirmación visual en la interfaz. *(base: ecu_backup)*
18. **Punto de restauración exportable** a archivo, para sacar el respaldo fuera
    de la laptop. *(base: ecu_backup)*
19. **Barrera dura de voltaje** (<12 V aborta cualquier reset/escritura) aplicada
    a todo el flujo, no solo al escaneo.
20. **Auditoría firmada** de cada escritura (qué, cuándo, con qué confirmación).
    *(base: reset_manager)*

## E. IA y automatización

21. **Protocolos automáticos con un botón** desde la interfaz (encendido, apagado,
    sensores, módulos, transmisión, ABS). *(base: protocols, protocol_library)*
22. **Explicación IA de cada DTC**: causa probable + costo estimado + pasos, con
    tu base de 248 DTCs. *(base: expert_knowledge.json)*
23. **Priorización causa-efecto.** Ordenar fallas por gravedad y relación (ej.
    todos los U-codes derivan del voltaje caído).
24. **Estimación de probabilidad de causa raíz** conectada a los síntomas reales.
    *(base: optimization/estimation)*

## F. Interfaz / UX

25. **Informe PDF compartible** del diagnóstico (voltaje, DTCs, sensores,
    recomendaciones) para guardar o mandar al mecánico.
26. **Asistente paso a paso en la interfaz** que detecta el SO y te guía a
    conectar tu adaptador, sin terminal (como la guía manual, pero adentro).
27. **Multi-idioma (ES/EN)** en toda la interfaz.

## G. Mapeo de computadoras (tuning)

28. **Identificación de la ECU** (fabricante, HW/SW number, calibración) por UDS
    0x22 — saber exactamente qué ME9.7 del M272 tenés antes de tocar nada.
    *(base: ecu_identifier)*
29. **Importador de A2L (ASAM).** Parsear el A2L del ME9.7 para ubicar los mapas:
    nombres, ejes, direcciones, factores. Es la base de todo tuning serio y es
    estándar abierto. *(base: pya2l, estándar A2L)*
30. **Visor/editor de mapas 2D/3D** con ejes reales desde el A2L (inyección,
    avance, límite de torque) — como WinOLS pero propio. *(base: MapEditor)*

### Extras de tuning (bonus, misma línea que la #28–30)
- **Corrección automática de checksum** tras editar un mapa (Bosch/Siemens): sin
  checksum válido, la ECU rechaza el flasheo. *(base: checksum_fixers)*
- **Soporte DAMOS** para nombrar/comentar los mapas automáticamente.
- **Perfiles de etapa (Stage 1 seguro)** con límites de seguridad y **simulación
  antes de escribir**. *(base: inverse_design, estimation, tuning/safety-check)*
- **Comparar dos calibraciones** (original vs modificada) visualmente (diff de mapas).
- **Lectura/escritura de memoria por UDS** (0x23/0x3D) con el flujo seguro
  completo: backup → editar → checksum → escribir → verificar; de solo-lectura
  hasta validar todo. *(base: uds_driver, flash_orchestrator)*

---

## Orden sugerido (qué primero)

1. **Ahora que llegan los adaptadores:** #1 (auto-descubrir), #5 (vivo), #8
   (historial) — hacen el escaneo diario cómodo.
2. **Para tu falla real:** #15 + #16 (no arranca/parpadeo + EIS) — van directo a
   por qué no da marcha.
3. **Diagnóstico profundo Mercedes:** #11, #12, #13, #14.
4. **Antes de cualquier tuning:** #17–#20 (seguridad) y #28 (identificar la ECU).
5. **Mapeo:** #29 (A2L) → #30 (editor) → checksum → simulación → escritura.

> Regla de oro: todo lo de escritura/tuning entra **después** de que el flujo de
> solo-lectura esté 100% validado con el carro real, y siempre con backup
> verificado + barrera de voltaje.
