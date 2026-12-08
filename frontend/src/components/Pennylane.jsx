import { useEffect, useState } from 'react'
import { getJSON, sendJSON } from '../api'
import { Alert, Button, Spinner, inputBase } from './ui'

// Envoi des écritures validées dans Pennylane : jeton, société, journal, correspondance des comptes.
export default function EnvoiPennylane({ auditId, companyIdInitial, nbAEnvoyer, onCorrections, onFermer }) {
  const [connexion, setConnexion] = useState(null)
  const [jeton, setJeton] = useState('')
  const [modifierJeton, setModifierJeton] = useState(false)
  const [companyId, setCompanyId] = useState(companyIdInitial || '')
  const [preparation, setPreparation] = useState(null)
  const [journalId, setJournalId] = useState('')
  const [choix, setChoix] = useState({})
  const [chargement, setChargement] = useState('')
  const [erreur, setErreur] = useState('')
  const [resultat, setResultat] = useState(null)

  useEffect(() => {
    let actif = true
    getJSON('/pennylane/connexion/')
      .then((c) => actif && setConnexion(c))
      .catch((e) => actif && setErreur(e.message))
    return () => { actif = false }
  }, [])

  const executer = async (cle, action) => {
    setErreur('')
    setChargement(cle)
    try {
      await action()
    } catch (e) {
      setErreur(e.message)
    } finally {
      setChargement('')
    }
  }

  const enregistrerJeton = () => executer('jeton', async () => {
    setConnexion(await sendJSON('/pennylane/connexion/', 'PUT', { jeton: jeton.trim() }))
    setJeton('')
    setModifierJeton(false)
    setPreparation(null)
  })

  const supprimerJeton = () => {
    if (!window.confirm('Supprimer le jeton Pennylane enregistré ?')) return
    executer('jeton', async () => {
      setConnexion(await sendJSON('/pennylane/connexion/', 'DELETE'))
      setPreparation(null)
    })
  }

  const preparer = () => executer('preparer', async () => {
    setResultat(null)
    const p = await sendJSON(`/audits/${auditId}/pennylane/preparer/`, 'POST', { company_id: companyId.trim() })
    setPreparation(p)
    setJournalId(p.journal_suggere ? String(p.journal_suggere) : '')
    setChoix(Object.fromEntries(p.comptes.map((c) => [c.cle, c.suggere ? String(c.suggere) : ''])))
  })

  const envoyer = () => executer('envoyer', async () => {
    const r = await sendJSON(`/audits/${auditId}/pennylane/envoyer/`, 'POST', {
      company_id: companyId.trim(), journal_id: journalId, comptes: choix,
    })
    onCorrections(r.corrections)
    setResultat(r)
    setPreparation(null)
  })

  const incomplets = preparation ? preparation.comptes.filter((c) => !choix[c.cle]).length : 0
  const journal = preparation?.journaux.find((j) => String(j.id) === journalId)

  return (
    <div className="mt-4 rounded-lg border border-violet-200 bg-violet-50/40 p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Envoyer dans Pennylane</h3>
          <p className="mt-0.5 text-xs text-slate-600">
            Les écritures validées sont créées directement dans la comptabilité du client, une seule fois chacune.
          </p>
        </div>
        <Button variant="ghost" size="sm" onClick={onFermer} aria-label="Fermer l'envoi vers Pennylane">Fermer</Button>
      </div>

      {erreur && <div className="mt-3"><Alert>{erreur}</Alert></div>}
      {resultat && (
        <div className="mt-3 space-y-2">
          {resultat.envoyees.length > 0 && (
            <Alert tone="success">
              {resultat.envoyees.length} écriture{resultat.envoyees.length > 1 ? 's' : ''} créée{resultat.envoyees.length > 1 ? 's' : ''} dans Pennylane.
              Vous pouvez les retrouver dans le journal choisi (pièce « FECSCAN-… »).
            </Alert>
          )}
          {resultat.erreurs.map((e, i) => (
            <Alert key={i}>{e.titre ? <><strong>{e.titre}</strong> : </> : null}{e.message}</Alert>
          ))}
        </div>
      )}

      {/* 1. Jeton */}
      <section className="mt-4">
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">1. Accès à Pennylane</p>
        {!connexion ? (
          <p className="mt-2 flex items-center gap-2 text-sm text-slate-500"><Spinner /> Vérification…</p>
        ) : connexion.configure && !modifierJeton ? (
          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-slate-700">
            <span>Jeton enregistré (se terminant par <span className="font-mono">{connexion.apercu}</span>).</span>
            <Button variant="ghost" size="sm" onClick={() => setModifierJeton(true)}>Remplacer</Button>
            <Button variant="ghost" size="sm" onClick={supprimerJeton} disabled={chargement === 'jeton'}>Supprimer</Button>
          </div>
        ) : (
          <div className="mt-2 space-y-2">
            <p className="text-xs text-slate-600">
              Dans Pennylane : <strong>Paramètres du cabinet › Jetons API › Générer un jeton</strong>, avec les droits
              <span className="font-mono"> journals:readonly</span>, <span className="font-mono">ledger_accounts:all</span> et
              <span className="font-mono"> ledger_entries:all</span>. Le jeton est conservé chiffré et n'est plus jamais affiché.
            </p>
            <div className="flex flex-wrap gap-2">
              <input
                type="password"
                autoComplete="off"
                className={`${inputBase} min-w-0 flex-1 font-mono`}
                placeholder="Coller le jeton Pennylane"
                aria-label="Jeton d'API Pennylane"
                value={jeton}
                onChange={(e) => setJeton(e.target.value)}
              />
              <Button onClick={enregistrerJeton} disabled={jeton.trim().length < 20 || chargement === 'jeton'}>
                {chargement === 'jeton' && <Spinner />} Enregistrer le jeton
              </Button>
              {connexion.configure && <Button variant="ghost" onClick={() => setModifierJeton(false)}>Annuler</Button>}
            </div>
          </div>
        )}
      </section>

      {/* 2. Société */}
      {connexion?.configure && !modifierJeton && (
        <section className="mt-5">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">2. Société du client dans Pennylane</p>
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <label className="block text-xs font-medium text-slate-700">
              Identifiant de la société
              <input
                className={`${inputBase} mt-1 w-44 font-mono`}
                inputMode="numeric"
                placeholder="ex. 1234567"
                value={companyId}
                onChange={(e) => setCompanyId(e.target.value.replace(/\D/g, ''))}
              />
            </label>
            <Button variant="secondary" onClick={preparer} disabled={Boolean(chargement) || !nbAEnvoyer}>
              {chargement === 'preparer' && <Spinner />} Rechercher les comptes dans Pennylane
            </Button>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Avec un jeton cabinet : le numéro qui figure dans l'adresse de la société dans Pennylane (mémorisé pour ce dossier).
            Avec un jeton propre à la société : laissez vide.
          </p>
        </section>
      )}

      {/* 3. Journal et comptes */}
      {preparation && (
        <section className="mt-5">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">3. Journal et correspondance des comptes</p>
          <label className="mt-2 block text-xs font-medium text-slate-700">
            Journal Pennylane
            <select className={`${inputBase} mt-1 w-full sm:w-80`} value={journalId} onChange={(e) => setJournalId(e.target.value)}>
              <option value="">Choisir…</option>
              {preparation.journaux.map((j) => <option key={j.id} value={j.id}>{j.code} · {j.libelle}</option>)}
            </select>
          </label>

          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[40rem] text-sm">
              <thead>
                <tr className="text-left text-xs font-medium uppercase tracking-wide text-slate-500">
                  <th className="py-1.5 pr-3">Compte des écritures</th>
                  <th className="py-1.5">Compte Pennylane</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-violet-100">
                {preparation.comptes.map((c) => (
                  <tr key={c.cle} className="align-top">
                    <td className="py-2 pr-3">
                      <span className="font-mono">{c.compte}</span>
                      {c.aux_num && <span className="font-mono text-slate-500"> / {c.aux_num}</span>}
                      <span className="block text-xs text-slate-500">{c.aux_lib || c.compte_lib}</span>
                    </td>
                    <td className="py-2">
                      <select
                        className={`${inputBase} w-full ${choix[c.cle] ? '' : 'bg-amber-50 ring-amber-400'}`}
                        aria-label={`Compte Pennylane pour ${c.compte}${c.aux_num ? ' / ' + c.aux_num : ''}`}
                        value={choix[c.cle] || ''}
                        onChange={(e) => setChoix((s) => ({ ...s, [c.cle]: e.target.value }))}
                      >
                        <option value="">{c.candidats.length ? 'Choisir…' : 'Aucun compte proche trouvé'}</option>
                        {c.creable && <option value="creer">➕ Créer le compte {c.compte} dans Pennylane</option>}
                        {c.candidats.map((k) => (
                          <option key={k.id} value={k.id}>
                            {k.numero} · {k.libelle}{k.tva && k.tva !== 'any' ? ` (TVA ${k.tva})` : ''}{k.id === c.suggere ? ' ✓' : ''}
                          </option>
                        ))}
                      </select>
                      {!c.suggere && (
                        <span className="mt-1 block text-xs text-amber-800">
                          {c.candidats.length ? 'Plusieurs comptes possibles : choisissez le bon.' : c.creable ? 'Compte absent du plan Pennylane : créez-le ou choisissez-en un autre.' : 'Tiers introuvable : créez-le dans Pennylane puis relancez la recherche.'}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-3">
            <Button onClick={envoyer} disabled={Boolean(chargement) || !journalId || incomplets > 0}>
              {chargement === 'envoyer' && <Spinner />}
              Envoyer {preparation.ecritures.length} écriture{preparation.ecritures.length > 1 ? 's' : ''} dans Pennylane
            </Button>
            <span className="text-xs text-slate-500">
              {incomplets > 0 ? `${incomplets} compte(s) à choisir.` : journal ? `Journal ${journal.code}, date et libellés tels que validés.` : 'Choisissez le journal.'}
            </span>
          </div>
        </section>
      )}
    </div>
  )
}
