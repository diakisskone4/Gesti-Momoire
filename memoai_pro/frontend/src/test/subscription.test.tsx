import { configure, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { RequireSubscription } from '../components/Guards';
import { AuthProvider } from '../context/AuthContext';
import { ThemeProvider } from '../context/ThemeContext';
import { ToastProvider } from '../context/ToastContext';
import { invalidateSubscription } from '../lib/subscription';
import SubscriptionPage, { durationLabel } from '../pages/student/SubscriptionPage';

configure({ asyncUtilTimeout: 8000 });

const json = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));

const PLAN = {
  slug: 'trimestriel', name: 'Trimestriel', tagline: 'Le temps de rédiger.', duration_days: 90, price: '6000.00',
  promo_price: '4500.00', promo_until: null, current_price: '4500.00', on_promo: true, monthly_price: '1500',
  currency: 'XOF', features: ['Tous les modèles de mémoire gratuits'], is_featured: true, is_active: true,
};
const OPTIONS = { enabled: true, operators: [{ code: 'orange', label: 'Orange Money', hint: 'Validez sur votre téléphone.' }] };
const PAYMENT = { id: 3, plan_slug: 'trimestriel', plan_name: 'Trimestriel', duration_days: 90, status: 'PENDING', amount: '4500.00',
  currency: 'XOF', amount_charged: null, checkout_url: '', transaction_reference: 'MEMOAI-ABO-3', provider: 'bpay',
  operator: 'orange', payer_phone: '76123456', failure_reason: '', starts_at: null, expires_at: null,
  created_at: '2026-12-20T10:00:00Z', paid_at: null };

const providers = (ui: JSX.Element, path: string) => render(
  <MemoryRouter initialEntries={[path]}>
    <ThemeProvider><ToastProvider><AuthProvider>{ui}</AuthProvider></ToastProvider></ThemeProvider>
  </MemoryRouter>,
);

describe('Abonnement', () => {
  beforeEach(() => {
    invalidateSubscription();
    localStorage.clear();
    localStorage.setItem('memoai_access', 't');
    localStorage.setItem('memoai_refresh', 'r');
    localStorage.setItem('memoai_user', JSON.stringify({ id: 1, email: 'a@b.c', first_name: 'A', last_name: 'B', full_name: 'A B', role: 'STUDENT' }));
  });

  it('nomme les durées', () => {
    expect([durationLabel(30), durationLabel(90), durationLabel(365), durationLabel(45)]).toEqual(['1 mois', '3 mois', '1 an', '45 jours']);
  });

  it("renvoie l'étudiant non abonné vers les formules", async () => {
    vi.stubGlobal('fetch', vi.fn(() => json({ required: true, active: false, subscription: null })));
    providers(
      <Routes>
        <Route path="/projects" element={<RequireSubscription><p>Mes mémoires</p></RequireSubscription>} />
        <Route path="/abonnement" element={<p>Formules</p>} />
      </Routes>, '/projects');
    expect(await screen.findByText('Formules')).toBeInTheDocument();
    expect(screen.queryByText('Mes mémoires')).not.toBeInTheDocument();
    vi.unstubAllGlobals();
  }, 60000);

  it("laisse passer l'étudiant abonné", async () => {
    vi.stubGlobal('fetch', vi.fn(() => json({ required: true, active: true, subscription: { ...PAYMENT, status: 'PAID' } })));
    providers(
      <Routes><Route path="/projects" element={<RequireSubscription><p>Mes mémoires</p></RequireSubscription>} /></Routes>, '/projects');
    expect(await screen.findByText('Mes mémoires')).toBeInTheDocument();
    vi.unstubAllGlobals();
  }, 60000);

  it('affiche la promotion puis paie la formule par Orange Money', async () => {
    const sent = vi.fn();
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (url.includes('/souscrire/')) { sent(url, JSON.parse(String(init?.body))); return json(PAYMENT, 201); }
      if (url.includes('/verifier/')) return json({ ...PAYMENT, status: 'PAID', expires_at: '2027-03-20T10:00:00Z' });
      if (url.includes('/mon-abonnement/')) return json({ required: true, active: false, subscription: null });
      if (url.includes('/formules/')) return json([PLAN]);
      if (url.includes('/paiements/')) return json([]);
      if (url.includes('/modeles/paiement/')) return json(OPTIONS);
      return json({ count: 0 });
    }));
    providers(<SubscriptionPage />, '/abonnement');
    expect(await screen.findByText('Bienvenue sur MemoAI !')).toBeInTheDocument();
    expect(screen.getByText('Recommandée')).toBeInTheDocument();
    expect(screen.getByText(/^6\s?000 FCFA$/u).tagName).toBe('S');
    fireEvent.click(screen.getByRole('button', { name: 'Choisir Trimestriel' }));
    fireEvent.click(await screen.findByRole('radio', { name: 'Orange Money' }));
    fireEvent.change(screen.getByLabelText(/Votre numéro/), { target: { value: '76123456' } });
    fireEvent.click(screen.getByRole('button', { name: /^Payer 4\s?500 FCFA/u }));
    expect(await screen.findByText('Validez sur votre téléphone')).toBeInTheDocument();
    expect(sent).toHaveBeenCalledWith(expect.stringContaining('/abonnements/formules/trimestriel/souscrire/'),
                                      { operator: 'orange', phone: '76123456' });
    expect(await screen.findByRole('dialog', { name: 'Paiement confirmé' }, { timeout: 9000 })).toBeInTheDocument();
    vi.unstubAllGlobals();
  }, 60000);
});
