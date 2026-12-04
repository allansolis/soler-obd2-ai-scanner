#!/usr/bin/env bash
# Prueba del cliente OBD del teléfono (TypeScript) contra el emulador real por TCP.
set -u
ROOT="/home/user/allansolis/soler-obd2-ai-scanner"
PORT="${BRIDGE_PORT:-35055}"
TMP="$(mktemp -d)"
cd "$ROOT" || exit 1

# 1. levantar el puente TCP<->emulador
python3.13 tests/elm_tcp_bridge.py "$PORT" > "$TMP/bridge.log" 2>&1 &
BRIDGE_PID=$!
# esperar a que anuncie estar listo
for _ in $(seq 1 30); do
  grep -q "BRIDGE_READY" "$TMP/bridge.log" 2>/dev/null && break
  sleep 0.2
done

# 2. compilar el test TS (sin el canal BLE, que necesita el plugin nativo)
npx --prefix frontend esbuild tests/elm327Client.test.ts \
  --bundle --platform=node --format=esm \
  --external:@capacitor-community/bluetooth-le \
  --outfile="$TMP/test.mjs" 2>"$TMP/build.log"
if [ $? -ne 0 ]; then
  echo "FALLA compilando el test:"; cat "$TMP/build.log"
  kill "$BRIDGE_PID" 2>/dev/null; rm -rf "$TMP"; exit 1
fi

# 3. correr
BRIDGE_PORT="$PORT" node "$TMP/test.mjs"
CODE=$?

kill "$BRIDGE_PID" 2>/dev/null
rm -f "$ROOT/elm.log"
rm -rf "$TMP"
exit $CODE
