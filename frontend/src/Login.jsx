import { useState } from 'react'
import { errorMessage, publicPost, saveTokens } from './api'
import { Alert, Button, Field, Spinner, inputClass } from './components/ui'

const messageReseau = (err) => (err.message === 'Failed to fetch' ? 'Serveur injoignable. Réessayez plus tard.' : err.message)

export default function Login({ onLoginSuccess }) {
  const [isRegistering, setIsRegistering] = useState(false)
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState('')
  const [successMsg, setSuccessMsg] = useState('')
  const [isLoading, setIsLoading] = useState(false)

  const basculer = () => {
    setIsRegistering(!isRegistering)
    setError('')
    setSuccessMsg('')
    setPassword('')
    setConfirmPassword('')
  }

  const handleLogin = async (e) => {
    e.preventDefault()
    setIsLoading(true)
    setError('')
    setSuccessMsg('')
    try {
      const res = await publicPost('/token/', { username, password })
      if (res.status === 429) throw new Error('Trop de tentatives. Réessayez dans une minute.')
      if (!res.ok) throw new Error('Identifiant ou mot de passe incorrect.')
      saveTokens(await res.json())
      onLoginSuccess()
    } catch (err) {
      setError(messageReseau(err))
      setIsLoading(false)
    }
  }

  const handleRegister = async (e) => {
    e.preventDefault()
    setError('')
    setSuccessMsg('')
    if (password !== confirmPassword) {
      setError('Les mots de passe ne correspondent pas.')
      return
    }
    if (password.length < 8) {
      setError('Le mot de passe doit contenir au moins 8 caractères.')
      return
    }
    setIsLoading(true)
    try {
      const res = await publicPost('/register/', { username, email, password })
      if (!res.ok) throw new Error(await errorMessage(res, 'Erreur lors de la création du compte.'))
      setSuccessMsg('Compte créé. Vous pouvez maintenant vous connecter.')
      setIsRegistering(false)
      setPassword('')
      setConfirmPassword('')
    } catch (err) {
      setError(messageReseau(err))
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <div className="flex min-h-screen">
      <div className="hidden flex-1 flex-col justify-between bg-slate-900 p-12 text-white lg:flex">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-white text-sm font-bold text-slate-900">FS</div>
          <span className="font-semibold">FEC SCAN PRO</span>
        </div>
        <div className="max-w-md">
          <h1 className="text-3xl font-semibold leading-tight">L'audit du FEC de vos clients, en quelques secondes.</h1>
          <ul className="mt-8 space-y-3 text-sm text-slate-300">
            <li>✓ Conformité DGFiP : structure, équilibre, dates, numérotation</li>
            <li>✓ 15 contrôles comptables et fiscaux expliqués</li>
            <li>✓ Revue des anomalies avec statut et commentaire</li>
            <li>✓ Rapports PDF et Excel prêts pour le dossier de travail</li>
          </ul>
        </div>
        <p className="text-xs text-slate-500">Les fichiers FEC ne sont pas conservés après l'analyse.</p>
      </div>

      <div className="flex flex-1 items-center justify-center bg-slate-50 px-4 py-12">
        <div className="w-full max-w-sm">
          <div className="mb-8 lg:hidden">
            <p className="text-lg font-semibold text-slate-900">FEC SCAN PRO</p>
            <p className="text-sm text-slate-500">Audit des écritures comptables</p>
          </div>
          <h2 className="text-xl font-semibold text-slate-900">{isRegistering ? 'Créer un compte' : 'Connexion'}</h2>
          <p className="mt-1 text-sm text-slate-500">
            {isRegistering ? 'Un compte par collaborateur du cabinet.' : 'Accédez à vos dossiers et à vos audits.'}
          </p>

          <form onSubmit={isRegistering ? handleRegister : handleLogin} className="mt-6 space-y-4">
            {error && <Alert>{error}</Alert>}
            {successMsg && <Alert tone="success">{successMsg}</Alert>}

            <Field label="Identifiant">
              <input type="text" className={inputClass} value={username} onChange={(e) => setUsername(e.target.value)} required autoComplete="username" autoFocus />
            </Field>
            {isRegistering && (
              <Field label="E-mail professionnel" hint="Facultatif">
                <input type="email" className={inputClass} value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
              </Field>
            )}
            <Field label="Mot de passe" hint={isRegistering ? '8 caractères minimum, pas uniquement des chiffres.' : undefined}>
              <input type="password" className={inputClass} value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete={isRegistering ? 'new-password' : 'current-password'} />
            </Field>
            {isRegistering && (
              <Field label="Confirmation du mot de passe">
                <input type="password" className={inputClass} value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} required autoComplete="new-password" />
              </Field>
            )}

            <Button type="submit" disabled={isLoading} className="w-full">
              {isLoading && <Spinner />} {isRegistering ? 'Créer le compte' : 'Se connecter'}
            </Button>
          </form>

          <p className="mt-6 text-center text-sm text-slate-500">
            {isRegistering ? 'Déjà un compte ?' : 'Pas encore de compte ?'}{' '}
            <button type="button" onClick={basculer} className="font-medium text-slate-900 underline-offset-2 hover:underline">
              {isRegistering ? 'Se connecter' : 'Créer un compte'}
            </button>
          </p>
        </div>
      </div>
    </div>
  )
}
