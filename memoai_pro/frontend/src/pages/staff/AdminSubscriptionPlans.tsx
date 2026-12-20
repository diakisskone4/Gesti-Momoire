import { useCallback, useEffect, useState } from 'react';

import { describeError } from '../../api/client';
import { abonnementsApi } from '../../api/services';
import { useToast } from '../../context/ToastContext';
import { formatPrice } from '../../lib/format';
import type { AdminSubscriptionPlan } from '../../lib/models';

interface Draft {
  name: string; tagline: string; days: string; price: string; promo: string; until: string;
  features: string; active: boolean; featured: boolean;
}

const toDraft = (p: AdminSubscriptionPlan): Draft => ({
  name: p.name,
  tagline: p.tagline,
  days: String(p.duration_days),
  price: String(Math.round(Number(p.price))),
  promo: p.promo_price === null ? '' : String(Math.round(Number(p.promo_price))),
  until: p.promo_until ? p.promo_until.slice(0, 10) : '',
  features: p.features.join('\n'),
  active: p.is_active,
  featured: p.is_featured,
});

const same = (a: Draft, b: Draft) => (Object.keys(a) as (keyof Draft)[]).every(k => a[k] === b[k]);
const digits = (v: string) => v.replace(/\D/g, '');

/** Administration : formules d'abonnement (prix, prix promotionnel, durée, avantages). */
export default function AdminSubscriptionPlans() {
  const toast = useToast();
  const [plans, setPlans] = useState<AdminSubscriptionPlan[] | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(() => {
    abonnementsApi.admin.list()
      .then(list => { setPlans(list); setDrafts(Object.fromEntries(list.map(p => [p.slug, toDraft(p)]))); setError(''); })
      .catch(err => setError(describeError(err, 'Impossible de charger les formules.')));
  }, []);
  useEffect(load, [load]);

  const change = <K extends keyof Draft>(slug: string, field: K, value: Draft[K]) =>
    setDrafts(d => ({ ...d, [slug]: { ...d[slug], [field]: value } }));

  const save = async (plan: AdminSubscriptionPlan) => {
    const d = drafts[plan.slug];
    setSaving(plan.slug);
    try {
      const updated = await abonnementsApi.admin.update(plan.slug, {
        name: d.name.trim(),
        tagline: d.tagline.trim(),
        duration_days: Number(d.days || 0),
        price: d.price || '0',
        promo_price: d.promo || null,
        // Fin de promotion : à la fin de la journée choisie (heure locale), sinon sans limite.
        promo_until: d.promo && d.until ? new Date(`${d.until}T23:59:59`).toISOString() : null,
        features: d.features.split('\n').map(f => f.trim()).filter(Boolean),
        is_active: d.active,
        is_featured: d.featured,
      });
      setPlans(list => list?.map(p => (p.slug === plan.slug ? updated : p)) ?? null);
      setDrafts(all => ({ ...all, [plan.slug]: toDraft(updated) }));
      toast.success('Formule enregistrée', `${updated.name} : ${formatPrice(updated.current_price, updated.currency)}`);
    } catch (err) {
      toast.error('Modification refusée', describeError(err));
    } finally {
      setSaving(null);
    }
  };

  return (
    <>
      <div className="ws-head"><div><h2 style={{ fontSize: 20 }}>Formules d'abonnement</h2>
        <p>L'abonnement est obligatoire pour que les étudiants créent leurs mémoires, génèrent le plan et rédigent avec l'IA ;
          les modèles de mémoire leur sont alors gratuits. Modifiez ici le prix de chaque formule et fixez un prix promotionnel,
          avec une date de fin si vous le souhaitez.</p></div></div>
      {error && <div className="error">{error}</div>}
      {plans === null && !error && <div className="state">Chargement…</div>}
      <div className="plan-admin-grid">
        {plans?.map(plan => {
          const d = drafts[plan.slug] ?? toDraft(plan);
          const dirty = !same(d, toDraft(plan));
          return (
            <section key={plan.slug} className="panel plan-admin">
              <header>
                <strong>{plan.name}</strong>
                {plan.on_promo && <span className="promo-badge">Promo en cours</span>}
                {!plan.is_active && <span className="badge ARCHIVED">Masquée</span>}
                <span className="muted">{plan.subscribers} abonné(s) actif(s)</span>
              </header>
              <div className="plan-admin-fields">
                <label className="form-field">Nom
                  <input className="input" value={d.name} maxLength={80} onChange={e => change(plan.slug, 'name', e.target.value)} /></label>
                <label className="form-field">Durée (jours)
                  <input className="input" inputMode="numeric" value={d.days} onChange={e => change(plan.slug, 'days', digits(e.target.value))} /></label>
                <label className="form-field">Prix (FCFA)
                  <input className="input" inputMode="numeric" value={d.price} onChange={e => change(plan.slug, 'price', digits(e.target.value))} /></label>
                <label className="form-field">Prix promo (FCFA)
                  <input className="input" inputMode="numeric" value={d.promo} placeholder="Aucune"
                         onChange={e => change(plan.slug, 'promo', digits(e.target.value))} /></label>
                <label className="form-field">Promo jusqu'au
                  <input className="input" type="date" value={d.until} disabled={!d.promo}
                         onChange={e => change(plan.slug, 'until', e.target.value)} /></label>
                <label className="form-field wide">Accroche
                  <input className="input" value={d.tagline} maxLength={200} onChange={e => change(plan.slug, 'tagline', e.target.value)} /></label>
                <label className="form-field wide">Avantages (un par ligne)
                  <textarea className="input" rows={5} value={d.features} onChange={e => change(plan.slug, 'features', e.target.value)} /></label>
              </div>
              <div className="plan-admin-actions">
                <label className="check"><input type="checkbox" checked={d.active} onChange={e => change(plan.slug, 'active', e.target.checked)} /> Proposée aux étudiants</label>
                <label className="check"><input type="checkbox" checked={d.featured} onChange={e => change(plan.slug, 'featured', e.target.checked)} /> Mise en avant (« Recommandée »)</label>
                <button className="btn primary" disabled={!dirty || saving === plan.slug} onClick={() => save(plan)}>
                  {saving === plan.slug ? 'Enregistrement…' : 'Enregistrer'}</button>
              </div>
            </section>
          );
        })}
      </div>
    </>
  );
}
