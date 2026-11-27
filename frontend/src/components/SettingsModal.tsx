import { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { api } from '../api';
import type { TelemetryFrame } from '../types';

interface Props {
  isOpen: boolean;
  onClose: () => void;
  paused: boolean;
  setPaused: (value: boolean) => void;
  latest: TelemetryFrame | null;
}

export default function SettingsModal({ isOpen, onClose, paused, setPaused, latest }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  useEffect(() => {
    if (isOpen) ref.current?.showModal();
    else ref.current?.close();
  }, [isOpen]);

  async function recompute() {
    setBusy(true);
    setMessage('');
    try {
      const result = await api.analytics.recompute();
      if (result.status !== 'SUCCESS') throw new Error(result.detail);
      setMessage('Evaluation updated. Open Evaluation to see the results.');
    } catch {
      setMessage('Could not update the evaluation. Check that the backend is running and try again.');
    } finally {
      setBusy(false);
    }
  }

  return <dialog className="lab-guide" ref={ref} aria-labelledby="settings-title" onCancel={onClose}>
    <div className="guide-heading"><h2 id="settings-title">Lab settings</h2>
      <button aria-label="Close settings" className="header-action-btn" onClick={onClose}><X size={18} /></button>
    </div>
    <section><h3>Reading updates</h3><p>Pause the readings on this screen to examine a moment in time. The simulator and incident log keep running.</p>
      <button className="text-action" onClick={() => setPaused(!paused)}>{paused ? 'Resume readings' : 'Pause readings'}</button>
    </section>
    <section><h3>Controller levels</h3><p>{latest
      ? 'The latest reading gives a target of ' + latest.setpoint + '%, with a low limit of ' + latest.low_threshold + '% and a high limit of ' + latest.high_threshold + '%.'
      : 'The controller’s target and limits will appear with the first reading.'}</p></section>
    <section><h3>Evaluation results</h3><p>Recalculate the detection metrics from the observations saved by the backend.</p>
      <button className="text-action" disabled={busy} onClick={recompute}>{busy ? 'Recalculating…' : 'Recalculate metrics'}</button>
      <p role="status">{message}</p>
    </section>
  </dialog>;
}
