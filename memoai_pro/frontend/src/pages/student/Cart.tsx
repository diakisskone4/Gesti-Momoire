import { useCallback, useEffect, useState } from 'react';
import { ShoppingCart, Trash2 } from 'lucide-react';

import Modal from '../../components/Modal';
import { formatPrice } from '../../lib/format';
import type { MemoirTemplate } from '../../lib/models';

const KEY = 'memoai_panier';

function read(): string[] {
  try {
    const value = JSON.parse(localStorage.getItem(KEY) ?? '[]');
    return Array.isArray(value) ? value.filter(v => typeof v === 'string') : [];
  } catch {
    return [];
  }
}

/** Panier des modèles : gardé sur l'appareil (localStorage), partagé entre les onglets ouverts. */
export function useCart() {
  const [slugs, setSlugs] = useState<string[]>(read);
  useEffect(() => {
    const sync = (e: StorageEvent) => { if (e.key === KEY) setSlugs(read()); };
    window.addEventListener('storage', sync);
    return () => window.removeEventListener('storage', sync);
  }, []);
  const save = useCallback((next: string[]) => {
    setSlugs(next);
    try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* stockage indisponible : panier de la session */ }
  }, []);
  return {
    slugs,
    has: (slug: string) => slugs.includes(slug),
    add: (slug: string) => { if (!slugs.includes(slug)) save([...slugs, slug]); },
    remove: (slug: string) => save(slugs.filter(s => s !== slug)),
    /** Garde uniquement les modèles encore achetables (retire ceux achetés, gratuits ou supprimés). */
    keepOnly: (valid: string[]) => { const next = slugs.filter(s => valid.includes(s)); if (next.length !== slugs.length) save(next); },
    clear: () => save([]),
  };
}

export function priceOf(t: Pick<MemoirTemplate, 'price' | 'current_price'>): string {
  return t.current_price ?? t.price;
}

/** Prix affiché, avec l'ancien prix barré pendant une promotion. */
export function TemplatePrice({ template: t }: { template: MemoirTemplate }) {
  if (t.is_free) return <strong className="tpl-price">Gratuit</strong>;
  if (t.owned) return <strong className="tpl-price">Acheté</strong>;
  return (
    <span className="tpl-price-wrap">
      {t.on_promo && <s className="tpl-old-price">{formatPrice(t.price, t.currency)}</s>}
      <strong className="tpl-price">{formatPrice(priceOf(t), t.currency)}</strong>
      {t.on_promo && <span className="promo-badge">Promo</span>}
    </span>
  );
}

export function CartBar({ items, onOpen }: { items: MemoirTemplate[]; onOpen: () => void }) {
  if (!items.length) return null;
  const total = items.reduce((sum, t) => sum + Number(priceOf(t)), 0);
  return (
    <button type="button" className="cart-bar" onClick={onOpen} aria-label={`Voir le panier : ${items.length} modèle(s)`}>
      <span className="cart-bar-icon"><ShoppingCart size={19} aria-hidden="true" /><span className="cart-count">{items.length}</span></span>
      <span className="cart-bar-text"><strong>Panier</strong> {items.length} modèle(s)</span>
      <strong className="cart-bar-total">{formatPrice(total, items[0].currency)}</strong>
    </button>
  );
}

export function CartModal({ items, onRemove, onPay, onClose }: {
  items: MemoirTemplate[]; onRemove: (slug: string) => void; onPay: () => void; onClose: () => void;
}) {
  const total = items.reduce((sum, t) => sum + Number(priceOf(t)), 0);
  const saved = items.reduce((sum, t) => sum + (t.on_promo ? Number(t.price) - Number(priceOf(t)) : 0), 0);
  return (
    <Modal title="Mon panier" onClose={onClose} footer={<>
      <button className="btn-secondary" onClick={onClose}>Continuer mes achats</button>
      <button className="btn-primary" disabled={!items.length} onClick={onPay}>
        Payer {formatPrice(total, items[0]?.currency ?? 'XOF')}
      </button>
    </>}>
      {!items.length && <div className="empty-box">Votre panier est vide.</div>}
      <ul className="cart-list">
        {items.map(t => (
          <li key={t.slug}>
            <span className="cart-dot" style={{ background: t.accent_color }} aria-hidden="true" />
            <span className="cart-name"><strong>{t.name}</strong><small>{t.level_label}</small></span>
            <span className="cart-price">
              {t.on_promo && <s>{formatPrice(t.price, t.currency)}</s>}
              <strong>{formatPrice(priceOf(t), t.currency)}</strong>
            </span>
            <button type="button" className="btn-icon" onClick={() => onRemove(t.slug)} aria-label={`Retirer « ${t.name} » du panier`}>
              <Trash2 size={16} aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
      {items.length > 0 && (
        <div className="cart-total">
          {saved > 0 && <span className="promo-saved">Économie : {formatPrice(saved, items[0].currency)}</span>}
          <span>Total</span><strong>{formatPrice(total, items[0].currency)}</strong>
        </div>
      )}
      <p className="muted small">Un seul paiement par Orange Money, Moov Money ou Wave pour tout le panier. Chaque modèle est débloqué dès la confirmation.</p>
    </Modal>
  );
}
