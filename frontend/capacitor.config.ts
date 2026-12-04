import type { CapacitorConfig } from '@capacitor/cli'

/**
 * Configuracion de Capacitor: envuelve el frontend React (carpeta dist tras
 * `npm run build`) en apps nativas de Android y iOS con un solo codigo.
 *
 * Pasos en tu maquina (no en este sandbox: hace falta Android Studio / Xcode):
 *
 *   cd frontend
 *   npm install
 *   npm run build
 *   npx cap add android        # genera el proyecto Android
 *   npx cap add ios            # genera el proyecto iOS (solo en Mac)
 *   npx cap sync
 *   npx cap open android       # abre Android Studio -> Run
 *   npx cap open ios           # abre Xcode -> Run (solo en Mac)
 *
 * La app carga la interfaz y apunta al backend por la IP que pongas en
 * Ajustes -> Servidor. Para que el telefono y la PC se vean, ambos en la
 * misma red WiFi y el backend corriendo en la PC.
 */
const config: CapacitorConfig = {
  appId: 'com.soler.obd2scanner',
  appName: 'SOLER OBD2',
  webDir: 'dist',
  server: {
    // En Android, http en claro a la IP de la PC necesita permitirse; esto
    // lo habilita para desarrollo. Para produccion, usar https o un rango fijo.
    androidScheme: 'http',
    cleartext: true,
  },
}

export default config
