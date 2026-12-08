// Mise en forme et libellés partagés.

const eurosFormat = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' })
const nombreFormat = new Intl.NumberFormat('fr-FR')

export const euros = (v) => eurosFormat.format(Number(v) || 0)
export const nombre = (v) => nombreFormat.format(Number(v) || 0)

export function dateFr(iso) {
  if (!iso) return ''
  const [a, m, j] = iso.slice(0, 10).split('-')
  return `${j}/${m}/${a}`
}

export function dateHeureFr(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })
}

export const GRAVITES = {
  CRITIQUE: { label: 'Critique', badge: 'bg-red-50 text-red-700 ring-red-600/20', dot: 'bg-red-600', color: '#dc2626' },
  HAUTE: { label: 'Haute', badge: 'bg-orange-50 text-orange-700 ring-orange-600/20', dot: 'bg-orange-500', color: '#f97316' },
  MOYENNE: { label: 'Moyenne', badge: 'bg-amber-50 text-amber-800 ring-amber-600/20', dot: 'bg-amber-400', color: '#fbbf24' },
}

export const STATUTS_AUDIT = {
  CONFORME: { label: 'Conforme', badge: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20' },
  AVERTISSEMENT: { label: 'Anomalies à examiner', badge: 'bg-amber-50 text-amber-800 ring-amber-600/20' },
  NON_CONFORME: { label: 'Non conforme', badge: 'bg-red-50 text-red-700 ring-red-600/20' },
}

export const REVUES = {
  A_REVOIR: { label: 'À revoir', select: 'bg-white text-slate-700 ring-slate-300' },
  JUSTIFIEE: { label: 'Justifiée', select: 'bg-emerald-50 text-emerald-800 ring-emerald-300' },
  A_CORRIGER: { label: 'À corriger', select: 'bg-red-50 text-red-800 ring-red-300' },
  CORRIGEE: { label: 'Corrigée', select: 'bg-sky-50 text-sky-800 ring-sky-300' },
}

// Nom officiel d'un FEC : <SIREN>FEC<AAAAMMJJ de clôture>
export function infosNomFichier(nom) {
  const m = /(\d{9})FEC(\d{4})(\d{2})(\d{2})/i.exec(nom || '')
  if (!m) return null
  const fin = `${m[2]}-${m[3]}-${m[4]}`
  const finDate = new Date(`${fin}T00:00:00`)
  if (Number.isNaN(finDate.getTime())) return { siren: m[1] }
  const debut = new Date(finDate)
  debut.setFullYear(debut.getFullYear() - 1)
  debut.setDate(debut.getDate() + 1)
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  return { siren: m[1], fin, debut: iso(debut) }
}

export const STATUTS_CORRECTION = {
  A_COMPLETER: { label: 'À compléter', badge: 'bg-amber-50 text-amber-800 ring-amber-600/20' },
  PROPOSEE: { label: 'Proposée', badge: 'bg-sky-50 text-sky-800 ring-sky-600/20' },
  VALIDEE: { label: 'Validée', badge: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20' },
  REJETEE: { label: 'Rejetée', badge: 'bg-slate-100 text-slate-600 ring-slate-500/20' },
}
