# App móvil (Android + iOS) — cómo está armada y qué falta

La app de celular es la **misma interfaz React**, envuelta con **Capacitor**
en apps nativas de Android y iOS (un solo código para las dos). No es una
app aparte: es la de la PC, compilada para el teléfono.

## Las dos arquitecturas posibles (hay que elegir)

Esto cambia qué construimos y qué adaptador necesitás. Son dos caminos:

### A. El teléfono como pantalla remota (lo que ya quedó habilitado)

```
[Teléfono: app React] --WiFi--> [PC: backend Python] --BT/USB--> [ELM327] --> Carro
```

- El **PC hace todo el OBD** (lo que ya funciona: buscar, emparejar, escanear,
  backup, protocolos, IA). El teléfono es la pantalla.
- En la app, **Ajustes → Servidor**: poné la IP de la PC en la WiFi
  (`http://192.168.0.20:8000`). Teléfono y PC en la misma red.
- **Funciona en Android y iOS por igual**, hoy, sin tocar el adaptador: el
  adaptador sigue pegado al PC. El teléfono ni se entera de que es Bluetooth.
- Ventaja: ya está casi listo (la IP del backend ya es configurable). Es lo
  más rápido y lo más potente (toda la IA y los protocolos corren en el PC).
- Límite: necesitás el PC encendido y en la misma red. El teléfono no se
  conecta solo al carro.

### B. El teléfono directo al adaptador (sin PC) — proyecto más grande

```
[Teléfono: app con lógica OBD] --WiFi/BLE/BT--> [ELM327] --> Carro
```

- El teléfono habla **directo** con el adaptador. No hace falta PC.
- Hay que **portar la lógica OBD** (hoy en Python) a la app, o exponer un
  núcleo que corra en el teléfono. Es bastante trabajo.
- Y acá entra el detalle de hardware de iOS (abajo).

## El detalle de hardware que decide todo (iOS)

Tu ELM327 azul barato es **Bluetooth Clásico (SPP)**. Importa mucho:

| Adaptador                     | Android | iPhone/iPad | Notas |
|-------------------------------|:-------:|:-----------:|-------|
| **ELM327 Bluetooth Clásico (SPP)** — el azul tuyo | ✅ | ❌ | iOS **no permite** SPP a apps de terceros (solo MFi). |
| **ELM327 BLE** (Bluetooth Low Energy) | ✅ | ✅ | Sirve para iPhone. Es otro adaptador, no el azul. |
| **ELM327 WiFi** (crea su propia red) | ✅ | ✅ | El más cross-platform. Sirve para iPhone y Android. |

En resumen, para el **camino B**:
- En **Android** tu adaptador azul actual sirve (Classic SPP).
- En **iPhone** tu adaptador azul **no sirve**: harías falta un **ELM327 WiFi**
  (lo más simple) **o un ELM327 BLE**.

En el **camino A** esto no te afecta: el adaptador se queda en el PC y el
teléfono (iPhone o Android) solo mira la interfaz.

## Qué quedó hecho ya

- La interfaz React compila como app móvil (Capacitor configurado:
  `frontend/capacitor.config.ts`, dependencias y scripts en `package.json`).
- La **IP del backend es configurable** (Ajustes → Servidor), que es lo único
  que faltaba para el **camino A**. Es decir: el camino A ya es usable.

## Generar las apps (en tu máquina, no en este sandbox)

Hace falta Android Studio (para Android) y una Mac con Xcode (para iOS).

```bash
cd frontend
npm install
npm run build

# Android
npm run mobile:add:android     # genera el proyecto Android
npx cap open android           # abre Android Studio -> botón Run

# iOS (solo en Mac)
npm run mobile:add:ios
npx cap open ios               # abre Xcode -> botón Run
```

Después de cualquier cambio en la interfaz: `npm run mobile:sync`.

## Lo que falta decidir

**¿Camino A o camino B?** Si con el A te alcanza (el PC cerca, el teléfono como
pantalla cómoda), ya está casi listo y es lo más potente. Si querés el B
(teléfono solo, sin PC), armamos el núcleo OBD en el teléfono y, para iPhone,
vas a necesitar un adaptador WiFi o BLE.
