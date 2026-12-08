import { useEffect, useState } from 'react'
import Login from './Login'
import { clearTokens, getJSON, isLoggedIn, setSessionExpiredHandler } from './api'
import AuditPage from './pages/AuditPage'
import HistoryPage from './pages/HistoryPage'
import UploadPage from './pages/UploadPage'

// Navigation par l'adresse (#/nouveau, #/historique, #/audit/12) : le bouton
// « retour » du navigateur et les favoris fonctionnent.
function lireRoute() {
  const hash = window.location.hash.replace(/^#\/?/, '')
  const audit = /^audit\/(\d+)$/.exec(hash)
  if (audit) return { page: 'audit', id: Number(audit[1]) }
  if (hash === 'historique') return { page: 'historique' }
  return { page: 'nouveau' }
}

const aller = (chemin) => { window.location.hash = `#/${chemin}` }

function Logo() {
  return (
    <div className="flex items-center gap-2.5">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-xs font-bold text-white">FS</div>
      <div className="leading-tight">
        <p className="text-sm font-semibold text-slate-900">FEC SCAN PRO</p>
        <p className="text-[11px] text-slate-500">Audit des écritures comptables</p>
      </div>
    </div>
  )
}

export default function App() {
  const [isAuthenticated, setIsAuthenticated] = useState(isLoggedIn)
  const [route, setRoute] = useState(lireRoute)
  const [utilisateur, setUtilisateur] = useState(null)
  const [regles, setRegles] = useState([])

  useEffect(() => {
    const surChangement = () => setRoute(lireRoute())
    window.addEventListener('hashchange', surChangement)
    return () => window.removeEventListener('hashchange', surChangement)
  }, [])

  // Si le jeton ne peut plus être renouvelé, retour à l'écran de connexion.
  useEffect(() => {
    setSessionExpiredHandler(() => setIsAuthenticated(false))
  }, [])

  useEffect(() => {
    if (!isAuthenticated) return
    getJSON('/moi/').then(setUtilisateur).catch(() => {})
    getJSON('/regles/').then(setRegles).catch(() => {})
  }, [isAuthenticated])

  const deconnexion = () => {
    clearTokens()
    setIsAuthenticated(false)
    setUtilisateur(null)
  }

  if (!isAuthenticated) {
    return <Login onLoginSuccess={() => setIsAuthenticated(true)} />
  }

  const onglet = (nom, libelle) => (
    <a
      href={`#/${nom}`}
      className={`rounded-lg px-3 py-1.5 text-sm font-medium ${route.page === nom ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}`}
    >
      {libelle}
    </a>
  )

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <a href="#/nouveau" aria-label="Accueil"><Logo /></a>
          <nav className="flex items-center gap-1">
            {onglet('nouveau', 'Nouvel audit')}
            {onglet('historique', 'Historique')}
          </nav>
          <div className="flex items-center gap-3">
            {utilisateur && <span className="hidden text-sm text-slate-600 sm:inline">{utilisateur.username}</span>}
            <button type="button" onClick={deconnexion} className="rounded-lg px-3 py-1.5 text-sm font-medium text-slate-600 ring-1 ring-inset ring-slate-300 hover:bg-slate-50">
              Déconnexion
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 sm:py-8">
        {route.page === 'nouveau' && <UploadPage regles={regles} onAuditCree={(id) => aller(`audit/${id}`)} />}
        {route.page === 'historique' && <HistoryPage onOpen={(id) => aller(`audit/${id}`)} onNew={() => aller('nouveau')} />}
        {route.page === 'audit' && <AuditPage key={route.id} id={route.id} regles={regles} onDeleted={() => aller('historique')} />}
      </main>

      <footer className="mx-auto max-w-7xl px-4 pb-8 text-xs text-slate-400 sm:px-6">
        FEC SCAN PRO · Les fichiers FEC ne sont pas conservés : seules les anomalies détectées sont enregistrées.
      </footer>
    </div>
  )
}
