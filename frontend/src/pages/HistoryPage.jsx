import { useEffect, useMemo, useState } from 'react'
import { deleteResource, getJSON } from '../api'
import { STATUTS_AUDIT, dateFr, dateHeureFr, euros, nombre } from '../format'
import { Alert, Badge, Button, Card, Spinner, inputBase } from '../components/ui'

export default function HistoryPage({ onOpen, onNew }) {
  const [audits, setAudits] = useState(null)
  const [error, setError] = useState('')
  const [recherche, setRecherche] = useState('')
  const [statut, setStatut] = useState('')

  useEffect(() => {
    let actif = true
    getJSON('/historique/')
      .then((d) => actif && setAudits(d))
      .catch((e) => actif && setError(e.message))
    return () => { actif = false }
  }, [])

  const filtres = useMemo(() => {
    const q = recherche.trim().toLowerCase()
    return (audits || []).filter((a) =>
      (!statut || a.statut === statut)
      && (!q || [a.client, a.siren, a.fichier, String(a.exercice_annee || '')].some((v) => (v || '').toLowerCase().includes(q))))
  }, [audits, recherche, statut])

  const supprimer = async (audit) => {
    if (!window.confirm(`Supprimer définitivement l'audit de « ${audit.client} » (${audit.fichier}) ?`)) return
    try {
      await deleteResource(`/audits/${audit.id}/`)
      setAudits((liste) => liste.filter((a) => a.id !== audit.id))
    } catch (e) {
      setError(e.message)
    }
  }

  if (error && !audits) return <Alert>{error}</Alert>
  if (!audits) return <div className="flex items-center gap-2 py-20 text-sm text-slate-500"><Spinner /> Chargement…</div>

  if (audits.length === 0) {
    return (
      <Card>
        <div className="py-12 text-center">
          <p className="font-medium text-slate-900">Aucun audit pour le moment</p>
          <p className="mt-1 text-sm text-slate-500">Les audits que vous lancez sont enregistrés ici avec leur revue.</p>
          <Button className="mt-5" onClick={onNew}>Lancer un premier audit</Button>
        </div>
      </Card>
    )
  }

  return (
    <Card
      title={`Audits enregistrés (${nombre(filtres.length)})`}
      actions={
        <>
          <input className={`${inputBase} w-64 py-1.5`} placeholder="Client, SIREN, fichier, année…" value={recherche} onChange={(e) => setRecherche(e.target.value)} aria-label="Rechercher" />
          <select className={`${inputBase} py-1.5`} value={statut} onChange={(e) => setStatut(e.target.value)} aria-label="Conclusion">
            <option value="">Toutes conclusions</option>
            {Object.entries(STATUTS_AUDIT).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </>
      }
    >
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      <div className="-mx-5 -my-5 overflow-x-auto">
        <table className="min-w-full text-left text-sm">
          <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium text-slate-500">
            <tr>
              <th className="px-5 py-2.5">Client</th>
              <th className="px-3 py-2.5">Exercice</th>
              <th className="px-3 py-2.5">Conclusion</th>
              <th className="px-3 py-2.5 text-right">Anomalies</th>
              <th className="px-3 py-2.5">Revue</th>
              <th className="px-3 py-2.5 text-right">Montant concerné</th>
              <th className="px-3 py-2.5">Analysé le</th>
              <th className="px-5 py-2.5"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {filtres.map((a) => {
              const statutInfo = STATUTS_AUDIT[a.statut] || STATUTS_AUDIT.AVERTISSEMENT
              const traitees = a.total_anomalies - (a.anomalies_a_revoir ?? a.total_anomalies)
              return (
                <tr key={a.id} className="cursor-pointer hover:bg-slate-50" onClick={() => onOpen(a.id)}>
                  <td className="px-5 py-3">
                    <p className="font-medium text-slate-900">{a.client}</p>
                    <p className="max-w-64 truncate text-xs text-slate-500">{a.siren && `${a.siren} · `}{a.fichier}</p>
                  </td>
                  <td className="tabular whitespace-nowrap px-3 py-3 text-xs text-slate-600">
                    {a.exercice_debut ? <>{dateFr(a.exercice_debut)}<br />{dateFr(a.exercice_fin)}</> : '—'}
                  </td>
                  <td className="px-3 py-3"><Badge className={statutInfo.badge}>{statutInfo.label}</Badge></td>
                  <td className="tabular px-3 py-3 text-right font-medium">{nombre(a.total_anomalies)}</td>
                  <td className="px-3 py-3">
                    {a.total_anomalies === 0 ? <span className="text-xs text-slate-400">—</span> : (
                      <div className="w-24">
                        <div className="h-1.5 overflow-hidden rounded-full bg-slate-100">
                          <div className="h-full rounded-full bg-emerald-500" style={{ width: `${(traitees / a.total_anomalies) * 100}%` }} />
                        </div>
                        <p className="mt-1 text-xs text-slate-500">{a.anomalies_a_revoir ? `${nombre(a.anomalies_a_revoir)} à revoir` : 'Terminée'}</p>
                      </div>
                    )}
                  </td>
                  <td className="tabular whitespace-nowrap px-3 py-3 text-right">{euros(a.montant_risque)}</td>
                  <td className="whitespace-nowrap px-3 py-3 text-xs text-slate-500">{dateHeureFr(a.date)}</td>
                  <td className="px-5 py-3 text-right">
                    <Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); supprimer(a) }} aria-label={`Supprimer l'audit de ${a.client}`}>Supprimer</Button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {filtres.length === 0 && <p className="py-8 text-center text-sm text-slate-500">Aucun audit ne correspond à la recherche.</p>}
      </div>
    </Card>
  )
}
