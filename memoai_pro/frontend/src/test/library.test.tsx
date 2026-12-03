import { configure, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { AuthProvider } from '../context/AuthContext';
import { ThemeProvider } from '../context/ThemeContext';
import { ToastProvider } from '../context/ToastContext';
import * as format from '../lib/format';
import LibraryPage from '../pages/student/LibraryPage';

configure({ asyncUtilTimeout: 8000 });

const ITEM = {
  id: 3, title: 'Guide de méthodologie', description: 'Pas à pas', price: '15000.00', currency: 'XOF',
  file_name: 'guide.pdf', content_type: 'application/pdf', size: 6, chunk_count: 2, owned: false, cover_url: null as string | null, created_at: '2026-12-03T10:00:00Z',
};
const OPTIONS = { enabled: true, operators: [{ code: 'orange', label: 'Orange Money', hint: 'Validez sur votre téléphone.' }] };

const json = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));

describe('LibraryPage', () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem('memoai_access', 't');
    localStorage.setItem('memoai_refresh', 'r');
    localStorage.setItem('memoai_user', JSON.stringify({ id: 1, email: 'a@b.c', first_name: 'A', last_name: 'B', full_name: 'A B', role: 'STUDENT' }));
  });

  const renderPage = () => render(
    <MemoryRouter initialEntries={['/bibliotheque']}>
      <ThemeProvider><ToastProvider><AuthProvider><LibraryPage /></AuthProvider></ToastProvider></ThemeProvider>
    </MemoryRouter>,
  );

  it('affiche les documents à 15 000 FCFA et lance le paiement', async () => {
    const sent = vi.fn();
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (url.includes('/bibliotheque/3/acheter/')) {
        sent(JSON.parse(String(init?.body)));
        return json({ id: 9, item_id: 3, item_title: ITEM.title, status: 'PENDING', amount: '15000.00', currency: 'XOF',
          checkout_url: '', operator: 'orange', payer_phone: '76123456', failure_reason: '' }, 201);
      }
      if (url.includes('/modeles/paiement/')) return json(OPTIONS);
      if (url.includes('/bibliotheque/')) return json([ITEM]);
      return json({ count: 0 });
    }));
    renderPage();
    expect(await screen.findByRole('heading', { name: ITEM.title })).toBeInTheDocument();
    expect(screen.getByText(/^15\s?000 FCFA$/u)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Acheter' }));
    fireEvent.click(await screen.findByRole('radio', { name: 'Orange Money' }));
    fireEvent.change(screen.getByLabelText(/Votre numéro/), { target: { value: '76123456' } });
    fireEvent.click(screen.getByRole('button', { name: /^Payer/ }));
    expect(await screen.findByText('Validez sur votre téléphone')).toBeInTheDocument();
    expect(sent).toHaveBeenCalledWith({ operator: 'orange', phone: '76123456' });
    vi.unstubAllGlobals();
  });

  it('affiche la couverture envoyée, sinon une couverture dessinée avec le titre', async () => {
    vi.stubGlobal('fetch', vi.fn((url: string) => {
      if (url.includes('/modeles/paiement/')) return json(OPTIONS);
      if (url.includes('/bibliotheque/')) {
        return json([{ ...ITEM, cover_url: 'https://memoai-backend.vercel.app/bibliotheque/couverture/abc/' },
                     { ...ITEM, id: 4, title: 'Sans image' }]);
      }
      return json({ count: 0 });
    }));
    renderPage();
    const img = await screen.findByRole('img', { name: `Couverture de « ${ITEM.title} »` });
    expect(img).toHaveAttribute('src', 'https://memoai-backend.vercel.app/bibliotheque/couverture/abc/');
    const drawn = screen.getByRole('img', { name: 'Couverture de « Sans image »' });
    expect(drawn.tagName).toBe('DIV');
    expect(drawn).toHaveTextContent('Sans image');
    vi.unstubAllGlobals();
  });

  it('télécharge un document acheté morceau par morceau', async () => {
    const save = vi.spyOn(format, 'downloadBlob').mockImplementation(() => undefined);
    const chunks = ['abc', 'def'];
    vi.stubGlobal('fetch', vi.fn((url: string) => {
      const m = url.match(/\/morceaux\/(\d+)\//);
      if (m) return Promise.resolve(new Response(chunks[Number(m[1])], { headers: { 'X-Chunk-Count': '2' } }));
      if (url.includes('/modeles/paiement/')) return json(OPTIONS);
      if (url.includes('/bibliotheque/')) return json([{ ...ITEM, owned: true }]);
      return json({ count: 0 });
    }));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /Télécharger/ }));
    await vi.waitFor(() => expect(save).toHaveBeenCalled());
    const [blob, name] = save.mock.calls[0];
    expect(name).toBe('guide.pdf');
    const text = await new Promise<string>(resolve => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.readAsText(blob as Blob);
    });
    expect(text).toBe('abcdef');
    vi.unstubAllGlobals();
    save.mockRestore();
  });
});
