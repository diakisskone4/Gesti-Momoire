import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Upload } from 'lucide-react';

import { describeError } from '../../api/client';
import { libraryApi } from '../../api/services';
import { useToast } from '../../context/ToastContext';
import { downloadBlob, formatDate, formatPrice } from '../../lib/format';
import type { AdminLibraryItem } from '../../lib/models';
import { BookCover, formatSize } from '../student/LibraryPage';

const MAX_MB = 40;
const ACCEPT = '.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.epub,.zip';

function toBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

/** Réduit l'image choisie (900 px au plus) et la convertit en JPEG « data URL » avant l'envoi. */
function shrinkImage(file: File, maxSide = 900): Promise<string> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(img.width * scale);
      canvas.height = Math.round(img.height * scale);
      const ctx = canvas.getContext('2d');
      if (!ctx) { URL.revokeObjectURL(url); reject(new Error('Image illisible.')); return; }
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL('image/jpeg', 0.85));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("Ce fichier n'est pas une image lisible.")); };
    img.src = url;
  });
}

/** Administration de la bibliothèque : envoi de documents (par morceaux), prix, mise en vente. */
export default function AdminLibrary() {
  const toast = useToast();
  const [items, setItems] = useState<AdminLibraryItem[] | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [price, setPrice] = useState('15000');
  const [file, setFile] = useState<File | null>(null);
  const [cover, setCover] = useState<File | null>(null);
  const coverInput = useRef<HTMLInputElement>(null);
  const changeCoverInput = useRef<HTMLInputElement>(null);
  const [coverTarget, setCoverTarget] = useState<AdminLibraryItem | null>(null);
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
      const coverData = cover ? await shrinkImage(cover) : undefined;
      const item = await libraryApi.admin.create({ title, description, price, file_name: file.name, size: file.size, cover: coverData });
      const size = item.chunk_size ?? 2 * 1024 * 1024;
      for (let n = 0; n < item.chunk_count; n += 1) {
        setSending(`Envoi ${Math.round((n / item.chunk_count) * 100)} %`);
        const part = await file.slice(n * size, (n + 1) * size).arrayBuffer();
        await libraryApi.admin.sendChunk(item.id, n, toBase64(part));
      }
      setSending('Vérification…');
      await libraryApi.admin.finish(item.id, true);
      toast.success('Document en vente', `« ${title} » est visible par les étudiants.`);
      setTitle(''); setDescription(''); setPrice('15000'); setFile(null); setCover(null);
      if (fileInput.current) fileInput.current.value = '';
      if (coverInput.current) coverInput.current.value = '';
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

  const pickCover = (item: AdminLibraryItem) => {
    setCoverTarget(item);
    changeCoverInput.current?.click();
  };

  const changeCover = async (picked: File | undefined) => {
    const item = coverTarget;
    if (changeCoverInput.current) changeCoverInput.current.value = '';
    if (!picked || !item) return;
    try {
      await libraryApi.admin.setCover(item.id, await shrinkImage(picked));
      toast.success('Couverture mise à jour', `« ${item.title} »`);
      load();
    } catch (err) {
      toast.error('Couverture refusée', describeError(err));
    }
  };

  const removeCover = async (item: AdminLibraryItem) => {
    if (!window.confirm(`Retirer la couverture de « ${item.title} » ? Une couverture sera dessinée à partir du titre.`)) return;
    try {
      await libraryApi.admin.removeCover(item.id);
      load();
    } catch (err) {
      toast.error('Action impossible', describeError(err));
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
          <label className="form-field">Couverture du livre (image JPEG, PNG ou WEBP — facultatif)
            <input ref={coverInput} type="file" accept="image/jpeg,image/png,image/webp" onChange={e => setCover(e.target.files?.[0] ?? null)} />
          </label>
          {error && <div className="alert error">{error}</div>}
          <button className="btn primary" type="submit" disabled={!!sending || !file || !title.trim()}>
            <Upload size={15} aria-hidden="true" /> {sending || 'Envoyer et mettre en vente'}
          </button>
        </form>
      </section>

      <input ref={changeCoverInput} type="file" accept="image/jpeg,image/png,image/webp" hidden
             onChange={e => changeCover(e.target.files?.[0])} />
      <div className="table-wrap">
        <table className="cards-mobile">
          <thead><tr><th>Document</th><th className="num">Prix</th><th className="num">Ventes</th><th>Statut</th><th /></tr></thead>
          <tbody>
            {items === null && <tr><td colSpan={5} className="muted">Chargement...</td></tr>}
            {items?.length === 0 && <tr><td colSpan={5} className="muted">Aucun document pour le moment.</td></tr>}
            {items?.map(item => (
              <tr key={item.id}>
                <td className="cell-title" data-label="Document">
                  <div className="lib-admin-doc"><BookCover item={item} />
                    <span><strong>{item.title}</strong><br />
                      <span className="muted">{item.file_name} · {formatSize(item.size)} · {formatDate(item.created_at)}</span></span></div></td>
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
                  <button className="btn" onClick={() => pickCover(item)}>Couverture</button>
                  {item.cover_url && <button className="btn" onClick={() => removeCover(item)}>Sans couverture</button>}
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
