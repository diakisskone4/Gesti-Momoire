import { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle2, Clock, Undo2 } from 'lucide-react';

import { describeError } from '../../api/client';
import { adminProjectsApi } from '../../api/services';
import { useToast } from '../../context/ToastContext';
import { formatDate, formatDateTime } from '../../lib/format';
import type { AdminProject, AnnouncementAction } from '../../lib/models';
import { PROJECT_STATUS_LABELS } from '../../lib/roles';

const FILTERS = ['', 'DRAFT', 'IN_PROGRESS', 'REVIEW', 'VALIDATED', 'ARCHIVED'];
const ACTIONS: Record<AnnouncementAction, { label: string; confirm: (n: number) => string; ok: string }> = {
  validation: {
    label: 'Annoncer la validation',
    confirm: n => `Valider ${n} mémoire(s) et prévenir leur(s) auteur(s) ? Le statut passera à « Validé ».`,
    ok: 'Validation annoncée',
  },
  effacement: {
    label: 'Avertir : brouillon effacé dans 24 h',
    confirm: n => `Prévenir l'auteur de ${n} brouillon(s) qu'il sera effacé dans 24 heures ?\n\n`
      + "Passé ce délai, le brouillon ira dans sa corbeille (restaurable 30 jours), sauf s'il a repris la rédaction.",
    ok: 'Avertissement envoyé',
  },
  annuler_effacement: {
    label: "Annuler l'effacement",
    confirm: n => `Annuler l'effacement prévu de ${n} brouillon(s) ?`,
    ok: 'Effacement annulé',
  },
};

/** Administration : tous les mémoires des utilisateurs et annonces à leurs auteurs. */
export default function AdminProjects({ onChanged }: { onChanged?: () => void }) {
  const toast = useToast();
  const [projects, setProjects] = useState<AdminProject[] | null>(null);
  const [status, setStatus] = useState('');
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const t = setTimeout(() => setDebounced(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);

  const load = useCallback(() => {
    adminProjectsApi.list({ status: status || undefined, search: debounced || undefined })
      .then(list => { setProjects(list); setError(''); setSelected(new Set()); })
      .catch(err => setError(describeError(err, 'Impossible de charger les mémoires.')));
  }, [status, debounced]);
  useEffect(load, [load]);

  const chosen = useMemo(() => projects?.filter(p => selected.has(p.id)) ?? [], [projects, selected]);
  const allChecked = !!projects?.length && projects.every(p => selected.has(p.id));

  const toggle = (id: number) => setSelected(s => {
    const next = new Set(s);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const toggleAll = () => setSelected(allChecked ? new Set() : new Set(projects?.map(p => p.id)));

  const announce = async (action: AnnouncementAction) => {
    if (!chosen.length || !window.confirm(ACTIONS[action].confirm(chosen.length))) return;
    setBusy(true);
    try {
      const res = await adminProjectsApi.announce(action, chosen.map(p => p.id), message.trim());
      const skipped = res.skipped.length ? ` ${res.skipped.length} ignoré(s) (statut ne convenant pas).` : '';
      toast.success(ACTIONS[action].ok, `${res.done.length} mémoire(s) concerné(s).${skipped}`);
      setMessage('');
      load();
      onChanged?.();
    } catch (err) {
      toast.error('Annonce impossible', describeError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="ws-head"><div><h2 style={{ fontSize: 20 }}>Mémoires des utilisateurs</h2>
        <p>Cochez des mémoires pour annoncer leur validation, ou avertir que des brouillons seront effacés dans 24 heures.</p></div>
        <button className="btn hide-mobile" onClick={load}>Actualiser</button></div>

      <div className="toolbar">
        <div className="tabs" role="tablist">
          {FILTERS.map(s => (
            <button key={s || 'all'} className={`tab${status === s ? ' active' : ''}`} role="tab" aria-selected={status === s}
                    onClick={() => setStatus(s)}>{s ? PROJECT_STATUS_LABELS[s] : 'Tous'}</button>
          ))}
        </div>
        <input className="search" type="search" placeholder="Titre, nom ou email de l'auteur..." value={search}
               onChange={e => setSearch(e.target.value)} aria-label="Rechercher un mémoire" />
      </div>

      {chosen.length > 0 && (
        <section className="panel announce-panel" aria-label="Annonce">
          <strong>{chosen.length} mémoire(s) sélectionné(s)</strong>
          <label className="form-field" style={{ margin: 0 }}>Message ajouté à l'annonce (facultatif)
            <textarea maxLength={500} value={message} onChange={e => setMessage(e.target.value)}
                      placeholder="Ex. : Félicitations ! Pensez à télécharger votre version finale." />
          </label>
          <div className="actions" style={{ marginTop: 0, flexWrap: 'wrap' }}>
            <button className="btn primary" disabled={busy} onClick={() => announce('validation')}>
              <CheckCircle2 size={15} aria-hidden="true" /> {ACTIONS.validation.label}</button>
            <button className="btn warn" disabled={busy} onClick={() => announce('effacement')}>
              <Clock size={15} aria-hidden="true" /> {ACTIONS.effacement.label}</button>
            {chosen.some(p => p.deletion_due_at) && (
              <button className="btn" disabled={busy} onClick={() => announce('annuler_effacement')}>
                <Undo2 size={15} aria-hidden="true" /> {ACTIONS.annuler_effacement.label}</button>
            )}
          </div>
        </section>
      )}

      {error && <div className="error">{error}</div>}
      <div className="table-wrap">
        <table className="cards-mobile">
          <thead>
            <tr>
              <th><input type="checkbox" checked={allChecked} onChange={toggleAll} aria-label="Tout sélectionner" /></th>
              <th>Mémoire</th><th>Auteur</th><th>Statut</th><th className="num">Chapitres</th><th>Modifié le</th>
            </tr>
          </thead>
          <tbody>
            {projects === null && <tr><td colSpan={6} className="muted">Chargement...</td></tr>}
            {projects?.length === 0 && <tr><td colSpan={6} className="muted">Aucun mémoire.</td></tr>}
            {projects?.map(p => (
              <tr key={p.id} className={selected.has(p.id) ? 'row-selected' : ''}>
                <td data-label="Choisir"><input type="checkbox" checked={selected.has(p.id)} onChange={() => toggle(p.id)}
                                                aria-label={`Sélectionner « ${p.title} »`} /></td>
                <td className="cell-title" data-label="Mémoire"><strong>{p.title}</strong>
                  {p.theme && <><br /><span className="muted">{p.theme}</span></>}</td>
                <td data-label="Auteur">{p.author_name}<br /><span className="muted">{p.author_email}</span></td>
                <td data-label="Statut">
                  <span className={`badge ${p.status}`}>{p.status_label}</span>
                  {p.deletion_due_at && <><br /><span className="due-badge">Effacé le {formatDateTime(p.deletion_due_at)}</span></>}
                </td>
                <td className="num" data-label="Chapitres">{p.chapters_count}</td>
                <td data-label="Modifié le">{formatDate(p.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
