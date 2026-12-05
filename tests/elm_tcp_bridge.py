"""
Puente pty <-> TCP para probar el cliente OBD del teléfono (TypeScript)
contra el MISMO emulador ELM327 vendorizado que usa el stack Python.

Levanta el emulador sobre un pty y expone un socket TCP: lo que llega por TCP
se escribe al pty y lo que sale del pty se manda por TCP. Así el ELM327 WiFi
(que es TCP) queda simulado con el emulador real.

    python3.13 tests/elm_tcp_bridge.py [puerto]

Imprime "BRIDGE_READY <puerto>" cuando está escuchando.
"""
import os, sys, socket, threading, time, select

ROOT = "/home/user/allansolis/soler-obd2-ai-scanner"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "vendor", "ELM327-emulator"))

import elm  # noqa: E402


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 35000
    emu = elm.Elm(batch_mode=True)
    try:
        emu.scenario = "car"
    except Exception:
        pass
    pty = emu.get_pty()
    threading.Thread(target=emu.run, daemon=True).start()
    time.sleep(1.0)
    pty_fd = os.open(pty, os.O_RDWR | os.O_NONBLOCK)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(1)
    print(f"BRIDGE_READY {port}", flush=True)

    conn, _ = srv.accept()
    conn.setblocking(False)
    try:
        while True:
            r, _, _ = select.select([conn, pty_fd], [], [], 1.0)
            if conn in r:
                data = conn.recv(4096)
                if not data:
                    break
                os.write(pty_fd, data)
            if pty_fd in r:
                try:
                    out = os.read(pty_fd, 4096)
                    if out:
                        conn.sendall(out)
                except BlockingIOError:
                    pass
    finally:
        conn.close()
        emu.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
