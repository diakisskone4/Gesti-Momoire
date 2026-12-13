import { useCallback, useEffect, useState } from 'react';

import { describeError } from '../../api/client';
import { adminPricesApi } from '../../api/services';
import { useToast } from '../../context/ToastContext';
import { formatPrice } from '../../lib/format';
import type { AdminTemplatePrice } from '../../lib/models';

interface Draft { price: string; promo: string; until: string }

const toDraft = (t: AdminTemplatePrice): Draft => ({
  price: String(Math.round(Number(t.price))),
  promo: t.promo_price === null ? '' : String(Math.round(Number(t.promo_price))),
  until: t.promo_until ? t.promo_until.slice(0, 10) : '',
});

/** Administration : prix des modèles de mémoire et prix promotionnels. */
export default function AdminPrices() {
  const toast = useToast();
  const [rows, setRows] = useState<AdminTemplatePrice[] | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(() => {
    adminPricesApi.list()
      .then(list => { setRows(list); setDrafts(Object.fromEntries(list.map(t => [t.slug, toDraft(t)]))); setError(''); })
      .catch(err => setError(describeError(err, 'Impossible de charger les prix.')));
  }, []);
  useEffect(load, [load]);

  const change = (slug: string, field: keyof Draft, value: string) =>
    setDrafts(d => ({ ...d, [slug]: { ...d[slug], [field]: field === 'until' ? value : value.replace(/\D/g, '') } }));

  const save = async (t: AdminTemplatePrice) => {
    const d = drafts[t.slug];
    setSaving(t.slug);
    try {
      const updated = await adminPricesApi.update(t.slug, {
        price: d.price || '0',
        promo_price: d.promo || null,
        // Fin de promotion : à la fin de la journée choisie (heure locale), sinon sans limite.
        promo_until: d.promo && d.until ? new Date(`${d.until}T23:59:59`).toISOString() : null,
      });
      setRows(list => list?.map(x => (x.slug === t.slug ? { ...updated, sales: x.sales } : x)) ?? null);
      setDrafts(all => ({ ...all, [t.slug]: toDraft(updated) }));
      toast.success('Prix enregistré', `« ${t.name} » : ${formatPrice(updated.current_price, updated.currency)}`);
    } catch (err) {
      toast.error('Prix refusé', describeError(err));
    } finally {
      setSaving(null);
    }
  };

  const changed = (t: AdminTemplatePrice) => {
    const d = drafts[t.slug];
    const o = toDraft(t);
    return !!d && (d.price !== o.price || d.promo !== o.promo || d.until !== o.until);
  };

  return (
    <>
      <div className="ws-head"><div><h2 style={{ fontSize: 20 }}>Prix des modèles</h2>
        <p>Modifiez le prix de chaque modèle et ajoutez un prix promotionnel, avec une date de fin si vous le souhaitez.
          Le prix barré et le badge « Promo » s'affichent aux étudiants pendant la promotion.</p></div></div>
      {error && <div className="error">{error}</div>}
      <div className="table-wrap">
        <table className="cards-mobile price-table">
          <thead><tr><th>Modèle</th><th>Prix (FCFA)</th><th>Prix promo (FCFA)</th><th>Promo jusqu'au</th><th className="num">Ventes</th><th /></tr></thead>
          <tbody>
            {rows === null && <tr><td colSpan={6} className="muted">Chargement...</td></tr>}
            {rows?.map(t => {
              const d = drafts[t.slug] ?? toDraft(t);
              return (
                <tr key={t.slug}>
                  <td className="cell-title" data-label="Modèle"><strong>{t.name}</strong><br />
                    <span className="muted">{t.level_label}{t.on_promo ? ' · ' : ''}</span>
                    {t.on_promo && <span className="promo-badge">Promo en cours</span>}</td>
                  <td data-label="Prix (FCFA)">
                    <input className="input" inputMode="numeric" value={d.price} aria-label={`Prix de ${t.name}`}
                           onChange={e => change(t.slug, 'price', e.target.value)} /></td>
                  <td data-label="Prix promo">
                    <input className="input" inputMode="numeric" value={d.promo} placeholder="Aucune" aria-label={`Prix promotionnel de ${t.name}`}
                           onChange={e => change(t.slug, 'promo', e.target.value)} /></td>
                  <td data-label="Jusqu'au">
                    <input className="input" type="date" value={d.until} disabled={!d.promo} aria-label={`Fin de la promotion de ${t.name}`}
                           onChange={e => change(t.slug, 'until', e.target.value)} /></td>
                  <td className="num" data-label="Ventes">{t.sales}</td>
                  <td className="cell-actions">
                    <button className="btn primary" disabled={!changed(t) || saving === t.slug} onClick={() => save(t)}>
                      {saving === t.slug ? 'Enregistrement…' : 'Enregistrer'}</button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
