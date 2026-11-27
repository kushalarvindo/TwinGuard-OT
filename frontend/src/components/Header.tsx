import { BookOpen, Settings, Radio } from 'lucide-react';
import type { TelemetryFrame } from '../types';

interface Props {
  connected: boolean;
  paused: boolean;
  latest: TelemetryFrame | null;
  onOpenTour: () => void;
  onOpenSettings: () => void;
}

export default function Header({ connected, paused, latest, onOpenTour, onOpenSettings }: Props) {
  let status = 'Waiting for readings';
  if (paused) status = 'Readings paused';
  else if (latest) status = connected ? 'Receiving readings' : 'Connection lost · last reading shown';

  return <header className="header">
    <div className="stream-status" role="status"><Radio size={17} aria-hidden="true" />
      <span>Simulation</span><span aria-hidden="true">/</span><strong>{status}</strong>
    </div>
    <div className="header-actions">
      <button className="header-action-btn" onClick={onOpenTour}><BookOpen size={16} /> Guide</button>
      <button className="header-action-btn" onClick={onOpenSettings}><Settings size={16} /> Settings</button>
    </div>
  </header>;
}
