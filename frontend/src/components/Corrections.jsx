import { useState } from 'react'
import { downloadFile, sendJSON } from '../api'
import { STATUTS_CORRECTION, dateFr, euros, nombre } from '../format'
import { Alert, Badge, Button, Card, Spinner, inputBase } from './ui'
import EnvoiPennylane from './Pennylane'

// Montants saisis au format français (virgule) ou anglais (point).
const lireMontant = (v) => {
  const n = Number(String(v ?? '').replace(/\s/g, '').replace(',', '.'))
  return Number.isFinite(n) ? Math.round(n * 100) / 100 : NaN
}
const afficherMontant = (v) => (Number(v) ? String(v).replace('.', ',') : '')
const centimes = (v) => Math.round((Number.isNaN(v) ? 0 : v) * 100)

const brouillon = (c) => ({
  date: c.date,
  libelle: c.libelle,
  commentaire: c.commentaire || '',
  lignes: c.lignes.map((l) => ({ ...l, debit: afficherMontant(l.debit), credit: afficherMontant(l.credit) })),
})

const LIGNE_VIDE = { compte: '', compte_lib: '', aux_num: '', aux_lib: '', libelle: '', debit: '', credit: '' }

// Même règles que le serveur, pour guider la saisie avant l'envoi.
function verifier(lignes) {
  let debit = 0
  let credit = 0
  for (const [i, l] of lignes.entries()) {
    const d = lireMontant(l.debit)
    const c = lireMontant(l.credit)
    if (!/^[0-9][0-9A-Za-z]{0,19}$/.test(l.compte.trim())) return { erreur: `Ligne ${i + 1} : numéro de compte à renseigner.` }
    if (Number.isNaN(d) || Number.isNaN(c) || d < 0 || c < 0) return { erreur: `Ligne ${i + 1} : montant invalide.` }
    if ((d > 0) === (c > 0)) return { erreur: `Ligne ${i + 1} : renseignez soit un débit, soit un crédit.` }
    if (!l.libelle.trim()) return { erreur: `Ligne ${i + 1} : libellé manquant.` }
    debit += centimes(d)
    credit += centimes(c)
  }
  if (debit !== credit) return { erreur: `Écart de ${euros(Math.abs(debit - credit) / 100)} : le ${debit > credit ? 'débit' : 'crédit'} est supérieur.`, debit, credit }
  return { erreur: null, debit, credit }
}

export default function Corrections({ auditId, companyId, corrections, onChange, onReplace }) {
  const [filtre, setFiltre] = useState('A_TRAITER')
  const [pennylane, setPennylane] = useState(false)
  const [journal, setJournal] = useState('OD')
  const [exportant, setExportant] = useState('')
  const [erreurExport, setErreurExport] = useState('')

  const compte = Object.fromEntries(Object.keys(STATUTS_CORRECTION).map((k) => [k, 0]))
  corrections.forEach((c) => { compte[c.statut] += 1 })
  const aTraiter = compte.A_COMPLETER + compte.PROPOSEE
  const aEnvoyer = corrections.filter((c) => c.statut === 'VALIDEE' && !c.pennylane_id).length

  const visibles = corrections.filter((c) =>
    filtre === 'TOUTES' ? true : filtre === 'A_TRAITER' ? ['A_COMPLETER', 'PROPOSEE'].includes(c.statut) : c.statut === filtre)

  const exporter = async (format) => {
    setErreurExport('')
    setExportant(format)
    try {
      const code = journal.trim().toUpperCase() || 'OD'
      await downloadFile(`/audits/${auditId}/corrections/export/${format}/?journal=${encodeURIComponent(code)}`,
        `corrections_${auditId}.${format === 'fec' ? 'txt' : 'csv'}`)
    } catch (e) {
      setErreurExport(e.message)
    } finally {
      setExportant('')
    }
  }

  const onglets = [
    ['A_TRAITER', 'À traiter', aTraiter],
    ['VALIDEE', 'Validées', compte.VALIDEE],
    ['REJETEE', 'Rejetées', compte.REJETEE],
    ['TOUTES', 'Toutes', corrections.length],
  ]

  return (
    <div id="ecritures-correction" className="scroll-mt-20">
    <Card
      title={`Écritures de correction proposées (${corrections.length})`}
      actions={
        <>
          <label className="flex items-center gap-2 text-xs text-slate-600">
            Journal
            <input
              className={`${inputBase} w-20 py-1.5 uppercase`}
              value={journal}
              maxLength={8}
              onChange={(e) => setJournal(e.target.value.replace(/[^A-Za-z0-9]/g, ''))}
              aria-label="Code journal des écritures exportées"
            />
          </label>
          <Button variant="secondary" size="sm" disabled={!compte.VALIDEE || Boolean(exportant)} onClick={() => exporter('fec')}>
            {exportant === 'fec' && <Spinner className="h-3 w-3" />} Export FEC (.txt)
          </Button>
          <Button variant="secondary" size="sm" disabled={!compte.VALIDEE || Boolean(exportant)} onClick={() => exporter('csv')}>
            {exportant === 'csv' && <Spinner className="h-3 w-3" />} Export CSV
          </Button>
          <Button size="sm" className="bg-violet-700 hover:bg-violet-600 disabled:bg-violet-300" disabled={!aEnvoyer} onClick={() => setPennylane(true)}>
            Envoyer dans Pennylane{aEnvoyer ? ` (${aEnvoyer})` : ''}
          </Button>
        </>
      }
    >
      <p className="text-sm text-slate-600">
        Le FEC n'est jamais modifié : les anomalies se corrigent par de nouvelles écritures. Vérifiez, complétez puis validez
        chaque proposition ; les écritures <strong>validées</strong> ({nombre(compte.VALIDEE)}) sont exportées dans un fichier à importer
        dans le logiciel comptable du dossier (format FEC ou CSV), dans le journal indiqué.
      </p>
      {erreurExport && <div className="mt-3"><Alert>{erreurExport}</Alert></div>}
      {pennylane && (
        <EnvoiPennylane
          auditId={auditId}
          companyIdInitial={companyId}
          nbAEnvoyer={aEnvoyer}
          onCorrections={onReplace}
          onFermer={() => setPennylane(false)}
        />
      )}

      {!corrections.length ? (
        <p className="py-8 text-center text-sm text-slate-500">Aucune écriture de correction n'est proposée pour cet audit.</p>
      ) : (
        <>
          <div className="mt-4 flex flex-wrap gap-1 border-b border-slate-200" role="tablist">
            {onglets.map(([cle, label, n]) => (
              <button
                key={cle}
                type="button"
                role="tab"
                aria-selected={filtre === cle}
                onClick={() => setFiltre(cle)}
                className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${filtre === cle ? 'border-slate-900 text-slate-900' : 'border-transparent text-slate-500 hover:text-slate-800'}`}
              >
                {label} <span className="tabular text-xs text-slate-400">{n}</span>
              </button>
            ))}
          </div>
          <div className="mt-4 space-y-3">
            {visibles.length ? (
              visibles.map((c) => <EcritureCorrection key={c.id} auditId={auditId} correction={c} onChange={onChange} deplier={visibles.length <= 5} />)
            ) : (
              <p className="py-6 text-center text-sm text-slate-500">
                {filtre === 'A_TRAITER' ? 'Toutes les propositions ont été traitées.' : 'Aucune écriture dans cette catégorie.'}
              </p>
            )}
          </div>
        </>
      )}
    </Card>
    </div>
  )
}

function EcritureCorrection({ auditId, correction, onChange, deplier }) {
  // Peu de propositions : tout est déplié ; beaucoup : seules celles à compléter le sont.
  const [ouverte, setOuverte] = useState(correction.statut === 'A_COMPLETER' || (deplier && correction.statut === 'PROPOSEE'))
  const [saisie, setSaisie] = useState(() => brouillon(correction))
  const [envoi, setEnvoi] = useState('')
  const [erreur, setErreur] = useState('')

  const figee = correction.statut === 'VALIDEE' || correction.statut === 'REJETEE'
  const controle = verifier(saisie.lignes)
  const total = correction.lignes.reduce((s, l) => s + Number(l.debit || 0), 0)
  const statut = STATUTS_CORRECTION[correction.statut]
  const modifiee = JSON.stringify(saisie) !== JSON.stringify(brouillon(correction))

  const changerLigne = (i, champ, valeur) => setSaisie((s) => ({
    ...s,
    lignes: s.lignes.map((l, j) => {
      if (j !== i) return l
      const maj = { ...l, [champ]: valeur }
      // Saisir un débit efface le crédit de la ligne, et inversement.
      if (champ === 'debit' && valeur) maj.credit = ''
      if (champ === 'credit' && valeur) maj.debit = ''
      return maj
    }),
  }))

  const envoyer = async (action, statutCible) => {
    setErreur('')
    setEnvoi(action)
    const corps = { commentaire: saisie.commentaire }
    if (statutCible) corps.statut = statutCible
    if (!figee) {
      corps.date = saisie.date
      corps.libelle = saisie.libelle
      corps.lignes = saisie.lignes.map((l) => ({ ...l, debit: lireMontant(l.debit) || 0, credit: lireMontant(l.credit) || 0 }))
    }
    try {
      const maj = await sendJSON(`/corrections/${correction.id}/`, 'PATCH', corps)
      setSaisie(brouillon(maj))
      onChange(maj)
    } catch (e) {
      setErreur(e.message)
    } finally {
      setEnvoi('')
    }
  }

  return (
    <article className={`rounded-lg border ${correction.statut === 'A_COMPLETER' ? 'border-amber-200' : 'border-slate-200'}`}>
      <button
        type="button"
        onClick={() => setOuverte((o) => !o)}
        aria-expanded={ouverte}
        className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 text-left hover:bg-slate-50"
      >
        <span className="text-slate-400" aria-hidden="true">{ouverte ? '▾' : '▸'}</span>
        <span className="min-w-0 flex-1 text-sm font-medium text-slate-900">{correction.titre}</span>
        <span className="tabular text-sm text-slate-600">{euros(total)}</span>
        {correction.pennylane_id && <Badge className="bg-violet-50 text-violet-700 ring-violet-600/20">Dans Pennylane</Badge>}
        <Badge className={statut.badge}>{statut.label}</Badge>
      </button>

      {ouverte && (
        <div className="space-y-4 border-t border-slate-100 px-4 py-4">
          <div className="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-700">
            <p>{correction.explication}</p>
            {correction.source && <p className="mt-1 text-xs text-slate-500">Origine : {correction.source}</p>}
          </div>

          <div className="grid gap-3 sm:grid-cols-[10rem_minmax(0,1fr)]">
            <label className="block text-xs font-medium text-slate-700">
              Date
              <input type="date" className={`${inputBase} mt-1 w-full`} value={saisie.date} disabled={figee}
                onChange={(e) => setSaisie((s) => ({ ...s, date: e.target.value }))} />
            </label>
            <label className="block text-xs font-medium text-slate-700">
              Libellé de l'écriture
              <input className={`${inputBase} mt-1 w-full`} value={saisie.libelle} disabled={figee} maxLength={255}
                onChange={(e) => setSaisie((s) => ({ ...s, libelle: e.target.value }))} />
            </label>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[56rem] text-sm">
              <thead>
                <tr className="text-left text-xs font-medium uppercase tracking-wide text-slate-500">
                  <th className="w-28 py-1.5 pr-2">Compte</th>
                  <th className="py-1.5 pr-2">Libellé du compte</th>
                  <th className="w-24 py-1.5 pr-2">Auxiliaire</th>
                  <th className="py-1.5 pr-2">Libellé de la ligne</th>
                  <th className="w-28 py-1.5 pr-2 text-right">Débit</th>
                  <th className="w-28 py-1.5 pr-2 text-right">Crédit</th>
                  {!figee && <th className="w-8" />}
                </tr>
              </thead>
              <tbody>
                {saisie.lignes.map((l, i) => (
                  <tr key={i} className="align-top">
                    {['compte', 'compte_lib', 'aux_num', 'libelle', 'debit', 'credit'].map((champ) => (
                      <td key={champ} className="py-1 pr-2">
                        <input
                          className={`${inputBase} w-full py-1.5 ${['debit', 'credit'].includes(champ) ? 'tabular text-right' : ''} ${champ === 'compte' && !l.compte.trim() && !figee ? 'ring-amber-400 bg-amber-50' : ''}`}
                          value={l[champ]}
                          disabled={figee}
                          inputMode={['debit', 'credit'].includes(champ) ? 'decimal' : undefined}
                          placeholder={champ === 'compte' ? 'À saisir' : ''}
                          aria-label={`Ligne ${i + 1} : ${{ compte: 'compte', compte_lib: 'libellé du compte', aux_num: 'compte auxiliaire', libelle: 'libellé', debit: 'débit', credit: 'crédit' }[champ]}`}
                          onChange={(e) => changerLigne(i, champ, e.target.value)}
                        />
                      </td>
                    ))}
                    {!figee && (
                      <td className="py-1">
                        <Button variant="ghost" size="sm" disabled={saisie.lignes.length <= 2} aria-label={`Supprimer la ligne ${i + 1}`}
                          onClick={() => setSaisie((s) => ({ ...s, lignes: s.lignes.filter((_, j) => j !== i) }))}>×</Button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t border-slate-200 text-sm">
                  <td colSpan={4} className="py-2 pr-2">
                    {!figee && (
                      <Button variant="ghost" size="sm" disabled={saisie.lignes.length >= 200}
                        onClick={() => setSaisie((s) => ({ ...s, lignes: [...s.lignes, { ...LIGNE_VIDE, libelle: s.libelle }] }))}>
                        + Ajouter une ligne
                      </Button>
                    )}
                  </td>
                  <td className="tabular py-2 pr-2 text-right font-medium">{euros((controle.debit ?? sommer(saisie.lignes, 'debit')) / 100)}</td>
                  <td className="tabular py-2 pr-2 text-right font-medium">{euros((controle.credit ?? sommer(saisie.lignes, 'credit')) / 100)}</td>
                  {!figee && <td />}
                </tr>
              </tfoot>
            </table>
          </div>

          {!figee && (
            <p className={`text-sm ${controle.erreur ? 'text-amber-800' : 'text-emerald-700'}`} role="status">
              {controle.erreur || 'Écriture équilibrée et complète : prête à être validée.'}
            </p>
          )}
          {correction.pennylane_id ? (
            <p className="text-sm text-violet-700">
              Envoyée dans Pennylane le {dateFr(correction.date_envoi)} (pièce FECSCAN-{auditId}-{correction.id}) : toute modification se fait désormais dans Pennylane.
            </p>
          ) : correction.statut === 'VALIDEE' && correction.date_validation && (
            <p className="text-sm text-emerald-700">Validée le {dateFr(correction.date_validation)} : incluse dans les exports.</p>
          )}

          <label className="block text-xs font-medium text-slate-700">
            Commentaire
            <textarea rows={2} className={`${inputBase} mt-1 w-full`} value={saisie.commentaire} maxLength={2000}
              placeholder="Justification, pièce consultée, accord du client…"
              onChange={(e) => setSaisie((s) => ({ ...s, commentaire: e.target.value }))} />
          </label>

          {erreur && <Alert>{erreur}</Alert>}

          <div className="flex flex-wrap gap-2">
            {!figee && (
              <>
                <Button onClick={() => envoyer('valider', 'VALIDEE')} disabled={Boolean(envoi) || Boolean(controle.erreur)}>
                  {envoi === 'valider' && <Spinner />} Valider l'écriture
                </Button>
                <Button variant="secondary" onClick={() => envoyer('enregistrer')} disabled={Boolean(envoi) || !modifiee}>
                  {envoi === 'enregistrer' && <Spinner />} Enregistrer le brouillon
                </Button>
                <Button variant="danger" onClick={() => envoyer('rejeter', 'REJETEE')} disabled={Boolean(envoi)}>
                  Rejeter
                </Button>
              </>
            )}
            {figee && (
              <>
                {!correction.pennylane_id && (
                  <Button variant="secondary" onClick={() => envoyer('rouvrir', 'PROPOSEE')} disabled={Boolean(envoi)}>
                    {envoi === 'rouvrir' && <Spinner />} {correction.statut === 'VALIDEE' ? 'Annuler la validation' : 'Remettre en proposition'}
                  </Button>
                )}
                {saisie.commentaire !== (correction.commentaire || '') && (
                  <Button variant="ghost" onClick={() => envoyer('commentaire')} disabled={Boolean(envoi)}>Enregistrer le commentaire</Button>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </article>
  )
}

function sommer(lignes, champ) {
  return lignes.reduce((s, l) => s + centimes(lireMontant(l[champ])), 0)
}
