import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { FeedMore, useFeed } from '../components/Feed';

function List({ items }: { items: string[] }) {
  const feed = useFeed(items);
  return (
    <>
      <ul>{feed.shown.map(i => <li key={i}>{i}</li>)}</ul>
      <FeedMore shown={feed.shown.length} total={feed.total} hasMore={feed.hasMore} onMore={feed.more} noun="modèles" />
    </>
  );
}

describe('fil vertical', () => {
  const items = Array.from({ length: 14 }, (_, i) => `Modèle ${i + 1}`);

  it('affiche 6 éléments, puis 6 de plus à chaque « Voir plus », jusqu’au bout', () => {
    const { rerender } = render(<List items={items} />);
    expect(screen.getAllByRole('listitem')).toHaveLength(6);
    expect(screen.getByText('6 modèles sur 14')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Voir plus' }));
    expect(screen.getAllByRole('listitem')).toHaveLength(12);
    fireEvent.click(screen.getByRole('button', { name: 'Voir plus' }));
    expect(screen.getAllByRole('listitem')).toHaveLength(14);
    expect(screen.queryByRole('button', { name: 'Voir plus' })).not.toBeInTheDocument();
    expect(screen.getByText('Vous avez tout vu')).toBeInTheDocument();
    // Nouvelle liste (filtre) : retour au début du fil
    rerender(<List items={items.slice(0, 9)} />);
    expect(screen.getAllByRole('listitem')).toHaveLength(6);
    expect(screen.getByText('6 modèles sur 9')).toBeInTheDocument();
  });

  it('pas de bouton pour une liste courte', () => {
    render(<List items={['A', 'B']} />);
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: 'Voir plus' })).not.toBeInTheDocument();
    expect(screen.queryByText('Vous avez tout vu')).not.toBeInTheDocument();
  });
});
