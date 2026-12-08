// Client HTTP centralisé : URL de l'API, jetons JWT et renouvellement de session.

export const API_URL = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000/api').replace(/\/$/, '')

const ACCESS_KEY = 'accessToken'
const REFRESH_KEY = 'refreshToken'

let onSessionExpired = () => {}

export function setSessionExpiredHandler(handler) {
  onSessionExpired = handler
}

export function isLoggedIn() {
  return Boolean(localStorage.getItem(REFRESH_KEY))
}

export function saveTokens({ access, refresh }) {
  if (access) localStorage.setItem(ACCESS_KEY, access)
  if (refresh) localStorage.setItem(REFRESH_KEY, refresh)
}

export function clearTokens() {
  localStorage.removeItem(ACCESS_KEY)
  localStorage.removeItem(REFRESH_KEY)
}

// Un seul renouvellement à la fois, partagé par les requêtes concurrentes.
let refreshPromise = null

async function refreshAccessToken() {
  const refresh = localStorage.getItem(REFRESH_KEY)
  if (!refresh) return false
  if (!refreshPromise) {
    refreshPromise = fetch(`${API_URL}/token/refresh/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh }),
    })
      .then(async (res) => {
        if (!res.ok) return false
        saveTokens(await res.json())
        return true
      })
      .catch(() => false)
      .finally(() => { refreshPromise = null })
  }
  return refreshPromise
}

function withAuth(options) {
  const headers = new Headers(options.headers || {})
  const token = localStorage.getItem(ACCESS_KEY)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  return { ...options, headers }
}

// fetch authentifié : en cas de 401, renouvelle le jeton puis rejoue la requête une fois.
export async function apiFetch(path, options = {}) {
  let res = await fetch(`${API_URL}${path}`, withAuth(options))
  if (res.status === 401 && (await refreshAccessToken())) {
    res = await fetch(`${API_URL}${path}`, withAuth(options))
  }
  if (res.status === 401) {
    clearTokens()
    onSessionExpired()
    throw new Error('Votre session a expiré. Veuillez vous reconnecter.')
  }
  return res
}

// Lit le message d'erreur renvoyé par l'API, quel que soit son format.
export async function errorMessage(res, fallback) {
  try {
    const data = await res.json()
    return data.error || data.detail || fallback
  } catch {
    return fallback
  }
}

// Requête publique (connexion, inscription) sans jeton.
export function publicPost(path, body) {
  return fetch(`${API_URL}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}
