import { useEffect, useState } from 'react';

import { abonnementsApi } from '../api/services';
import type { MySubscription } from './models';

/** Abonnement de l'étudiant connecté, gardé une minute en mémoire pour ne pas le redemander à chaque page. */
const TTL_MS = 60_000;
let cache: { userId: number; value: MySubscription; at: number } | null = null;
const listeners = new Set<() => void>();

/** À appeler après un paiement confirmé : l'abonnement est relu partout. */
export function invalidateSubscription() {
  cache = null;
  listeners.forEach(listener => listener());
}

export function useSubscription(userId: number | undefined) {
  const fresh = cache && cache.userId === userId && Date.now() - cache.at < TTL_MS ? cache.value : null;
  const [value, setValue] = useState<MySubscription | null>(fresh);
  const [failed, setFailed] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const listener = () => setVersion(v => v + 1);
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  }, []);

  useEffect(() => {
    if (!userId) return;
    if (cache && cache.userId === userId && Date.now() - cache.at < TTL_MS) {
      setValue(cache.value);
      return;
    }
    let cancelled = false;
    abonnementsApi.mine()
      .then(mine => {
        cache = { userId, value: mine, at: Date.now() };
        if (!cancelled) { setValue(mine); setFailed(false); }
      })
      .catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; };
  }, [userId, version]);

  return { subscription: value, failed };
}
