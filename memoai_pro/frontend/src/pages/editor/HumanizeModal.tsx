import { useEffect, useState } from 'react';

import { describeError } from '../../api/client';
import { aiApi } from '../../api/services';
import Modal from '../../components/Modal';

/** Réécrit la partie ouverte dans un style naturel d'auteur ; l'étudiant compare puis remplace son texte. */
export default function HumanizeModal({ text, title, onApply, onClose }: {
  text: string; title: string; onApply: (text: string) => void; onClose: () => void;
}) {
  const [result, setResult] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    aiApi.humanize(text)
      .then(r => !cancelled && setResult(r.result))
      .catch(err => !cancelled && setError(describeError(err, "Le service IA ne répond pas.")));
    return () => { cancelled = true; };
  }, [text]);

  const footer = (
    <>
      <button className="btn-secondary" onClick={onClose}>Annuler</button>
      <button className="btn-primary" disabled={!result} onClick={() => { onApply(result); onClose(); }}>
        Remplacer mon texte
      </button>
    </>
  );

  return (
    <Modal title={`Humaniser — ${title}`} wide onClose={onClose} footer={footer}>
      {!result && !error && <div className="empty-box">L'IA réécrit votre texte dans un style plus naturel… (cela peut prendre une minute)</div>}
      {error && <div className="alert error">{error}</div>}
      {result && (
        <>
          <p className="muted small">
            Même contenu, style plus naturel : phrases variées, formules toutes faites retirées.
            Relisez et ajustez avec vos propres mots avant d'enregistrer : le texte reste non enregistré tant que vous ne cliquez pas sur « Sauvegarder ».
          </p>
          <div className="modal-section" style={{ whiteSpace: 'pre-wrap', lineHeight: 1.7, maxHeight: '55vh', overflowY: 'auto' }}>
            {result}
          </div>
        </>
      )}
    </Modal>
  );
}
