import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { describeError } from '../../api/client';
import { modelesApi, projectsApi } from '../../api/services';
import CoverFrame from '../../components/CoverFrame';
import { FeedMore, useFeed } from '../../components/Feed';
import Layout from '../../components/Layout';
import Modal from '../../components/Modal';
import { useToast } from '../../context/ToastContext';
import type { MemoirTemplate, Project } from '../../lib/models';
import '../../styles/workspace.css';

type LevelFilter = 'ALL' | 'LICENCE' | 'MASTER' | 'DOCTORAT';

const FILTERS: { key: LevelFilter; label: string }[] = [
  { key: 'ALL', label: 'Tous' },
  { key: 'LICENCE', label: 'Licence' },
  { key: 'MASTER', label: 'Master' },
  { key: 'DOCTORAT', label: 'Doctorat' },
];

/** Catalogue des modèles de mémoire : tous gratuits pendant l'abonnement. */
export default function TemplatesPage() {
  const navigate = useNavigate();
  const [templates, setTemplates] = useState<MemoirTemplate[] | null>(null);
  const [covers, setCovers] = useState<Record<string, string>>({});
  const [filter, setFilter] = useState<LevelFilter>('ALL');
  const [error, setError] = useState('');
  const [detail, setDetail] = useState<MemoirTemplate | null>(null);
  const [applyTo, setApplyTo] = useState<MemoirTemplate | null>(null);

  const load = useCallback(async () => {
    setError('');
    try {
      setTemplates(await modelesApi.list());
      setCovers({});
    } catch (err) {
      setError(describeError(err, 'Impossible de charger les modèles.'));
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const visible = useMemo(() => (templates ?? []).filter(t =>
    filter === 'ALL' || t.level === filter || t.level === ''), [templates, filter]);

  // Fil vertical : 6 modèles à la fois ; seules les pages de garde affichées sont chargées.
  const feed = useFeed(visible);
  const requested = useRef(new Set<string>());
  useEffect(() => {
    feed.shown.forEach(t => {
      if (requested.current.has(t.slug)) return;
      requested.current.add(t.slug);
      modelesApi.cover(t.slug).then(r => setCovers(c => ({ ...c, [t.slug]: r.html })))
        .catch(() => requested.current.delete(t.slug));
    });
  }, [feed.shown]);
  useEffect(() => { requested.current.clear(); }, [templates]);

  return (
    <Layout onRefresh={load}>
      <div className="scope-ws">
        <div className="ws">
          <div className="ws-head">
            <div>
              <span className="eyebrow">Modèles de mémoire</span>
              <h2>Des modèles prêts à rédiger</h2>
              <p>Page de garde aux normes universitaires et plan commenté section par section.
                Tous les modèles sont inclus dans votre abonnement : utilisez-les sur autant de mémoires que vous voulez.</p>
            </div>
            <button className="btn hide-mobile" onClick={load}>Actualiser</button>
          </div>

          <div className="toolbar">
            <div className="tabs" role="tablist">
              {FILTERS.map(f => (
                <button key={f.key} role="tab" aria-selected={filter === f.key}
                        className={`tab${filter === f.key ? ' active' : ''}`} onClick={() => setFilter(f.key)}>
                  {f.label}
                </button>
              ))}
            </div>
          </div>

          {error && <div className="error">{error}</div>}
          {templates === null && !error && <div className="state">Chargement des modèles…</div>}
          {templates !== null && visible.length === 0 && <div className="empty"><strong>Aucun modèle ici</strong></div>}

          <div className="tpl-grid feed">
            {feed.shown.map(t => (
              <article key={t.slug} className="tpl-card" style={{ '--tpl-accent': t.accent_color } as React.CSSProperties}>
                <button type="button" className="tpl-cover" onClick={() => setDetail(t)} aria-label={`Voir le modèle ${t.name}`}>
                  <CoverFrame html={covers[t.slug] ?? null} title={`Page de garde ${t.name}`} />
                  {t.owned && <span className="tpl-owned tpl-free">Inclus</span>}
                </button>
                <div className="tpl-body">
                  <div className="meta">
                    <span className="badge role">{t.level_label}</span>
                    <span className="badge role">Garde : {t.cover_label}</span>
                  </div>
                  <h3>{t.name}</h3>
                  <p className="theme">{t.tagline}</p>
                  <p className="tpl-domain">{t.domain}</p>
                  <div className="tpl-footer">
                    <span className="tpl-included">{t.owned ? "Inclus dans l'abonnement" : 'Avec un abonnement'}</span>
                    <div className="actions" style={{ marginTop: 0 }}>
                      <button className="btn" onClick={() => setDetail(t)}>Voir le plan</button>
                      {t.owned
                        ? <button className="btn primary" onClick={() => setApplyTo(t)}>Utiliser ce modèle</button>
                        : <Link className="btn primary" to="/abonnement">S'abonner</Link>}
                    </div>
                  </div>
                </div>
              </article>
            ))}
          </div>
          <FeedMore shown={feed.shown.length} total={feed.total} hasMore={feed.hasMore} onMore={feed.more} noun="modèles" />
        </div>
      </div>

      {detail && (
        <TemplateDetailModal template={detail} cover={covers[detail.slug] ?? null} onClose={() => setDetail(null)}
                             onUse={() => { setApplyTo(detail); setDetail(null); }} />
      )}
      {applyTo && (
        <ApplyModal template={applyTo} onClose={() => setApplyTo(null)}
                    onApplied={projectId => navigate(`/projects/${projectId}/editor`)}
                    onNewProject={() => navigate(`/projects/new?modele=${applyTo.slug}`)} />
      )}
    </Layout>
  );
}

function TemplateDetailModal({ template: t, cover, onClose, onUse }: {
  template: MemoirTemplate; cover: string | null; onClose: () => void; onUse: () => void;
}) {
  const items = t.structure ?? t.outline.map(o => ({ title: o.title, type: o.type, guidance: '', sections: o.sections.map(title => ({ title, guidance: '' })) }));
  return (
    <Modal title={t.name} wide onClose={onClose} footer={<>
      <button className="btn-secondary" onClick={onClose}>Fermer</button>
      {t.owned
        ? <button className="btn-primary" onClick={onUse}>Utiliser ce modèle</button>
        : <Link className="btn-primary" to="/abonnement">S'abonner pour l'utiliser</Link>}
    </>}>
      <div className="tpl-detail">
        <div><CoverFrame html={cover} title={`Page de garde ${t.name}`} maxWidth={300} /></div>
        <div>
          <p style={{ marginTop: 0, lineHeight: 1.6, color: 'var(--text-secondary)' }}>{t.description}</p>
          <h4 style={{ margin: '14px 0 8px' }}>Plan du modèle</h4>
          {!t.owned && <p className="muted small" style={{ marginTop: 0 }}>Les conseils de rédaction détaillés sont inclus dans l'abonnement.</p>}
          <ol className="tpl-outline">
            {items.map((item, i) => (
              <li key={i} className={item.type === 'preliminary' || item.type === 'back' ? 'muted' : ''}>
                <strong>{item.title}</strong>
                {item.guidance && <small>{item.guidance}</small>}
                {item.sections.length > 0 && (
                  <ul>{item.sections.map((s, j) => <li key={j}>{s.title}{s.guidance && <small>{s.guidance}</small>}</li>)}</ul>
                )}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </Modal>
  );
}

function ApplyModal({ template, onClose, onApplied, onNewProject }: {
  template: MemoirTemplate; onClose: () => void; onApplied: (projectId: number) => void; onNewProject: () => void;
}) {
  const toast = useToast();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [projectId, setProjectId] = useState<number | ''>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    projectsApi.list('mine')
      .then(list => setProjects(list.filter(p => p.status !== 'REVIEW' && p.status !== 'VALIDATED')))
      .catch(err => setError(describeError(err)));
  }, []);

  const selected = projects?.find(p => p.id === projectId);
  const apply = async () => {
    if (!selected) return;
    const existing = selected.chapters.length;
    if (existing && !window.confirm(`« ${selected.title} » contient déjà ${existing} chapitre(s). Le plan du modèle sera ajouté à la suite, sans rien supprimer. Continuer ?`)) return;
    setBusy(true);
    setError('');
    try {
      const res = await modelesApi.apply(template.slug, selected.id);
      toast.success('Modèle appliqué', `${res.chapters_created} chapitres et sections ajoutés, page de garde incluse.`);
      onApplied(selected.id);
    } catch (err) {
      setError(describeError(err, "Impossible d'appliquer le modèle."));
      setBusy(false);
    }
  };

  return (
    <Modal title={`Utiliser « ${template.name} »`} onClose={onClose} footer={<>
      <button className="btn-secondary" onClick={onClose}>Annuler</button>
      <button className="btn-primary" disabled={!selected || busy} onClick={apply}>{busy ? 'Application…' : 'Appliquer au mémoire'}</button>
    </>}>
      <p className="muted" style={{ marginTop: 0 }}>
        Le plan commenté est ajouté à votre mémoire et sa page de garde sera incluse dans vos exports.
      </p>
      {projects === null && !error && <div className="empty-box">Chargement…</div>}
      {projects?.length === 0 && <div className="empty-box">Aucun mémoire modifiable.</div>}
      {projects && projects.length > 0 && (
        <label className="form-field">Mémoire
          <select value={projectId} onChange={e => setProjectId(e.target.value ? Number(e.target.value) : '')}>
            <option value="">— Choisir un mémoire —</option>
            {projects.map(p => (
              <option key={p.id} value={p.id}>{p.title}{p.template_detail ? ` (modèle actuel : ${p.template_detail.name})` : ''}</option>
            ))}
          </select>
        </label>
      )}
      <button type="button" className="btn-secondary" onClick={onNewProject}>Créer un nouveau mémoire avec ce modèle</button>
      {error && <div className="alert error">{error}</div>}
    </Modal>
  );
}
