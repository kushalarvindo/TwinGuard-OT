import { useEffect, useRef } from 'react';
import { ArrowRight, X } from 'lucide-react';
import type { PageId } from '../App';

const topics = [
  { page: 'overview', title: 'Read the tank', body: 'Start with the simulated water level. The pump adds water and the outlet valve lets it drain. The sensor reports a second reading to the controller.' },
  { page: 'twin', title: 'Compare the readings', body: 'A second model predicts the water level from the pump and valve commands. The gap between its prediction and the sensor reading is the residual.' },
  { page: 'detection', title: 'Understand an alert', body: 'When a condition persists, TwinGuard groups repeated observations into one incident. Open Alerts to see the explanation, when it began, and whether it has cleared.' },
] as const;

export default function OnboardingModal({ isOpen, onClose, onNavigate }: {
  isOpen: boolean; onClose: () => void; onNavigate: (page: PageId) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (isOpen) ref.current?.showModal();
    else ref.current?.close();
  }, [isOpen]);

  return <dialog className="lab-guide" ref={ref} aria-labelledby="guide-title" onCancel={onClose}>
    <div className="guide-heading"><h2 id="guide-title">How to read this lab</h2>
      <button aria-label="Close guide" className="header-action-btn" onClick={onClose}><X size={18} /></button>
    </div>
    {topics.map(topic => <section key={topic.page}>
      <h3>{topic.title}</h3><p>{topic.body}</p>
      <button className="text-action" onClick={() => { onClose(); onNavigate(topic.page); }}>
        Open {topic.page === 'detection' ? 'alerts' : topic.page === 'twin' ? 'digital twin' : 'tank overview'} <ArrowRight size={15} />
      </button>
    </section>)}
  </dialog>;
}
