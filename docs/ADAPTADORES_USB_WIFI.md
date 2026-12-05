# Conectar con los adaptadores USB y WiFi — guía lista para cuando lleguen

Los dos adaptadores (USB y WiFi) ya están **soportados y probados** en la
herramienta. Ninguno necesita emparejar Bluetooth en Windows (que fue el
problema del clon azul). Acá están los pasos para cada uno.

Arrancás igual siempre:
```bash
cd ~/soler-obd2-ai-scanner
git pull
python scan_server.py        # si el 8000 está ocupado: SOLER_PORT=8010 python scan_server.py
```
Abrí **http://localhost:8000** (o el puerto que hayas usado) → menú **"Conector"**.

---

## 🔌 Adaptador USB

El más simple y confiable en Windows. Aparece como un puerto **COM** directo.

1. **Enchufá** el adaptador USB al carro (OBD) y el cable USB a la laptop. Llave en **posición 2**.
2. **Driver del chip** (si Windows no lo reconoce solo): la mayoría usan chip
   **CH340**, algunos **CP2102** o **FTDI**. Si en el paso 3 no aparece ningún
   COM nuevo, instalá el driver del chip (viene en el CD/caja, o se baja del
   fabricante). Casi siempre es **CH340**.
3. **Encontrá el COM** (en Git Bash o PowerShell):
   ```bash
   python -m serial.tools.list_ports -v
   ```
   Buscá algo tipo `COM5  USB-SERIAL CH340`.
4. En la interfaz → **"Conector"** → bloque **"USB o puerto COM"** → escribí tu
   `COMx` → **Conectar** → **Escanear el carro**.

---

## 📶 Adaptador WiFi

El adaptador **crea su propia red WiFi**. La PC se une a esa red y la
herramienta habla por ella (no necesita emparejar nada).

1. **Enchufá** el adaptador WiFi al OBD. Llave en **posición 2** (se le prende una luz).
2. En Windows → **WiFi** → conectate a la red del adaptador. Suele llamarse
   **`WiFi_OBDII`**, **`V-LINK`** o similar. Si pide contraseña, suele ser
   `12345678` (viene en el manual del adaptador).
   > Ojo: mientras estés en esa red, la laptop **no tiene internet** (es normal;
   > el adaptador no da internet). Para el diagnóstico no hace falta.
3. En la interfaz → **"Conector"** → bloque **"WiFi"**:
   - **IP:** normalmente `192.168.0.10` (algunos usan `192.168.1.5` o `10.0.0.1` — mirá el manual).
   - **Puerto:** normalmente `35000` (algunos `35001`).
   - **Conectar** → **Escanear el carro**.

---

## Qué ves al conectar (cualquiera de los dos)

- **Voltaje** (lo primero en tu W204): rojo si < 11.5 V = la falla del parpadeo.
- **VIN**, **protocolo** (CAN), **códigos de falla** con descripción en español,
  **sensores en vivo**.
- Para **borrar códigos**: hay que escribir la frase exacta (barrera de seguridad).
  No se borra solo. Y el borrado no arregla la causa: primero resolvemos el voltaje.

## Si algo falla
- **WiFi "sin respuesta OBD"** → asegurate de que la laptop esté **unida a la red
  del adaptador** (no a tu WiFi de casa), y probá la IP/puerto del manual.
- **USB "no se pudo abrir OBD en COMx"** → COM equivocado, o falta el driver del
  chip (instalá CH340), o el carro sin contacto.
- Pasame lo que diga la pantalla y lo afinamos.

> Nota técnica: el WiFi se conecta por `socket://IP:puerto` (python-OBD lo
> soporta nativo); el USB por el puerto COM del sistema. Ambos caminos están
> probados contra el emulador en el banco de pruebas (`tests/run_all.py`).
