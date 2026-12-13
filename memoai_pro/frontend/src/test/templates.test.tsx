import { configure, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { AuthProvider } from '../context/AuthContext';
import { ThemeProvider } from '../context/ThemeContext';
import { ToastProvider } from '../context/ToastContext';
import { formatPrice } from '../lib/format';
import TemplatesPage from '../pages/student/TemplatesPage';

configure({ asyncUtilTimeout: 8000 });

const TEMPLATE = {
  slug: 'licence-classique', name: 'Mémoire de Licence — Classique', tagline: 'Format universitaire', description: '',
  level: 'LICENCE', level_label: 'Licence', domain: 'Toutes disciplines', cover_style: 'classique',
  cover_label: 'Classique universitaire', accent_color: '#0f766e', price: '5000.00', currency: 'XOF', owned: false,
  outline: [{ title: 'Introduction générale', type: 'chapter', sections: ['Problématique'] }], structure: null,
};

const json = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));

describe('formatPrice', () => {
  it('affiche les francs CFA', () => {
    expect(formatPrice('5000.00', 'XOF')).toMatch(/^5\s?000 FCFA$/u);
  });
});

describe('TemplatesPage', () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem('memoai_access', 't');
    localStorage.setItem('memoai_refresh', 'r');
    localStorage.setItem('memoai_user', JSON.stringify({ id: 1, email: 'a@b.c', first_name: 'A', last_name: 'B', full_name: 'A B', role: 'STUDENT' }));
  });

  const OPTIONS = { enabled: true, operators: [
    { code: 'orange', label: 'Orange Money', hint: 'Validez sur votre téléphone.' },
    { code: 'moov', label: 'Moov Money', hint: 'Validez sur votre téléphone.' },
    { code: 'wave', label: 'Wave', hint: 'Vous serez redirigé vers Wave.' },
  ] };
  const PURCHASE = { id: 7, provider: 'bpay', status: 'PENDING', template_slug: TEMPLATE.slug, template_name: TEMPLATE.name,
    amount: '5000.00', currency: 'XOF', operator: '', payer_phone: '76123456', failure_reason: '', checkout_url: '' };

  const mockApi = (purchase: (body: Record<string, string>) => unknown, verify?: () => unknown) => {
    const sent = vi.fn();
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (url.includes('/panier/payer/') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        sent(body);
        return json(purchase(body), 201);
      }
      if (url.includes('/verify/') && verify) return json(verify());
      if (url.includes('/cover/')) return json({ html: '<p>garde</p>' });
      if (url.includes('/modeles/achats/')) return json([]);
      if (url.includes('/modeles/paiement/')) return json(OPTIONS);
      if (url.includes('/modeles/')) return json([TEMPLATE]);
      return json({ count: 0 });
    }));
    return sent;
  };

  const renderPage = () => render(
    <MemoryRouter initialEntries={['/modeles']}>
      <ThemeProvider><ToastProvider><AuthProvider><TemplatesPage /></AuthProvider></ToastProvider></ThemeProvider>
    </MemoryRouter>,
  );

  it('Wave : panier, prix, puis redirection vers la page de paiement', async () => {
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    const sent = mockApi(() => ({ ...PURCHASE, operator: 'wave', checkout_url: 'https://pay.wave.com/c/cos-1' }));
    renderPage();
    expect(await screen.findByText(TEMPLATE.name)).toBeInTheDocument();
    expect(screen.getAllByText(/(^|\D)5\s?000 FCFA/u).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Ajouter au panier' }));
    fireEvent.click(await screen.findByRole('button', { name: /Voir le panier : 1 modèle/ }));
    fireEvent.click(await screen.findByRole('button', { name: /^Payer 5\s?000 FCFA/u }));
    fireEvent.click(await screen.findByRole('radio', { name: 'Wave' }));
    fireEvent.change(screen.getByLabelText(/Votre numéro/), { target: { value: '76 12 34 56' } });
    fireEvent.click(screen.getByRole('button', { name: /^Payer/ }));
    await vi.waitFor(() => expect(assign).toHaveBeenCalledWith('https://pay.wave.com/c/cos-1'));
    expect(sent).toHaveBeenCalledWith({ slugs: [TEMPLATE.slug], operator: 'wave', phone: '76 12 34 56' });
    vi.unstubAllGlobals();
  }, 60000);

  it('Orange Money : demande envoyée au téléphone, puis paiement confirmé', async () => {
    const sent = mockApi(body => ({ ...PURCHASE, operator: body.operator }), () => ({ ...PURCHASE, status: 'PAID' }));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Ajouter au panier' }));
    expect(screen.getByRole('button', { name: 'Retirer du panier' })).toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: /Voir le panier : 1 modèle/ }));
    fireEvent.click(await screen.findByRole('button', { name: /^Payer 5\s?000 FCFA/u }));
    fireEvent.click(await screen.findByRole('radio', { name: 'Orange Money' }));
    fireEvent.change(screen.getByLabelText(/Votre numéro/), { target: { value: '76123456' } });
    expect(screen.queryByLabelText(/Code de paiement/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Payer/ }));
    expect(await screen.findByText('Validez sur votre téléphone')).toBeInTheDocument();
    expect(sent).toHaveBeenCalledWith({ slugs: [TEMPLATE.slug], operator: 'orange', phone: '76123456' });
    expect(await screen.findByRole('dialog', { name: 'Paiement confirmé' }, { timeout: 9000 })).toBeInTheDocument();
    expect(localStorage.getItem('memoai_panier')).toBe('[]');  // panier vidé après paiement
    vi.unstubAllGlobals();
  }, 60000);

  it('affiche le prix barré et le badge pendant une promotion', async () => {
    vi.stubGlobal('fetch', vi.fn((url: string) => {
      if (url.includes('/cover/')) return json({ html: '<p>garde</p>' });
      if (url.includes('/modeles/achats/')) return json([]);
      if (url.includes('/modeles/paiement/')) return json(OPTIONS);
      if (url.includes('/modeles/')) return json([{ ...TEMPLATE, current_price: '3000.00', on_promo: true }]);
      return json({ count: 0 });
    }));
    renderPage();
    expect(await screen.findByText('Promo')).toBeInTheDocument();
    expect(screen.getByText(/^5\s?000 FCFA$/u).tagName).toBe('S');
    expect(screen.getByText(/^3\s?000 FCFA$/u)).toBeInTheDocument();
    vi.unstubAllGlobals();
  }, 60000);
});
