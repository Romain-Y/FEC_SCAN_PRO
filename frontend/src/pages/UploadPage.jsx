import { useEffect, useRef, useState } from 'react'
import { apiFetch, downloadFile, errorMessage, getJSON } from '../api'
import { GRAVITES, infosNomFichier } from '../format'
import { Alert, Button, Card, Field, Spinner, inputClass } from '../components/ui'

const TAILLE_MAX_MO = 50

function tailleLisible(octets) {
  if (octets < 1024 * 1024) return `${Math.max(1, Math.round(octets / 1024))} Ko`
  return `${(octets / 1024 / 1024).toFixed(1).replace('.', ',')} Mo`
}

export default function UploadPage({ regles, onAuditCree }) {
  const [file, setFile] = useState(null)
  const [nomClient, setNomClient] = useState('')
  const [siren, setSiren] = useState('')
  const [debut, setDebut] = useState('')
  const [fin, setFin] = useState('')
  const [prerempli, setPrerempli] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [dossiers, setDossiers] = useState([])
  const inputRef = useRef(null)

  useEffect(() => {
    getJSON('/dossiers/').then(setDossiers).catch(() => {})
  }, [])

  const choisirFichier = (f) => {
    if (!f) return
    setError('')
    if (!/\.(txt|csv)$/i.test(f.name)) {
      setError('Le FEC doit être un fichier .txt ou .csv.')
      return
    }
    if (f.size > TAILLE_MAX_MO * 1024 * 1024) {
      setError(`Fichier trop volumineux (maximum ${TAILLE_MAX_MO} Mo).`)
      return
    }
    setFile(f)
    // Pré-remplissage depuis le nom officiel du fichier.
    const infos = infosNomFichier(f.name)
    setPrerempli(Boolean(infos))
    if (infos) {
      setSiren(infos.siren)
      if (infos.fin) {
        setFin(infos.fin)
        setDebut(infos.debut)
      }
      const dossier = dossiers.find((d) => d.siren === infos.siren)
      if (dossier) setNomClient(dossier.nom)
    }
  }

  const choisirClient = (valeur) => {
    setNomClient(valeur)
    const dossier = dossiers.find((d) => d.nom === valeur)
    if (dossier?.siren) setSiren(dossier.siren)
  }

  const lancer = async (e) => {
    e.preventDefault()
    if (!file) {
      setError('Sélectionnez le fichier FEC à analyser.')
      return
    }
    const sirenNet = siren.replace(/\s/g, '')
    if (sirenNet && !/^\d{9}$/.test(sirenNet)) {
      setError('Le SIREN doit comporter 9 chiffres (ou rester vide).')
      return
    }
    if (debut && fin && debut > fin) {
      setError("La date de début d'exercice doit précéder la date de clôture.")
      return
    }
    setLoading(true)
    setError('')
    const formData = new FormData()
    formData.append('fichier_fec', file)
    formData.append('nom_client', nomClient.trim())
    formData.append('siren', sirenNet)
    formData.append('date_debut', debut)
    formData.append('date_fin', fin)
    try {
      const res = await apiFetch('/upload/', { method: 'POST', body: formData })
      if (!res.ok) throw new Error(await errorMessage(res, `Erreur serveur (${res.status})`))
      const data = await res.json()
      onAuditCree(data.audit.id)
    } catch (err) {
      setError(err.message === 'Failed to fetch' ? 'Serveur injoignable. Réessayez plus tard.' : err.message)
      setLoading(false)
    }
  }

  const parGravite = Object.keys(GRAVITES).map((g) => ({ gravite: g, regles: regles.filter((r) => r.gravite === g) }))

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
      <Card title="Nouvel audit de FEC">
        <form onSubmit={lancer} className="space-y-5">
          <div
            role="button"
            tabIndex={0}
            onClick={() => inputRef.current?.click()}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && inputRef.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); choisirFichier(e.dataTransfer.files?.[0]) }}
            className={`flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition ${dragging ? 'border-slate-900 bg-slate-100' : file ? 'border-emerald-300 bg-emerald-50/50' : 'border-slate-300 hover:border-slate-400 hover:bg-slate-50'}`}
          >
            <input ref={inputRef} type="file" accept=".txt,.csv" className="hidden" onChange={(e) => choisirFichier(e.target.files?.[0])} />
            <svg className="mb-3 h-10 w-10 text-slate-400" fill="none" viewBox="0 0 24 24" strokeWidth="1.5" stroke="currentColor" aria-hidden="true">
              <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m6.75 12-3-3m0 0-3 3m3-3v6m-1.5-15H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 0 0-9-9Z" />
            </svg>
            {file ? (
              <>
                <p className="font-medium text-slate-900">{file.name}</p>
                <p className="mt-1 text-xs text-slate-500">{tailleLisible(file.size)} · cliquez pour changer de fichier</p>
              </>
            ) : (
              <>
                <p className="font-medium text-slate-900">Déposez le FEC ici ou cliquez pour le sélectionner</p>
                <p className="mt-1 text-xs text-slate-500">Fichier .txt ou .csv exporté du logiciel comptable · {TAILLE_MAX_MO} Mo maximum</p>
              </>
            )}
          </div>

          {prerempli && (
            <Alert tone="info">Le SIREN et les dates d'exercice ont été repris du nom du fichier. Vérifiez-les avant de lancer l'analyse.</Alert>
          )}

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Client">
              <input className={inputClass} value={nomClient} onChange={(e) => choisirClient(e.target.value)} list="dossiers-clients" placeholder="Raison sociale" maxLength={255} />
              <datalist id="dossiers-clients">
                {dossiers.map((d) => <option key={d.id} value={d.nom}>{d.siren}</option>)}
              </datalist>
            </Field>
            <Field label="SIREN" hint="Facultatif. 9 chiffres, vérifiés avec la clé de contrôle.">
              <input className={`${inputClass} tabular`} value={siren} onChange={(e) => setSiren(e.target.value)} inputMode="numeric" placeholder="123 456 789" maxLength={11} />
            </Field>
            <Field label="Début de l'exercice">
              <input type="date" className={inputClass} value={debut} onChange={(e) => setDebut(e.target.value)} />
            </Field>
            <Field label="Clôture de l'exercice" hint="Laissez vide : l'exercice sera déduit des écritures.">
              <input type="date" className={inputClass} value={fin} onChange={(e) => setFin(e.target.value)} />
            </Field>
          </div>

          {error && <Alert>{error}</Alert>}

          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={loading} className="min-w-48">
              {loading ? <><Spinner /> Analyse en cours…</> : "Lancer l'audit"}
            </Button>
            {loading && <span className="text-xs text-slate-500">Un fichier volumineux peut demander quelques secondes.</span>}
          </div>
        </form>
      </Card>

      <div className="space-y-6">
        <Card title="Contrôles réalisés">
          <div className="space-y-4">
            {parGravite.map(({ gravite, regles: liste }) => liste.length > 0 && (
              <div key={gravite}>
                <p className="mb-1.5 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                  <span className={`h-2 w-2 rounded-full ${GRAVITES[gravite].dot}`} /> {GRAVITES[gravite].label}
                </p>
                <ul className="space-y-1 text-sm text-slate-700">
                  {liste.map((r) => <li key={r.code} title={r.explication}>{r.titre}</li>)}
                </ul>
              </div>
            ))}
            <p className="border-t border-slate-100 pt-3 text-xs text-slate-500">
              S'y ajoutent les contrôles de structure (18 colonnes DGFiP), d'équilibre débit / crédit et de lisibilité des dates et montants.
            </p>
          </div>
        </Card>
        <Card title="Pas de FEC sous la main ?">
          <p className="mb-3 text-sm text-slate-600">Un FEC fictif contenant un exemple de chaque anomalie permet d'essayer l'outil.</p>
          <Button variant="secondary" onClick={() => downloadFile('/demo/fec/', 'FEC_demo.txt').catch((e) => setError(e.message))}>
            Télécharger le FEC de démonstration
          </Button>
        </Card>
      </div>
    </div>
  )
}
