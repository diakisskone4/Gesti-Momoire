import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { BadgeCheck, Check } from 'lucide-react';

import { describeError } from '../../api/client';
import { abonnementsApi, modelesApi } from '../../api/services';
import Layout from '../../components/Layout';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { formatDate, formatPrice } from '../../lib/format';
import type { PaymentOptions, Subscription, SubscriptionPlan } from '../../lib/models';
import { invalidateSubscription, useSubscription } from '../../lib/subscription';
import PaymentModal from './PaymentModal';
import '../../styles/workspace.css';

const STATUS: Record<Subscription['status'], string> = {
  PENDING: 'En attente de paiement', PAID: 'Payé', FAILED: 'Échoué', CANCELLED: 'Annulé / expiré',
};

/** « 30 » → « 1 mois », « 365 » → « 1 an ». */
export function durationLabel(days: number): string {
  if (days % 365 === 0) return days === 365 ? '1 an' : `${days / 365} ans`;
  if (days % 30 === 0) return `${days / 30} mois`;
  return `${days} jours`;
}

function daysLeft(expires: string | null): number {
  return expires ? Math.max(0, Math.ceil((new Date(expires).getTime() - Date.now()) / 86_400_000)) : 0;
}

/** Abonnement étudiant : obligatoire pour créer un mémoire, générer son plan et le rédiger avec l'IA.
 *  Pendant l'abonnement, tous les modèles de mémoire sont gratuits. */
export default function SubscriptionPage() {
  const auth = useAuth();
  const toast = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const { subscription: mine } = useSubscription(auth.user?.id);
  const [plans, setPlans] = useState<SubscriptionPlan[] | null>(null);
  const [payments, setPayments] = useState<Subscription[]>([]);
  const [options, setOptions] = useState<PaymentOptions | null>(null);
  const [paying, setPaying] = useState<SubscriptionPlan | Subscription | null>(null);
  const [returnState, setReturnState] = useState<'checking' | 'paid' | 'pending' | 'failed' | null>(null);
  const [error, setError] = useState('');
  const pollTimer = useRef<number>();

  const load = useCallback(async () => {
    setError('');
    try {
      const [list, history] = await Promise.all([abonnementsApi.plans(), abonnementsApi.payments()]);
      setPlans(list);
      setPayments(history);
    } catch (err) {
      setError(describeError(err, 'Impossible de charger les formules.'));
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { modelesApi.paymentOptions().then(setOptions).catch(() => undefined); }, []);

  const confirmed = useCallback((s: Subscription) => {
    toast.success('Abonnement activé', `Formule ${s.plan_name} : les modèles et la génération par l'IA sont débloqués.`);
    invalidateSubscription();
    load();
  }, [toast, load]);

  // Retour de la page de paiement Wave : /abonnement?achat=<id>
  useEffect(() => {
    const id = parseInt(searchParams.get('achat') ?? '', 10);
    if (!id) return;
    searchParams.delete('achat');
    searchParams.delete('transaction_id');
    setSearchParams(searchParams, { replace: true });
    setReturnState('checking');
    let attempts = 0;
    const check = async () => {
      attempts += 1;
      try {
        const s = await abonnementsApi.verify(id);
        if (s.status === 'PAID') { setReturnState('paid'); confirmed(s); }
        else if (s.status === 'PENDING' && attempts < 15) pollTimer.current = window.setTimeout(check, 4000);
        else setReturnState(s.status === 'PENDING' ? 'pending' : 'failed');
      } catch (err) {
        setReturnState('pending');
        toast.error('Vérification impossible', describeError(err));
      }
    };
    check();
    return () => window.clearTimeout(pollTimer.current);
  }, [searchParams, setSearchParams, toast, confirmed]);

  const choose = (plan: SubscriptionPlan) => {
    if (!options?.enabled) {
      toast.error('Paiement indisponible', "Le paiement n'est pas encore ouvert. Revenez très bientôt.");
      return;
    }
    setPaying(plan);
  };

  const retry = async (s: Subscription) => {
    try {
      const updated = await abonnementsApi.verify(s.id);
      setPayments(list => list.map(x => (x.id === updated.id ? updated : x)));
      if (updated.status === 'PAID') confirmed(updated);
      else if (updated.status === 'PENDING' && updated.checkout_url) window.location.assign(updated.checkout_url);
      else if (updated.status === 'PENDING' && options) setPaying(updated);
      else toast.warning('Paiement non abouti', 'Choisissez à nouveau une formule.');
    } catch (err) {
      toast.error('Vérification impossible', describeError(err));
    }
  };

  const current = mine?.active ? mine.subscription : null;
  const left = daysLeft(current?.expires_at ?? null);

  return (
    <Layout onRefresh={() => { invalidateSubscription(); return load(); }}>
      <div className="scope-ws">
        <div className="ws">
          <div className="ws-head">
            <div>
              <span className="eyebrow">Abonnement</span>
              <h2>{current ? 'Votre abonnement MemoAI' : 'Choisissez votre formule'}</h2>
              <p>L'abonnement débloque la création de vos mémoires, le plan généré par l'IA à partir de votre thème,
                la rédaction des chapitres avec l'IA et tous les modèles de mémoire, gratuitement.</p>
            </div>
          </div>

          {mine && !current && !returnState && (
            <div className="note" role="status">
              <strong>Bienvenue sur MemoAI !</strong> Pour commencer votre mémoire, choisissez une formule ci-dessous et
              payez par Orange Money, Moov Money ou Wave. L'accès est ouvert dès la confirmation du paiement.
            </div>
          )}

          {current && (
            <div className="sub-current">
              <BadgeCheck size={28} aria-hidden="true" />
              <div>
                <strong>Abonnement {current.plan_name} actif</strong>
                <span>Jusqu'au {formatDate(current.expires_at)} · {left} jour{left > 1 ? 's' : ''} restant{left > 1 ? 's' : ''}</span>
              </div>
              <Link className="btn primary" to="/projects">Mes mémoires</Link>
            </div>
          )}

          {returnState && (
            <div className={returnState === 'paid' ? 'ok' : returnState === 'failed' ? 'error' : 'note'} role="status">
              {returnState === 'checking' && 'Vérification de votre paiement…'}
              {returnState === 'paid' && 'Paiement confirmé : votre abonnement est actif.'}
              {returnState === 'pending' && "Paiement pas encore confirmé. S'il a abouti sur votre téléphone, il apparaîtra d'ici quelques minutes."}
              {returnState === 'failed' && "Le paiement n'a pas abouti ou la session a expiré. Vous pouvez choisir à nouveau une formule."}
            </div>
          )}

          {error && <div className="error">{error}</div>}
          {plans === null && !error && <div className="state">Chargement des formules…</div>}

          <div className="plan-grid">
            {plans?.map(plan => (
              <article key={plan.slug} className={`plan-card${plan.is_featured ? ' featured' : ''}`}>
                {plan.is_featured && <span className="plan-ribbon">Recommandée</span>}
                <h3>{plan.name}</h3>
                <p className="plan-tagline">{plan.tagline}</p>
                <div className="plan-price">
                  {plan.on_promo && <s>{formatPrice(plan.price, plan.currency)}</s>}
                  <strong>{formatPrice(plan.current_price, plan.currency)}</strong>
                  <span>/ {durationLabel(plan.duration_days)}</span>
                </div>
                <div className="plan-meta">
                  {plan.on_promo && <span className="promo-badge">Promo{plan.promo_until ? ` jusqu'au ${formatDate(plan.promo_until)}` : ''}</span>}
                  {plan.duration_days > 30 && <span>soit {formatPrice(plan.monthly_price, plan.currency)} par mois</span>}
                </div>
                <ul className="plan-features">
                  {plan.features.map(f => <li key={f}><Check size={16} aria-hidden="true" />{f}</li>)}
                </ul>
                <button className={`btn${plan.is_featured ? ' primary' : ''}`} onClick={() => choose(plan)}>
                  {current ? `Prolonger avec ${plan.name}` : `Choisir ${plan.name}`}
                </button>
              </article>
            ))}
          </div>

          <p className="muted" style={{ fontSize: 12.5, lineHeight: 1.6 }}>
            Paiement sécurisé par Orange Money, Moov Money ou Wave. Un renouvellement s'ajoute à la fin de l'abonnement en cours :
            vous ne perdez aucun jour.
          </p>

          {payments.length > 0 && (
            <section className="panel">
              <h3>Mes paiements</h3>
              <div className="table-wrap" style={{ border: 0 }}>
                <table className="cards-mobile">
                  <thead><tr><th>Formule</th><th>Date</th><th className="num">Montant</th><th>Statut</th><th /></tr></thead>
                  <tbody>
                    {payments.map(s => (
                      <tr key={s.id}>
                        <td className="cell-title" data-label="Formule">{s.plan_name}
                          {s.status === 'PAID' && s.expires_at && <><br /><span className="muted">Jusqu'au {formatDate(s.expires_at)}</span></>}</td>
                        <td data-label="Date">{formatDate(s.paid_at ?? s.created_at)}</td>
                        <td className="num" data-label="Montant">{formatPrice(s.amount_charged ?? s.amount, s.currency)}</td>
                        <td data-label="Statut"><span className={`badge ${s.status === 'PAID' ? 'VALIDATED' : s.status === 'PENDING' ? 'DRAFT' : 'ARCHIVED'}`}>
                          {STATUS[s.status]}</span>{s.status === 'FAILED' && s.failure_reason && <><br /><span className="muted">{s.failure_reason}</span></>}</td>
                        <td className="cell-actions">{s.status === 'PENDING' && <button className="btn" onClick={() => retry(s)}>Vérifier</button>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </div>
      </div>

      {paying && options && (
        <PaymentModal key={'id' in paying ? paying.id : paying.slug} kind="abonnement" options={options}
                      target={'id' in paying ? paying
                        : { slug: paying.slug, name: `Abonnement ${paying.name}`, price: paying.current_price, currency: paying.currency }}
                      start={data => abonnementsApi.subscribe('id' in paying ? paying.plan_slug : paying.slug, data)}
                      verify={abonnementsApi.verify}
                      onClose={() => { setPaying(null); load(); }}
                      onUpdate={s => { if (s.status === 'PAID') confirmed(s as Subscription); else load(); }} />
      )}
    </Layout>
  );
}
