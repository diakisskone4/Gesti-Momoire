import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Upload } from 'lucide-react';

import { describeError } from '../../api/client';
import { libraryApi } from '../../api/services';
import { useToast } from '../../context/ToastContext';
import { downloadBlob, formatDate, formatPrice } from '../../lib/format';
import type { AdminLibraryItem } from '../../lib/models';
import { formatSize } from '../student/LibraryPage';

const MAX_MB = 40;
const ACCEPT = '.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.epub,.zip';

function toBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

/** Administration de la bibliothèque : envoi de documents (par morceaux), prix, mise en vente. */
export default function AdminLibrary() {
  const toast = useToast();
  const [items, setItems] = useState<AdminLibraryItem[] | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [price, setPrice] = useState('15000');
  const [file, setFile] = useState<File | null>(null);
  const [sending, setSending] = useState('');
  const [error, setError] = useState('');
  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    libraryApi.admin.list().then(setItems).catch(err => setError(describeError(err, 'Impossible de charger la bibliothèque.')));
  }, []);
  useEffect(load, [load]);

  const upload = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    if (file.size > MAX_MB * 1024 * 1024) { setError(`Le fichier dépasse ${MAX_MB} Mo.`); return; }
    setError('');
    setSending('Préparation…');
    try {
      const item = await libraryApi.admin.create({ title, description, price, file_name: file.name, size: file.size });
      const size = item.chunk_size ?? 2 * 1024 * 1024;
      for (let n = 0; n < item.chunk_count; n += 1) {
        setSending(`Envoi ${Math.round((n / item.chunk_count) * 100)} %`);
        const part = await file.slice(n * size, (n + 1) * size).arrayBuffer();
        await libraryApi.admin.sendChunk(item.id, n, toBase64(part));
      }
      setSending('Vérification…');
      await libraryApi.admin.finish(item.id, true);
      toast.success('Document en vente', `« ${title} » est visible par les étudiants.`);
      setTitle(''); setDescription(''); setPrice('15000'); setFile(null);
      if (fileInput.current) fileInput.current.value = '';
      load();
    } catch (err) {
      setError(describeError(err, "L'envoi a échoué. Réessayez."));
      load();
    } finally {
      setSending('');
    }
  };

  const update = async (item: AdminLibraryItem, data: Parameters<typeof libraryApi.admin.update>[1], done: string) => {
    try {
      await libraryApi.admin.update(item.id, data);
      toast.success(done);
      load();
    } catch (err) {
      toast.error('Action impossible', describeError(err));
    }
  };

  const changePrice = (item: AdminLibraryItem) => {
    const value = window.prompt(`Nouveau prix de « ${item.title} » (FCFA) :`, String(Math.round(Number(item.price))));
    if (value && /^\d+$/.test(value.trim())) update(item, { price: value.trim() }, 'Prix mis à jour');
  };

  const remove = async (item: AdminLibraryItem) => {
    if (!window.confirm(`Supprimer définitivement « ${item.title} » ?`)) return;
    try {
      await libraryApi.admin.remove(item.id);
      toast.success('Document supprimé');
      load();
    } catch (err) {
      toast.error('Suppression impossible', describeError(err));
    }
  };

  const preview = async (item: AdminLibraryItem) => {
    try {
      downloadBlob(await libraryApi.download(item, '/bibliotheque/admin'), item.file_name);
    } catch (err) {
      toast.error('Téléchargement impossible', describeError(err));
    }
  };

  return (
    <>
      <div className="ws-head"><div><h2 style={{ fontSize: 20 }}>Bibliothèque</h2>
        <p>Documents vendus aux étudiants. Seuls les étudiants voient la bibliothèque dans leur espace.</p></div></div>

      <section className="panel">
        <h3>Ajouter un document</h3>
        <form onSubmit={upload} className="lib-form">
          <label className="form-field">Titre
            <input required maxLength={200} value={title} onChange={e => setTitle(e.target.value)} placeholder="Ex. : Guide de méthodologie du mémoire" />
          </label>
          <label className="form-field">Description
            <textarea maxLength={2000} value={description} onChange={e => setDescription(e.target.value)} placeholder="Ce que contient le document" />
          </label>
          <label className="form-field">Prix (FCFA)
            <input required inputMode="numeric" pattern="\d+" value={price} onChange={e => setPrice(e.target.value.replace(/\D/g, ''))} />
          </label>
          <label className="form-field">Fichier (PDF, Word, Excel, PowerPoint, EPUB ou ZIP — {MAX_MB} Mo au plus)
            <input ref={fileInput} type="file" required accept={ACCEPT} onChange={e => setFile(e.target.files?.[0] ?? null)} />
          </label>
          {error && <div className="alert error">{error}</div>}
          <button className="btn primary" type="submit" disabled={!!sending || !file || !title.trim()}>
            <Upload size={15} aria-hidden="true" /> {sending || 'Envoyer et mettre en vente'}
          </button>
        </form>
      </section>

      <div className="table-wrap">
        <table className="cards-mobile">
          <thead><tr><th>Document</th><th className="num">Prix</th><th className="num">Ventes</th><th>Statut</th><th /></tr></thead>
          <tbody>
            {items === null && <tr><td colSpan={5} className="muted">Chargement...</td></tr>}
            {items?.length === 0 && <tr><td colSpan={5} className="muted">Aucun document pour le moment.</td></tr>}
            {items?.map(item => (
              <tr key={item.id}>
                <td className="cell-title" data-label="Document"><strong>{item.title}</strong><br />
                  <span className="muted">{item.file_name} · {formatSize(item.size)} · {formatDate(item.created_at)}</span></td>
                <td className="num" data-label="Prix">{formatPrice(item.price, item.currency)}</td>
                <td className="num" data-label="Ventes">{item.sales} ({formatPrice(item.revenue, item.currency)})</td>
                <td data-label="Statut">
                  <span className={`badge ${!item.is_ready ? 'ARCHIVED' : item.is_published ? 'VALIDATED' : 'DRAFT'}`}>
                    {!item.is_ready ? 'Envoi incomplet' : item.is_published ? 'En vente' : 'Retiré'}</span>
                </td>
                <td className="cell-actions" style={{ flexWrap: 'wrap', gap: 6 }}>
                  {item.is_ready && <button className="btn" onClick={() => preview(item)}>Télécharger</button>}
                  {item.is_ready && (item.is_published
                    ? <button className="btn warn" onClick={() => update(item, { is_published: false }, 'Document retiré de la vente')}>Retirer</button>
                    : <button className="btn primary" onClick={() => update(item, { is_published: true }, 'Document remis en vente')}>Mettre en vente</button>)}
                  <button className="btn" onClick={() => changePrice(item)}>Prix</button>
                  {item.sales === 0 && <button className="btn danger" onClick={() => remove(item)}>Supprimer</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
