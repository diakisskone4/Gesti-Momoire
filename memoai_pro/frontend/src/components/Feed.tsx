import { useCallback, useEffect, useRef, useState } from 'react';

export const FEED_PAGE = 6;

/**
 * Fil vertical : les éléments s'affichent par pages de `pageSize`, la page suivante se charge quand
 * le bas du fil approche de l'écran (défilement infini), avec un bouton « Voir plus » en secours.
 * Revient à la première page quand la liste change (filtre, recherche).
 */
export function useFeed<T>(items: T[] | null | undefined, pageSize = FEED_PAGE) {
  const [count, setCount] = useState(pageSize);
  useEffect(() => { setCount(pageSize); }, [items, pageSize]);
  const total = items?.length ?? 0;
  const more = useCallback(() => setCount(c => Math.min(c + pageSize, Math.max(total, pageSize))), [pageSize, total]);
  return { shown: (items ?? []).slice(0, count), total, hasMore: count < total, more };
}

export function FeedMore({ shown, total, hasMore, onMore, noun }: {
  shown: number; total: number; hasMore: boolean; onMore: () => void; noun: string;
}) {
  const sentinel = useRef<HTMLDivElement>(null);
  const load = useRef(onMore);
  load.current = onMore;

  useEffect(() => {
    const node = sentinel.current;
    if (!node || !hasMore || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(e => e.isIntersecting)) load.current();
    }, { rootMargin: '400px 0px' });
    observer.observe(node);
    return () => observer.disconnect();
  }, [hasMore, shown]);

  if (!total) return null;
  return (
    <div className="feed-more" ref={sentinel}>
      <span className="feed-count" aria-live="polite">{Math.min(shown, total)} {noun} sur {total}</span>
      {hasMore
        ? <button type="button" className="btn" onClick={onMore}>Voir plus</button>
        : total > FEED_PAGE && <span className="feed-end">Vous avez tout vu</span>}
    </div>
  );
}
