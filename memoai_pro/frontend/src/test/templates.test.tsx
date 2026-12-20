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

  const mockApi = (owned: boolean) => vi.stubGlobal('fetch', vi.fn((url: string) => {
    if (url.includes('/cover/')) return json({ html: '<p>garde</p>' });
    if (url.includes('/modeles/')) return json([{ ...TEMPLATE, owned }]);
    return json({ count: 0 });
  }));

  const renderPage = () => render(
    <MemoryRouter initialEntries={['/modeles']}>
      <ThemeProvider><ToastProvider><AuthProvider><TemplatesPage /></AuthProvider></ToastProvider></ThemeProvider>
    </MemoryRouter>,
  );

  it("abonné : modèle inclus dans l'abonnement, sans prix ni panier", async () => {
    mockApi(true);
    renderPage();
    expect(await screen.findByText(TEMPLATE.name)).toBeInTheDocument();
    expect(screen.getByText("Inclus dans l'abonnement")).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Utiliser ce modèle' })).toBeInTheDocument();
    expect(screen.queryByText(/FCFA/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /panier/i })).not.toBeInTheDocument();
    vi.unstubAllGlobals();
  }, 60000);

  it("sans abonnement : invitation à s'abonner", async () => {
    mockApi(false);
    renderPage();
    expect(await screen.findByRole('link', { name: "S'abonner" })).toHaveAttribute('href', '/abonnement');
    fireEvent.click(screen.getByRole('button', { name: 'Voir le plan' }));
    expect(await screen.findByRole('link', { name: "S'abonner pour l'utiliser" })).toBeInTheDocument();
    vi.unstubAllGlobals();
  }, 60000);
});
