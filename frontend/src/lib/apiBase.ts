/**
 * Base del backend, configurable en tiempo de ejecucion.
 *
 * En la PC el backend vive en localhost:8000. En el telefono (app movil o
 * navegador del celular) "localhost" es el propio telefono, no la PC: hay
 * que apuntar a la IP de la PC en la red WiFi (p.ej. http://192.168.0.20:8000).
 * Por eso la base se guarda en localStorage y se puede cambiar desde Ajustes.
 */

const KEY = 'soler-api-base'
const DEFAULT = 'http://localhost:8000'

export function apiBase(): string {
  try {
    const v = localStorage.getItem(KEY)
    if (v && v.trim()) return v.replace(/\/+$/, '')
  } catch {
    /* localStorage no disponible: usar el default */
  }
  return DEFAULT
}

export function setApiBase(value: string): void {
  try {
    localStorage.setItem(KEY, value.replace(/\/+$/, ''))
  } catch {
    /* noop */
  }
}

/** Convierte una base http(s) en su equivalente ws(s) para WebSockets. */
export function wsBase(): string {
  return apiBase().replace(/^http/, 'ws')
}
