# Conexión al vehículo — guía de uso

Cómo usar el escáner con el conector ELM327 pegado al carro, desde la
computadora. Un solo comando.

## Lo básico

```bash
# Autodetecta el adaptador (USB) y escanea
python soler_scan.py

# Puerto explícito
python soler_scan.py --port /dev/ttyUSB0      # USB en Linux
python soler_scan.py --port /dev/rfcomm0      # Bluetooth en Linux
python soler_scan.py --port COM5              # Windows

# Además de leer, ofrecer borrar los códigos (pide confirmación)
python soler_scan.py --clear

# Sondear los módulos Mercedes (W204): EZS, SAM, KOMBI, caja...
python soler_scan.py --modules

# Salida JSON (para la app o el agente)
python soler_scan.py --json
```

## Qué hace, en orden

1. **Conecta** al adaptador (USB / Bluetooth / WiFi).
2. **Lee el voltaje.** Si está bajo, avisa: un diagnóstico con el voltaje
   caído no es fiable — es justo la falla del W204.
3. **Lee el VIN.**
4. **Escanea los códigos** (almacenados, pendientes, permanentes) con
   descripción en español y datos del momento de la falla.
5. **Lee los sensores en vivo** (RPM, velocidad, acelerador, carga...).
6. Con `--clear`, **ofrece borrar** (pide la frase exacta; no borra solo).
7. Con `--modules`, **sondea los módulos** propios de Mercedes.

Todo es de solo lectura salvo `--clear`, que exige confirmación.

## Conexión por Bluetooth (ELM327 azul)

El adaptador de la foto es Bluetooth. Pasos en Linux:

```bash
# 1. Encender el carro (llave en posición 2) y el adaptador pegado al puerto OBD.
# 2. Emparejar
bluetoothctl
  scan on                      # busca; el ELM327 aparece como "OBDII" o "V-LINK"
  pair  <MAC>                  # el PIN suele ser 1234 o 0000
  trust <MAC>
  quit
# 3. Crear el puerto serie sobre Bluetooth
sudo rfcomm bind rfcomm0 <MAC>
# 4. Escanear
python soler_scan.py --port /dev/rfcomm0
```

En **Windows**: emparejar desde Configuración → Bluetooth (PIN 1234), anotar
el puerto COM saliente que se crea, y usar `--port COMx`.

En **Mac**: los ELM327 Bluetooth clásicos (no BLE) a veces no exponen puerto
serie; conviene el adaptador WiFi o uno USB.

> **Nota sobre el adaptador clon:** el ELM327 azul barato funciona para leer
> OBD-II genérico y para el sondeo básico, pero puede fallar en multiframe y
> control de flujo. Si `--modules` da puro timeout pero el escaneo normal
> responde, el límite es el adaptador, no el software. Un OBDLink MX+ lo
> resuelve.

## Modo JSON (para la interfaz y el agente)

`--json` imprime un objeto con `connected`, `port`, `protocol`, `voltage`,
`vin`, `dtcs`, `sensors` (y `modules` con `--modules`). Para borrar en modo
JSON, pasar la frase exacta:

```bash
python soler_scan.py --json --clear --confirm "BORRAR CODIGOS"
```

## El ciclo completo (protocolos)

Más allá del escaneo suelto, el framework de protocolos corre el ciclo
estructurado **diagnosticar → respaldar la ECU → corregir → verificar**, con
la regla de que nada se escribe sin un backup verificado del módulo. Los
protocolos incluidos: salud eléctrica, prueba de sensores, prueba de módulos,
ignición, ABS/ESP, transmisión y corrección de códigos. Ver
`backend/obd/protocol_library.py`.
