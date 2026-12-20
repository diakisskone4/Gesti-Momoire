import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';

import { describeError } from '../../api/client';
import { modelesApi, projectsApi } from '../../api/services';
import CoverFrame from '../../components/CoverFrame';
import { FeedMore, useFeed } from '../../components/Feed';
import Layout from '../../components/Layout';
import Modal from '../../components/Modal';
import { useToast } from '../../context/ToastContext';
import { formatDate, formatPrice } from '../../lib/format';
import type { MemoirTemplate, PaymentOptions, Project, TemplatePurchase } from '../../lib/models';
import { CartBar, CartModal, TemplatePrice, priceOf, useCart } from './Cart';
import PaymentModal from './PaymentModal';
import '../../styles/workspace.css';

type LevelFilter = 'ALL' | 'LICENCE' | 'MASTER' | 'DOCTORAT' | 'OWNED';

const FILTERS: { key: LevelFilter; label: string }[] = [
  { key: 'ALL', label: 'Tous' },
  { key: 'LICENCE', label: 'Licence' },
  { key: 'MASTER', label: 'Master' },
  { key: 'DOCTORAT', label: 'Doctorat' },
  { key: 'OWNED', label: 'Mes modèles' },
];

const PURCHASE_STATUS: Record<string, string> = {
  PENDING: 'En attente de paiement', SUBMITTED: 'En vérification', PAID: 'Payé', FAILED: 'Échoué', CANCELLED: 'Annulé / expiré',
};

/** Catalogue des modèles de mémoire payants (paiement B-Pay : Orange Money, Moov Money, Wave). */
export default function TemplatesPage() {
  const toast = useToast();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [templates, setTemplates] = useState<MemoirTemplate[] | null>(null);
  const [covers, setCovers] = useState<Record<string, string>>({});
  const [purchases, setPurchases] = useState<TemplatePurchase[]>([]);
  const [filter, setFilter] = useState<LevelFilter>('ALL');
  const [error, setError] = useState('');
  const [detail, setDetail] = useState<MemoirTemplate | null>(null);
  const [applyTo, setApplyTo] = useState<MemoirTemplate | null>(null);
  const [returnState, setReturnState] = useState<{ status: 'checking' | 'paid' | 'pending' | 'failed'; name?: string } | null>(null);
  const [options, setOptions] = useState<PaymentOptions | null>(null);
  const [paying, setPaying] = useState<React.ComponentProps<typeof PaymentModal>['target'] | null>(null);
  const cart = useCart();
  const [cartOpen, setCartOpen] = useState(false);
  const pollTimer = useRef<number>();

  const load = useCallback(async () => {
    setError('');
    try {
      const [list, mine] = await Promise.all([modelesApi.list(), modelesApi.purchases()]);
      setTemplates(list);
      setPurchases(mine);
      setCovers({});
    } catch (err) {
      setError(describeError(err, 'Impossible de charger les modèles.'));
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { modelesApi.paymentOptions().then(setOptions).catch(() => undefined); }, []);

  const paymentUpdated = (purchase: TemplatePurchase) => {
    if (purchase.status === 'PAID') toast.success('Paiement confirmé', `Le modèle « ${purchase.template_name} » est débloqué.`);
    load();
  };

  // Retour de la page de paiement Wave : /modeles?achat=<id>
  useEffect(() => {
    const id = parseInt(searchParams.get('achat') ?? '', 10);
    if (!id) return;
    searchParams.delete('achat');
    searchParams.delete('transaction_id');
    setSearchParams(searchParams, { replace: true });
    setReturnState({ status: 'checking' });

    let attempts = 0;
    const check = async () => {
      attempts += 1;
      try {
        const p = await modelesApi.verify(id);
        if (p.status === 'PAID') {
          setReturnState({ status: 'paid', name: p.template_name });
          toast.success('Paiement confirmé', `Le modèle « ${p.template_name} » est débloqué.`);
          load();
        } else if (p.status === 'PENDING' && attempts < 15) {
          pollTimer.current = window.setTimeout(check, 4000);
        } else if (p.status === 'PENDING') {
          setReturnState({ status: 'pending', name: p.template_name });
        } else {
          setReturnState({ status: 'failed', name: p.template_name });
        }
      } catch (err) {
        setReturnState({ status: 'pending' });
        toast.error('Vérification impossible', describeError(err));
      }
    };
    check();
    return () => window.clearTimeout(pollTimer.current);
  }, [searchParams, setSearchParams, toast, load]);

  const visible = useMemo(() => (templates ?? []).filter(t =>
    filter === 'ALL' ? true : filter === 'OWNED' ? t.owned && !t.is_free : t.level === filter || t.level === ''), [templates, filter]);

  // Panier : seuls les modèles encore achetables y restent (achetés, gratuits ou retirés en sont ôtés).
  const cartItems = useMemo(() => (templates ?? []).filter(t => cart.has(t.slug) && !t.owned && !t.is_free),
    [templates, cart]);
  useEffect(() => {
    if (templates) cart.keepOnly(templates.filter(t => !t.owned && !t.is_free).map(t => t.slug));
  }, [templates]); // eslint-disable-line react-hooks/exhaustive-deps

  const addToCart = (t: MemoirTemplate) => {
    cart.add(t.slug);
    toast.success('Ajouté au panier', `« ${t.name} »`);
  };

  const payCart = () => {
    if (!options?.enabled) {
      toast.error('Paiement indisponible', "Le paiement n'est pas encore ouvert. Revenez très bientôt.");
      return;
    }
    const total = cartItems.reduce((sum, t) => sum + Number(priceOf(t)), 0);
    setCartOpen(false);
    setDetail(null);
    setPaying({ slug: '', name: `Panier : ${cartItems.length} modèle(s)`, price: String(total), currency: cartItems[0]?.currency ?? 'XOF' });
  };

  const retryPending = async (p: TemplatePurchase) => {
    try {
      const updated = await modelesApi.verify(p.id);
      setPurchases(list => list.map(x => (x.id === updated.id ? updated : x)));
      if (updated.status === 'PAID') { toast.success('Paiement confirmé'); load(); }
      else if (updated.status === 'PENDING' && updated.checkout_url) window.location.assign(updated.checkout_url);
      else if (updated.status === 'PENDING' && options) setPaying(updated);
      else toast.warning("Paiement non abouti", 'Relancez un achat depuis le catalogue.');
    } catch (err) {
      toast.error('Vérification impossible', describeError(err));
    }
  };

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

  const ownedCount = templates?.filter(t => t.owned && !t.is_free).length ?? 0;
  const paidSample = templates?.find(t => !t.is_free);

  return (
    <Layout onRefresh={load}>
      <div className="scope-ws">
        <div className="ws">
          <div className="ws-head">
            <div>
              <span className="eyebrow">Modèles de mémoire</span>
              <h2>Des modèles prêts à rédiger</h2>
              <p>Page de garde aux normes universitaires et plan commenté section par section.
                {templates?.some(t => t.is_free) && ' Un modèle est offert gratuitement.'} Les autres s'achètent une seule fois
                {paidSample ? ` (${formatPrice(priceOf(paidSample), paidSample.currency)})` : ''} et s'utilisent sur tous vos mémoires.</p>
            </div>
            <button className="btn hide-mobile" onClick={load}>Actualiser</button>
          </div>

          {returnState && (
            <div className={returnState.status === 'paid' ? 'ok' : returnState.status === 'failed' ? 'error' : 'note'} role="status">
              {returnState.status === 'checking' && 'Vérification de votre paiement…'}
              {returnState.status === 'paid' && `Paiement confirmé : « ${returnState.name} » est à vous. Cliquez sur « Utiliser ce modèle ».`}
              {returnState.status === 'pending' && "Paiement pas encore confirmé. S'il a abouti sur votre téléphone, il apparaîtra d'ici quelques minutes (voir « Mes achats » ci-dessous)."}
              {returnState.status === 'failed' && "Le paiement n'a pas abouti ou la session a expiré. Vous pouvez relancer l'achat."}
            </div>
          )}

          <div className="toolbar">
            <div className="tabs" role="tablist">
              {FILTERS.map(f => (
                <button key={f.key} role="tab" aria-selected={filter === f.key}
                        className={`tab${filter === f.key ? ' active' : ''}`} onClick={() => setFilter(f.key)}>
                  {f.label}{f.key === 'OWNED' && <span className="count">{ownedCount}</span>}
                </button>
              ))}
            </div>
          </div>

          {error && <div className="error">{error}</div>}
          {templates === null && !error && <div className="state">Chargement des modèles…</div>}
          {templates !== null && visible.length === 0 && (
            <div className="empty"><strong>Aucun modèle ici</strong>{filter === 'OWNED' ? "Vous n'avez encore acheté aucun modèle." : ''}</div>
          )}

          <div className="tpl-grid feed">
            {feed.shown.map(t => (
              <article key={t.slug} className="tpl-card" style={{ '--tpl-accent': t.accent_color } as React.CSSProperties}>
                <button type="button" className="tpl-cover" onClick={() => setDetail(t)} aria-label={`Voir le modèle ${t.name}`}>
                  <CoverFrame html={covers[t.slug] ?? null} title={`Page de garde ${t.name}`} />
                  {t.is_free ? <span className="tpl-owned tpl-free">Gratuit</span>
                    : t.owned && <span className="tpl-owned">Acheté</span>}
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
                    <TemplatePrice template={t} />
                    <div className="actions" style={{ marginTop: 0 }}>
                      <button className="btn" onClick={() => setDetail(t)}>Voir le plan</button>
                      {t.owned
                        ? <button className="btn primary" onClick={() => setApplyTo(t)}>Utiliser ce modèle</button>
                        : cart.has(t.slug)
                          ? <button className="btn" onClick={() => cart.remove(t.slug)}>Retirer du panier</button>
                          : <button className="btn primary" onClick={() => addToCart(t)}>Ajouter au panier</button>}
                    </div>
                  </div>
                </div>
              </article>
            ))}
          </div>
          <FeedMore shown={feed.shown.length} total={feed.total} hasMore={feed.hasMore} onMore={feed.more} noun="modèles" />

          <p className="muted" style={{ fontSize: 12.5, lineHeight: 1.6 }}>
            Paiement sécurisé par Orange Money, Moov Money ou Wave. Le modèle est débloqué dès la confirmation du paiement.
          </p>

          {purchases.length > 0 && (
            <section className="panel">
              <h3>Mes achats</h3>
              <div className="table-wrap" style={{ border: 0 }}>
                <table className="cards-mobile">
                  <thead><tr><th>Modèle</th><th>Date</th><th className="num">Montant</th><th>Statut</th><th /></tr></thead>
                  <tbody>
                    {purchases.map(p => (
                      <tr key={p.id}>
                        <td className="cell-title" data-label="Modèle">{p.template_name}</td>
                        <td data-label="Date">{formatDate(p.paid_at ?? p.created_at)}</td>
                        <td className="num" data-label="Montant">{formatPrice(p.amount_charged ?? p.amount, p.currency)}</td>
                        <td data-label="Statut"><span className={`badge ${p.status === 'PAID' ? 'VALIDATED' : p.status === 'PENDING' || p.status === 'SUBMITTED' ? 'DRAFT' : 'ARCHIVED'}`}>
                          {PURCHASE_STATUS[p.status]}</span>{p.status === 'FAILED' && p.failure_reason && <><br /><span className="muted">{p.failure_reason}</span></>}</td>
                        <td className="cell-actions">{p.status === 'PENDING' && <button className="btn" onClick={() => retryPending(p)}>Vérifier</button>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </div>
      </div>

      {detail && (
        <TemplateDetailModal template={detail} cover={covers[detail.slug] ?? null} onClose={() => setDetail(null)}
                             inCart={cart.has(detail.slug)} onBuy={() => addToCart(detail)} onCart={() => { setDetail(null); setCartOpen(true); }}
                             onUse={() => { setApplyTo(detail); setDetail(null); }} />
      )}
      <CartBar items={cartItems} onOpen={() => setCartOpen(true)} />
      {cartOpen && (
        <CartModal items={cartItems} onRemove={cart.remove} onPay={payCart} onClose={() => setCartOpen(false)} />
      )}
      {paying && options && (
        <PaymentModal key={'id' in paying ? paying.id : 'panier'} target={paying} options={options}
                      start={'id' in paying ? undefined : data => modelesApi.payCart(cartItems.map(t => t.slug), data)}
                      onClose={() => { setPaying(null); load(); }}
                      onUpdate={p => { if (p.status === 'PAID') cart.clear(); paymentUpdated(p as TemplatePurchase); }} />
      )}
      {applyTo && (
        <ApplyModal template={applyTo} onClose={() => setApplyTo(null)}
                    onApplied={projectId => navigate(`/projects/${projectId}/editor`)}
                    onNewProject={() => navigate(`/projects/new?modele=${applyTo.slug}`)} />
      )}
    </Layout>
  );
}

function TemplateDetailModal({ template: t, cover, onClose, onBuy, onUse, onCart, inCart }: {
  template: MemoirTemplate; cover: string | null; onClose: () => void; onBuy: () => void; onUse: () => void;
  onCart: () => void; inCart: boolean;
}) {
  const items = t.structure ?? t.outline.map(o => ({ title: o.title, type: o.type, guidance: '', sections: o.sections.map(title => ({ title, guidance: '' })) }));
  return (
    <Modal title={t.name} wide onClose={onClose} footer={<>
      <button className="btn-secondary" onClick={onClose}>Fermer</button>
      {t.owned
        ? <button className="btn-primary" onClick={onUse}>Utiliser ce modèle</button>
        : inCart
          ? <button className="btn-primary" onClick={onCart}>Voir le panier</button>
          : <button className="btn-primary" onClick={onBuy}>Ajouter au panier — {formatPrice(priceOf(t), t.currency)}</button>}
    </>}>
      <div className="tpl-detail">
        <div><CoverFrame html={cover} title={`Page de garde ${t.name}`} maxWidth={300} /></div>
        <div>
          <p style={{ marginTop: 0, lineHeight: 1.6, color: 'var(--text-secondary)' }}>{t.description}</p>
          <h4 style={{ margin: '14px 0 8px' }}>Plan du modèle</h4>
          {!t.owned && <p className="muted small" style={{ marginTop: 0 }}>Les conseils de rédaction détaillés sont débloqués après l'achat.</p>}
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
