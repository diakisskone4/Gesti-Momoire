import { useEffect, useRef, useState, type FormEvent } from 'react';

import { describeError } from '../../api/client';
import { modelesApi } from '../../api/services';
import Modal from '../../components/Modal';
import { formatPrice } from '../../lib/format';
import type { LibraryPurchase, OperatorCode, PaymentOptions, Subscription, TemplatePurchase } from '../../lib/models';

type Purchase = TemplatePurchase | LibraryPurchase | Subscription;

interface Props {
  /** Article à acheter (nouveau paiement) ou achat en cours à suivre. */
  target: { slug: string; name: string; price: string; currency: string } | Purchase;
  options: PaymentOptions;
  onClose: () => void;
  /** Appelé quand l'achat change d'état (payé, échoué...). */
  onUpdate: (purchase: Purchase) => void;
  /** Bibliothèque : lancement et vérification du paiement (par défaut : modèles de mémoire). */
  start?: (data: { operator: OperatorCode; phone: string }) => Promise<Purchase>;
  verify?: (id: number) => Promise<Purchase>;
  kind?: 'modèle' | 'document' | 'abonnement';
}

const nameOf = (p: Purchase) => ('template_name' in p ? p.template_name : 'plan_name' in p ? `Abonnement ${p.plan_name}` : p.item_title);

const POLL_MS = 5000;
const POLL_MAX = 48; // environ 4 minutes de suivi automatique

/** Paiement B-Pay : choix de l'opérateur et du numéro, puis validation sur le téléphone (ou page Wave). */
export default function PaymentModal({ target, options, onClose, onUpdate, start, verify, kind = 'modèle' }: Props) {
  const initial = 'status' in target ? target : null;
  const [purchase, setPurchase] = useState<Purchase | null>(initial);
  const [operator, setOperator] = useState<OperatorCode | ''>(initial?.operator ?? '');
  const [phone, setPhone] = useState(initial?.payer_phone ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [polls, setPolls] = useState(0);
  const update = useRef(onUpdate);
  update.current = onUpdate;

  const name = initial ? nameOf(initial) : (target as { name: string }).name;
  const amount = formatPrice(initial ? initial.amount : (target as { price: string }).price,
                             initial ? initial.currency : (target as { currency: string }).currency);
  const waiting = purchase?.status === 'PENDING' && polls < POLL_MAX;

  // Suivi automatique pendant que le client valide sur son téléphone.
  useEffect(() => {
    if (!purchase || !waiting) return;
    const timer = window.setTimeout(async () => {
      try {
        const updated = await (verify ?? modelesApi.verify)(purchase.id);
        setPurchase(updated);
        if (updated.status !== 'PENDING') update.current(updated);
      } catch {
        /* nouvel essai au prochain tour */
      }
      setPolls(n => n + 1);
    }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [purchase, waiting, polls, verify]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!operator) return;
    setBusy(true);
    setError('');
    try {
      const created = start
        ? await start({ operator, phone })
        : await modelesApi.purchase(initial && 'template_slug' in initial ? initial.template_slug : (target as { slug: string }).slug,
                                    { operator, phone });
      if (created.status === 'PENDING' && created.checkout_url) {
        window.location.assign(created.checkout_url); // Wave : page de paiement, retour sur le site (?achat=)
        return;
      }
      setPolls(0);
      setPurchase(created);
      if (created.status !== 'PENDING') update.current(created);
    } catch (err) {
      setError(describeError(err, "Le paiement n'a pas pu être lancé."));
    } finally {
      setBusy(false);
    }
  };

  const restart = () => { setPurchase(null); setError(''); };

  if (purchase?.status === 'PAID') {
    return (
      <Modal title="Paiement confirmé" onClose={onClose} footer={<button className="btn-primary" onClick={onClose}>Continuer</button>}>
        <div className="alert success">{kind === 'abonnement'
          ? <>Votre {name.charAt(0).toLowerCase() + name.slice(1)} est actif. Les modèles de mémoire et la génération par l'IA sont débloqués.</>
          : <>« {name} » est à vous. {kind === 'document'
            ? 'Cliquez sur « Télécharger » pour l’enregistrer.' : 'Cliquez sur « Utiliser ce modèle ».'}</>}</div>
      </Modal>
    );
  }
  if (purchase && purchase.status !== 'PENDING') {
    return (
      <Modal title="Paiement non abouti" onClose={onClose} footer={<>
        <button className="btn-secondary" onClick={onClose}>Fermer</button>
        <button className="btn-primary" onClick={restart}>Réessayer</button>
      </>}>
        <div className="alert error">{purchase.failure_reason || "Le paiement n'a pas abouti. Aucun montant n'a été débité."}</div>
      </Modal>
    );
  }
  if (purchase) {
    return (
      <Modal title="Validez sur votre téléphone" onClose={onClose} footer={<>
        <button className="btn-secondary" onClick={restart}>Changer de numéro</button>
        <button className="btn-primary" onClick={onClose}>Fermer</button>
      </>}>
        <div className="alert info" role="status">
          {waiting
            ? <>Une demande de paiement de <strong>{amount}</strong> a été envoyée au <strong>{purchase.payer_phone}</strong>.
                Validez-la avec votre code secret. Cette fenêtre se met à jour toute seule.</>
            : <>Paiement pas encore confirmé. S'il a abouti, il apparaîtra dans {kind === 'abonnement' ? '« Mes paiements »' : '« Mes achats »'} d'ici quelques minutes.</>}
        </div>
        <p className="muted small">Pas de demande reçue ? Vérifiez le numéro, ou composez le code de votre opérateur pour voir les paiements en attente.</p>
      </Modal>
    );
  }

  const info = options.operators.find(o => o.code === operator);
  return (
    <Modal title={`Payer ${amount}`} onClose={onClose} footer={<>
      <button type="button" className="btn-secondary" onClick={onClose}>Annuler</button>
      <button type="submit" form="pay-form" className="btn-primary" disabled={busy || !operator}>
        {busy ? 'Envoi…' : `Payer ${amount}`}
      </button>
    </>}>
      <form id="pay-form" onSubmit={submit}>
        <p className="muted" style={{ marginTop: 0 }}>{kind === 'abonnement' ? name : <>{kind === 'document' ? 'Document' : 'Modèle'} « {name} »</>}</p>
        <div className="mm-operators" role="radiogroup" aria-label="Opérateur">
          {options.operators.map(o => (
            <button key={o.code} type="button" role="radio" aria-checked={operator === o.code}
                    className={`mm-operator ${o.code}${operator === o.code ? ' active' : ''}`} onClick={() => setOperator(o.code)}>
              {o.label}
            </button>
          ))}
        </div>
        {info && (
          <>
            <label className="form-field">Votre numéro {info.label}
              <input type="tel" inputMode="tel" autoComplete="tel-national" required maxLength={20} placeholder="76 12 34 56"
                     value={phone} onChange={e => setPhone(e.target.value)} />
            </label>
            <p className="muted small">{info.hint}</p>
          </>
        )}
        {error && <div className="alert error">{error}</div>}
      </form>
    </Modal>
  );
}
