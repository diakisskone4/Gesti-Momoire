import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Download, FileText } from 'lucide-react';

import { describeError } from '../../api/client';
import { libraryApi, modelesApi } from '../../api/services';
import { FeedMore, useFeed } from '../../components/Feed';
import Layout from '../../components/Layout';
import { useToast } from '../../context/ToastContext';
import { downloadBlob, formatPrice } from '../../lib/format';
import type { LibraryItem, LibraryPurchase, PaymentOptions } from '../../lib/models';
import PaymentModal from './PaymentModal';
import '../../styles/workspace.css';

export function formatSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1).replace('.', ',')} Mo` : `${Math.max(1, Math.round(bytes / 1024))} Ko`;
}

const KIND: Record<string, string> = {
  'application/pdf': 'PDF', 'application/msword': 'Word', 'application/vnd.ms-excel': 'Excel',
  'application/vnd.ms-powerpoint': 'PowerPoint', 'application/epub+zip': 'EPUB', 'application/zip': 'ZIP',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'Word',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'Excel',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation': 'PowerPoint',
};

const PALETTE = ['#0f766e', '#1d4ed8', '#7c2d12', '#6d28d9', '#b45309', '#be123c', '#155e75', '#3f6212'];

/** Couverture du document : image envoyée par l'administrateur, sinon couverture dessinée à partir du titre. */
export function BookCover({ item }: { item: Pick<LibraryItem, 'id' | 'title' | 'cover_url' | 'content_type'> }) {
  const [broken, setBroken] = useState(false);
  if (item.cover_url && !broken) {
    return <img className="book-cover" src={item.cover_url} alt={`Couverture de « ${item.title} »`} loading="lazy"
                onError={() => setBroken(true)} />;
  }
  return (
    <div className="book-cover book-cover-drawn" style={{ '--book-color': PALETTE[item.id % PALETTE.length] } as React.CSSProperties}
         role="img" aria-label={`Couverture de « ${item.title} »`}>
      <span className="book-cover-kind">{KIND[item.content_type] ?? 'Document'}</span>
      <strong>{item.title}</strong>
      <span className="book-cover-brand">MemoAI · Bibliothèque</span>
    </div>
  );
}

type Paying = { slug: string; name: string; price: string; currency: string; itemId: number } | LibraryPurchase;

/** Bibliothèque : documents achetables par les étudiants, puis téléchargeables à volonté. */
export default function LibraryPage() {
  const toast = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const [items, setItems] = useState<LibraryItem[] | null>(null);
  const [options, setOptions] = useState<PaymentOptions | null>(null);
  const [paying, setPaying] = useState<Paying | null>(null);
  const [progress, setProgress] = useState<Record<number, string>>({});
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      setItems(await libraryApi.list());
    } catch (err) {
      setError(describeError(err, 'Impossible de charger la bibliothèque.'));
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { modelesApi.paymentOptions().then(setOptions).catch(() => undefined); }, []);

  // Retour de la page de paiement Wave : /bibliotheque?achat=<id>
  useEffect(() => {
    const id = parseInt(searchParams.get('achat') ?? '', 10);
    if (!id) return;
    searchParams.delete('achat');
    setSearchParams(searchParams, { replace: true });
    libraryApi.verify(id).then(p => {
      if (p.status === 'PAID') { toast.success('Paiement confirmé', `« ${p.item_title} » est à vous.`); load(); }
      else if (p.status === 'PENDING') setPaying(p);
      else toast.error('Paiement non abouti', p.failure_reason || 'Vous pouvez réessayer.');
    }).catch(err => toast.error('Vérification impossible', describeError(err)));
  }, [searchParams, setSearchParams, toast, load]);

  const buy = (item: LibraryItem) => {
    if (!options?.enabled) {
      toast.error('Paiement indisponible', "Le paiement n'est pas encore ouvert. Revenez très bientôt.");
      return;
    }
    setPaying({ slug: String(item.id), name: item.title, price: item.price, currency: item.currency, itemId: item.id });
  };

  const download = async (item: LibraryItem) => {
    setProgress(p => ({ ...p, [item.id]: '0 %' }));
    try {
      const blob = await libraryApi.download(item, '/bibliotheque', (done, total) =>
        setProgress(p => ({ ...p, [item.id]: `${Math.round((done / total) * 100)} %` })));
      downloadBlob(blob, item.file_name);
    } catch (err) {
      toast.error('Téléchargement impossible', describeError(err));
    } finally {
      setProgress(p => { const next = { ...p }; delete next[item.id]; return next; });
    }
  };

  const feed = useFeed(items);

  const itemId = paying ? ('itemId' in paying ? paying.itemId : paying.item_id) : 0;

  return (
    <Layout onRefresh={load}>
      <div className="scope-ws">
        <div className="ws">
          <div className="ws-head">
            <div>
              <span className="eyebrow">Bibliothèque</span>
              <h2>Des ressources pour votre mémoire</h2>
              <p>Guides, modèles et documents sélectionnés par l'équipe MemoAI. Achetés une fois, téléchargeables à volonté.</p>
            </div>
          </div>

          {error && <div className="error">{error}</div>}
          {items === null && !error && <div className="state">Chargement de la bibliothèque…</div>}
          {items?.length === 0 && <div className="empty"><strong>La bibliothèque est vide pour le moment</strong>De nouveaux documents arrivent bientôt.</div>}

          <div className="lib-grid feed">
            {feed.shown.map(item => (
              <article key={item.id} className="lib-card">
                <BookCover item={item} />
                <div className="lib-body">
                <div className="lib-type"><FileText size={16} aria-hidden="true" /><span>{KIND[item.content_type] ?? 'Fichier'}</span></div>
                <h3>{item.title}</h3>
                {item.description && <p className="theme">{item.description}</p>}
                <p className="muted small">{item.file_name} · {formatSize(item.size)}</p>
                <div className="tpl-footer">
                  <strong className="tpl-price">{item.owned ? 'Acheté' : formatPrice(item.price, item.currency)}</strong>
                  {item.owned
                    ? <button className="btn primary" disabled={item.id in progress} onClick={() => download(item)}>
                        <Download size={15} aria-hidden="true" /> {item.id in progress ? `Téléchargement ${progress[item.id]}` : 'Télécharger'}
                      </button>
                    : <button className="btn primary" onClick={() => buy(item)}>Acheter</button>}
                </div>
                </div>
              </article>
            ))}
          </div>
          <FeedMore shown={feed.shown.length} total={feed.total} hasMore={feed.hasMore} onMore={feed.more} noun="documents" />

          <p className="muted" style={{ fontSize: 12.5, lineHeight: 1.6 }}>
            Paiement sécurisé par Orange Money, Moov Money ou Wave. Le document est disponible dès la confirmation du paiement.
          </p>
        </div>
      </div>

      {paying && options && (
        <PaymentModal key={'id' in paying ? paying.id : paying.slug} target={paying} options={options} kind="document"
                      start={data => libraryApi.buy(itemId, data)} verify={libraryApi.verify}
                      onClose={() => { setPaying(null); load(); }}
                      onUpdate={p => { if (p.status === 'PAID') { toast.success('Paiement confirmé'); load(); } }} />
      )}
    </Layout>
  );
}
