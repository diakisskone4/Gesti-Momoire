import { afterEach, describe, expect, it, vi } from 'vitest';

import { showAppBadge } from '../components/NotificationsPanel';

describe("badge de l'application", () => {
  afterEach(() => { vi.unstubAllGlobals(); document.title = 'MemoAI'; });

  it("affiche le nombre de notifications sur l'icône, l'application Android et le titre", () => {
    const setAppBadge = vi.fn(() => Promise.resolve());
    const clearAppBadge = vi.fn(() => Promise.resolve());
    const setBadge = vi.fn();
    Object.assign(navigator, { setAppBadge, clearAppBadge });
    (window as unknown as { MemoAIAndroid: unknown }).MemoAIAndroid = { setBadge };
    document.title = 'MemoAI';
    showAppBadge(3);
    expect(setAppBadge).toHaveBeenCalledWith(3);
    expect(setBadge).toHaveBeenCalledWith(3);
    expect(document.title).toBe('(3) MemoAI');
    showAppBadge(120);
    expect(document.title).toBe('(99+) MemoAI');
    showAppBadge(0);
    expect(clearAppBadge).toHaveBeenCalled();
    expect(setBadge).toHaveBeenLastCalledWith(0);
    expect(document.title).toBe('MemoAI');
    delete (window as unknown as { MemoAIAndroid?: unknown }).MemoAIAndroid;
  });

  it('ne plante pas sans prise en charge du badge', () => {
    expect(() => showAppBadge(2)).not.toThrow();
  });
});
