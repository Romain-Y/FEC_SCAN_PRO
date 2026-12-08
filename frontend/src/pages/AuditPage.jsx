import { Fragment, useEffect, useMemo, useState } from 'react'
import { Cell, Pie, PieChart, Tooltip } from 'recharts'
import { deleteResource, downloadFile, getJSON, sendJSON } from '../api'
import { GRAVITES, REVUES, STATUTS_AUDIT, dateFr, dateHeureFr, euros, nombre } from '../format'
import { Alert, Badge, Button, Card, Check, Spinner, Stat, inputBase, inputClass } from '../components/ui'
import Corrections from '../components/Corrections'

const PAR_PAGE = 50

function compterRevue(anomalies) {
  const revue = Object.fromEntries(Object.keys(REVUES).map((k) => [k, 0]))
  anomalies.forEach((a) => { revue[a.statut_revue] += 1 })
  return revue
}

export default function AuditPage({ id, regles, onDeleted }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')
  const [exporting, setExporting] = useState('')

  useEffect(() => {
    let actif = true
    getJSON(`/audits/${id}/`)
      .then((d) => actif && setData(d))
      .catch((e) => actif && setError(e.message))
    return () => { actif = false }
  }, [id])

  const reglesParCode = useMemo(() => Object.fromEntries(regles.map((r) => [r.code, r])), [regles])

  if (error) return <Alert>{error}</Alert>
  if (!data) {
    return <div className="flex items-center gap-2 py-20 text-sm text-slate-500"><Spinner /> Chargement de l'audit…</div>
  }

  const { audit, metadonnees: meta, stats, anomalies } = data
  const revue = compterRevue(anomalies)
  const traitees = anomalies.length - revue.A_REVOIR

  // Met à jour localement des anomalies après un enregistrement côté serveur.
  const appliquer = (miseAJour) => setData((d) => ({ ...d, anomalies: d.anomalies.map(miseAJour) }))

  const reviser = async (anomalie, changements) => {
    setActionError('')
    try {
      const maj = await sendJSON(`/anomalies/${anomalie.id}/`, 'PATCH', changements)
      appliquer((a) => (a.id === maj.id ? maj : a))
    } catch (e) {
      setActionError(e.message)
    }
  }

  const reviserRegle = async (code, statut) => {
    setActionError('')
    try {
      await sendJSON(`/audits/${id}/revue/`, 'POST', { regle: code, statut_revue: statut })
      appliquer((a) => (a.regle === code ? { ...a, statut_revue: statut } : a))
    } catch (e) {
      setActionError(e.message)
    }
  }

  const exporter = async (format) => {
    setExporting(format)
    setActionError('')
    try {
      await downloadFile(`/audits/${id}/export/${format}/`, `audit_${id}.${format === 'excel' ? 'xlsx' : 'pdf'}`)
    } catch (e) {
      setActionError(e.message)
    } finally {
      setExporting('')
    }
  }

  const supprimer = async () => {
    if (!window.confirm(`Supprimer définitivement l'audit de « ${audit.client} » et sa revue ?`)) return
    try {
      await deleteResource(`/audits/${id}/`)
      onDeleted()
    } catch (e) {
      setActionError(e.message)
    }
  }

  const statut = STATUTS_AUDIT[audit.statut] || STATUTS_AUDIT.AVERTISSEMENT
  const ecart = Math.round((meta.total_debit - meta.total_credit) * 100) / 100

  return (
    <div className="space-y-6">
      {/* En-tête */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="truncate text-xl font-semibold text-slate-900">{audit.client}</h1>
            <Badge className={statut.badge}>{statut.label}</Badge>
          </div>
          <p className="mt-1 text-sm text-slate-500">
            {audit.siren && <>SIREN {audit.siren.replace(/(\d{3})(\d{3})(\d{3})/, '$1 $2 $3')} · </>}
            Exercice du {dateFr(meta.exercice_debut)} au {dateFr(meta.exercice_fin)}
            {meta.exercice_source && meta.exercice_source !== 'saisi' && <span className="text-slate-400"> ({meta.exercice_source})</span>}
          </p>
          <p className="mt-0.5 text-xs text-slate-400">{audit.fichier} · analysé le {dateHeureFr(audit.date)}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => exporter('pdf')} disabled={Boolean(exporting)}>
            {exporting === 'pdf' ? <Spinner /> : null} Rapport PDF
          </Button>
          <Button variant="secondary" onClick={() => exporter('excel')} disabled={Boolean(exporting)}>
            {exporting === 'excel' ? <Spinner /> : null} Export Excel
          </Button>
          {data.corrections?.length > 0 && (
            <Button variant="secondary" onClick={() => document.getElementById('ecritures-correction')?.scrollIntoView({ behavior: 'smooth' })}>
              Corrections proposées ({data.corrections.filter((c) => c.statut === 'VALIDEE').length}/{data.corrections.length} validées)
            </Button>
          )}
          <Button variant="danger" onClick={supprimer}>Supprimer</Button>
        </div>
      </div>

      {actionError && <Alert>{actionError}</Alert>}
      {meta.avertissements?.map((a) => <Alert key={a} tone="warning">{a}</Alert>)}
      {meta.anomalies_tronquees && (
        <Alert tone="warning">
          Ce fichier contient un très grand nombre d'anomalies : la liste détaillée est limitée aux 5 000 premières par contrôle. Les compteurs restent exacts.
        </Alert>
      )}

      {/* Indicateurs */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Lignes analysées" value={nombre(meta.nb_lignes)} hint={`${meta.journaux?.length || 0} journaux`} />
        <Stat label="Anomalies" value={nombre(stats.total_anomalies)} tone={stats.par_gravite?.CRITIQUE ? 'danger' : undefined}
          hint={`${stats.par_gravite?.CRITIQUE || 0} critiques · ${stats.par_gravite?.HAUTE || 0} hautes · ${stats.par_gravite?.MOYENNE || 0} moyennes`} />
        <Stat label="Montant concerné" value={euros(stats.montant_risque)} hint="Chaque ligne n'est comptée qu'une fois" />
        <div className="rounded-xl border border-slate-200 bg-white px-5 py-4 shadow-sm">
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Avancement de la revue</p>
          <p className="tabular mt-1 text-2xl font-semibold text-slate-900">
            {anomalies.length ? Math.round((traitees / anomalies.length) * 100) : 100} %
          </p>
          <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-100">
            <div className="h-full rounded-full bg-emerald-500 transition-all" style={{ width: `${anomalies.length ? (traitees / anomalies.length) * 100 : 100}%` }} />
          </div>
          <p className="mt-1.5 text-xs text-slate-500">Justifiées : {nombre(revue.JUSTIFIEE)} · à corriger : {nombre(revue.A_CORRIGER)} · corrigées : {nombre(revue.CORRIGEE)}</p>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
        {/* Contrôles d'intégrité */}
        <Card title="Intégrité du fichier">
          <ul className="divide-y divide-slate-100">
            <Check ok={meta.structure_valide} label="Structure DGFiP (18 colonnes)">
              {meta.structure_valide ? 'Toutes les colonnes obligatoires sont présentes.' : <>Colonnes manquantes : {meta.colonnes_manquantes.join(', ')}</>}
            </Check>
            <Check ok={meta.equilibre} label="Équilibre débit / crédit">
              <span className="tabular">Débit {euros(meta.total_debit)} · Crédit {euros(meta.total_credit)}</span>
              {!meta.equilibre && <span className="block font-medium text-red-700">Écart de {euros(ecart)}</span>}
            </Check>
            <Check ok={!meta.dates_invalides} label="Dates d'écriture lisibles">
              {meta.dates_invalides ? `${nombre(meta.dates_invalides)} date(s) absente(s) ou illisible(s)` : 'Format AAAAMMJJ respecté.'}
            </Check>
            <Check ok={!meta.montants_invalides && !meta.nb_lignes_ignorees} label="Lecture du fichier">
              {meta.separateur} · {meta.encodage}
              {meta.montants_invalides > 0 && <span className="block">{nombre(meta.montants_invalides)} montant(s) illisible(s) comptés à zéro</span>}
              {meta.nb_lignes_ignorees > 0 && <span className="block">{nombre(meta.nb_lignes_ignorees)} ligne(s) mal formée(s) ignorée(s)</span>}
            </Check>
          </ul>
        </Card>

        <SyntheseRegles stats={stats} anomalies={anomalies} reglesParCode={reglesParCode} onRevue={reviserRegle} />
      </div>

      <TableAnomalies anomalies={anomalies} reglesParCode={reglesParCode} onRevue={reviser} />

      <Corrections
        auditId={id}
        corrections={data.corrections || []}
        companyId={audit.pennylane_company_id}
        onChange={(maj) => setData((d) => ({ ...d, corrections: d.corrections.map((c) => (c.id === maj.id ? maj : c)) }))}
        onReplace={(corrections) => setData((d) => ({ ...d, corrections }))}
      />
    </div>
  )
}

function SyntheseRegles({ stats, anomalies, reglesParCode, onRevue }) {
  const [ouverte, setOuverte] = useState(null)
  const parRegle = Object.entries(stats.par_regle || {})
  const restantes = useMemo(() => {
    const r = {}
    anomalies.forEach((a) => { if (a.statut_revue === 'A_REVOIR') r[a.regle] = (r[a.regle] || 0) + 1 })
    return r
  }, [anomalies])

  const donnees = Object.entries(GRAVITES)
    .map(([g, info]) => ({ name: info.label, value: stats.par_gravite?.[g] || 0, color: info.color }))
    .filter((d) => d.value > 0)

  if (!parRegle.length) {
    return (
      <Card title="Synthèse par contrôle">
        <p className="py-8 text-center text-sm text-emerald-700">Aucune anomalie détectée : le fichier passe tous les contrôles.</p>
      </Card>
    )
  }

  return (
    <Card title="Synthèse par contrôle">
      <div className="flex flex-col gap-5 sm:flex-row">
        <div className="mx-auto shrink-0">
          <PieChart width={144} height={144}>
            <Pie data={donnees} dataKey="value" nameKey="name" innerRadius={42} outerRadius={66} paddingAngle={2} stroke="none" isAnimationActive={false}>
              {donnees.map((d) => <Cell key={d.name} fill={d.color} />)}
            </Pie>
            <Tooltip formatter={(v) => nombre(v)} />
          </PieChart>
          <ul className="mt-2 space-y-0.5 text-xs text-slate-600">
            {donnees.map((d) => (
              <li key={d.name} className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: d.color }} />{d.name} : {nombre(d.value)}
              </li>
            ))}
          </ul>
        </div>
        <ul className="min-w-0 flex-1 divide-y divide-slate-100">
          {parRegle.map(([code, nb]) => {
            const regle = reglesParCode[code] || { titre: code, gravite: 'MOYENNE' }
            return (
              <li key={code} className="py-2">
                <button type="button" onClick={() => setOuverte(ouverte === code ? null : code)} className="flex w-full items-center gap-2 text-left">
                  <span className={`h-2 w-2 shrink-0 rounded-full ${GRAVITES[regle.gravite]?.dot}`} />
                  <span className="min-w-0 flex-1 truncate text-sm text-slate-800">{regle.titre}</span>
                  {restantes[code] ? <span className="text-xs text-slate-400">{nombre(restantes[code])} à revoir</span> : <span className="text-xs text-emerald-600">revue faite</span>}
                  <span className="tabular w-10 text-right text-sm font-semibold text-slate-900">{nombre(nb)}</span>
                </button>
                {ouverte === code && (
                  <div className="mt-2 space-y-2 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                    <p>{regle.explication}</p>
                    <p><span className="font-medium text-slate-800">Recommandation : </span>{regle.conseil}</p>
                    <div className="flex flex-wrap gap-2 pt-1">
                      <Button size="sm" variant="secondary" onClick={() => onRevue(code, 'JUSTIFIEE')}>Tout marquer justifié</Button>
                      <Button size="sm" variant="secondary" onClick={() => onRevue(code, 'A_CORRIGER')}>Tout marquer à corriger</Button>
                      <Button size="sm" variant="ghost" onClick={() => onRevue(code, 'A_REVOIR')}>Réinitialiser</Button>
                    </div>
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      </div>
    </Card>
  )
}

function TableAnomalies({ anomalies, reglesParCode, onRevue }) {
  const [gravite, setGravite] = useState('')
  const [regle, setRegle] = useState('')
  const [revue, setRevue] = useState('')
  const [recherche, setRecherche] = useState('')
  const [tri, setTri] = useState({ cle: '', sens: 1 })
  const [page, setPage] = useState(1)
  const [ouverte, setOuverte] = useState(null)
  const [brouillon, setBrouillon] = useState('')

  const reglesPresentes = useMemo(() => [...new Set(anomalies.map((a) => a.regle))], [anomalies])

  const filtrees = useMemo(() => {
    const q = recherche.trim().toLowerCase()
    let liste = anomalies.filter((a) =>
      (!gravite || a.gravite === gravite)
      && (!regle || a.regle === regle)
      && (!revue || a.statut_revue === revue)
      && (!q || [a.compte, a.compte_lib, a.libelle, a.piece, a.ecriture_num, a.journal, a.detail, a.commentaire]
        .some((v) => String(v || '').toLowerCase().includes(q))),
    )
    if (tri.cle) {
      liste = [...liste].sort((x, y) => {
        const a = x[tri.cle], b = y[tri.cle]
        return (a > b ? 1 : a < b ? -1 : 0) * tri.sens
      })
    }
    return liste
  }, [anomalies, gravite, regle, revue, recherche, tri])

  const pages = Math.max(1, Math.ceil(filtrees.length / PAR_PAGE))
  const pageCourante = Math.min(page, pages)
  const visibles = filtrees.slice((pageCourante - 1) * PAR_PAGE, pageCourante * PAR_PAGE)

  const filtre = (setter) => (e) => { setter(e.target.value); setPage(1) }
  const trier = (cle) => setTri((t) => ({ cle, sens: t.cle === cle ? -t.sens : cle === 'montant' ? -1 : 1 }))
  const fleche = (cle) => (tri.cle === cle ? (tri.sens > 0 ? ' ↑' : ' ↓') : '')

  const ouvrirCommentaire = (a) => {
    setOuverte(ouverte === a.id ? null : a.id)
    setBrouillon(a.commentaire || '')
  }

  const selectClass = `${inputBase} py-1.5`

  return (
    <Card
      title={`Anomalies (${nombre(filtrees.length)}${filtrees.length !== anomalies.length ? ` sur ${nombre(anomalies.length)}` : ''})`}
      actions={
        <>
          <input className={`${inputBase} w-56 py-1.5`} placeholder="Compte, libellé, pièce…" value={recherche} onChange={filtre(setRecherche)} aria-label="Rechercher" />
          <select className={selectClass} value={gravite} onChange={filtre(setGravite)} aria-label="Gravité">
            <option value="">Toutes gravités</option>
            {Object.entries(GRAVITES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
          <select className={`${selectClass} max-w-56`} value={regle} onChange={filtre(setRegle)} aria-label="Contrôle">
            <option value="">Tous les contrôles</option>
            {reglesPresentes.map((code) => <option key={code} value={code}>{reglesParCode[code]?.titre || code}</option>)}
          </select>
          <select className={selectClass} value={revue} onChange={filtre(setRevue)} aria-label="Statut de revue">
            <option value="">Tous statuts</option>
            {Object.entries(REVUES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </>
      }
    >
      {anomalies.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-500">Aucune anomalie.</p>
      ) : (
        <>
          <div className="-mx-5 -mt-5 overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Gravité</th>
                  <th className="px-3 py-2.5">Contrôle</th>
                  <th className="cursor-pointer px-3 py-2.5 hover:text-slate-900" onClick={() => trier('date')}>Date{fleche('date')}</th>
                  <th className="px-3 py-2.5">Jnl / N°</th>
                  <th className="cursor-pointer px-3 py-2.5 hover:text-slate-900" onClick={() => trier('compte')}>Compte{fleche('compte')}</th>
                  <th className="px-3 py-2.5">Libellé</th>
                  <th className="cursor-pointer px-3 py-2.5 text-right hover:text-slate-900" onClick={() => trier('montant')}>Montant{fleche('montant')}</th>
                  <th className="px-3 py-2.5">Revue</th>
                  <th className="px-4 py-2.5"><span className="sr-only">Commentaire</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {visibles.map((a) => (
                  <Fragment key={a.id}>
                    <tr className={`align-top hover:bg-slate-50/70 ${a.statut_revue !== 'A_REVOIR' ? 'text-slate-500' : ''}`}>
                      <td className="px-4 py-2.5"><Badge className={GRAVITES[a.gravite]?.badge}>{GRAVITES[a.gravite]?.label}</Badge></td>
                      <td className="max-w-64 px-3 py-2.5">
                        <p className="font-medium text-slate-800" title={reglesParCode[a.regle]?.explication}>{a.titre}</p>
                        {a.detail && <p className="text-xs text-slate-500">{a.detail}</p>}
                      </td>
                      <td className="tabular whitespace-nowrap px-3 py-2.5">{dateFr(a.date)}</td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-xs">
                        <span className="font-medium">{a.journal}</span>{a.ecriture_num && <span className="text-slate-500"> · {a.ecriture_num}</span>}
                        {a.piece && <p className="text-slate-400">Pièce {a.piece}</p>}
                      </td>
                      <td className="px-3 py-2.5">
                        <p className="tabular whitespace-nowrap">{a.compte}</p>
                        {a.compte_lib && <p className="max-w-40 truncate text-xs text-slate-500" title={a.compte_lib}>{a.compte_lib}</p>}
                      </td>
                      <td className="max-w-72 px-3 py-2.5"><p className="line-clamp-2" title={a.libelle}>{a.libelle}</p></td>
                      <td className="tabular whitespace-nowrap px-3 py-2.5 text-right">
                        {a.ligne == null ? (
                          // Anomalie sur un solde de compte : seul le solde est pertinent.
                          a.montant ? <span title={`Total débit ${euros(a.debit)} · total crédit ${euros(a.credit)}`}>{euros(a.montant)} <span className="text-xs text-slate-400">solde</span></span> : null
                        ) : (
                          <>
                            {a.debit ? <span>{euros(a.debit)} <span className="text-xs text-slate-400">D</span></span> : null}
                            {a.credit ? <span className="block">{euros(a.credit)} <span className="text-xs text-slate-400">C</span></span> : null}
                          </>
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        <select
                          value={a.statut_revue}
                          onChange={(e) => onRevue(a, { statut_revue: e.target.value })}
                          className={`rounded-md border-0 py-1 pl-2 pr-7 text-xs font-medium ring-1 ring-inset ${REVUES[a.statut_revue].select}`}
                          aria-label="Statut de revue"
                        >
                          {Object.entries(REVUES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                        </select>
                      </td>
                      <td className="px-4 py-2.5">
                        <button type="button" onClick={() => ouvrirCommentaire(a)} className={`rounded-md p-1 hover:bg-slate-100 ${a.commentaire ? 'text-slate-900' : 'text-slate-300'}`} title={a.commentaire || 'Ajouter un commentaire'} aria-label="Commentaire">
                          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" d="M7.5 8.25h9m-9 3H12m-9.75 1.51c0 1.6 1.123 2.994 2.707 3.227 1.129.166 2.27.293 3.423.379.35.026.67.21.865.501L12 21l2.755-4.133a1.14 1.14 0 0 1 .865-.501 48.172 48.172 0 0 0 3.423-.379c1.584-.233 2.707-1.626 2.707-3.228V6.741c0-1.602-1.123-2.995-2.707-3.228A48.394 48.394 0 0 0 12 3c-2.392 0-4.744.175-7.043.513C3.373 3.746 2.25 5.14 2.25 6.741v6.018Z" /></svg>
                        </button>
                      </td>
                    </tr>
                    {ouverte === a.id && (
                      <tr className="bg-slate-50">
                        <td colSpan={9} className="px-4 py-3">
                          <div className="flex flex-col gap-2 sm:flex-row sm:items-start">
                            <textarea
                              autoFocus
                              rows={2}
                              className={`${inputClass} flex-1`}
                              placeholder="Justification, échange avec le client, correction à passer…"
                              value={brouillon}
                              onChange={(e) => setBrouillon(e.target.value)}
                              maxLength={2000}
                            />
                            <div className="flex gap-2">
                              <Button size="sm" onClick={() => { onRevue(a, { commentaire: brouillon }); setOuverte(null) }}>Enregistrer</Button>
                              <Button size="sm" variant="ghost" onClick={() => setOuverte(null)}>Annuler</Button>
                            </div>
                          </div>
                          {a.ligne && <p className="mt-2 text-xs text-slate-400">Ligne {a.ligne} du fichier FEC</p>}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          {filtrees.length === 0 && <p className="py-6 text-center text-sm text-slate-500">Aucune anomalie ne correspond aux filtres.</p>}
          {pages > 1 && (
            <div className="mt-4 flex items-center justify-between text-sm">
              <span className="text-slate-500">Page {pageCourante} sur {pages}</span>
              <div className="flex gap-2">
                <Button variant="secondary" size="sm" disabled={pageCourante === 1} onClick={() => setPage(pageCourante - 1)}>Précédent</Button>
                <Button variant="secondary" size="sm" disabled={pageCourante === pages} onClick={() => setPage(pageCourante + 1)}>Suivant</Button>
              </div>
            </div>
          )}
        </>
      )}
    </Card>
  )
}
