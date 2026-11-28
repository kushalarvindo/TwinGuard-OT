import type { PageId } from '../App';
import { Activity, BarChart2, ClipboardCheck, Cpu, Database, FlaskConical, LayoutDashboard, Radio, Settings, ShieldAlert, Waves, Zap } from 'lucide-react';

const sections = [
  { title: 'Water tank', items: [
    { id: 'overview', label: 'Tank overview', Icon: LayoutDashboard },
    { id: 'hardware', label: 'Physical tank (USB)', Icon: Radio },
    { id: 'twin', label: 'Digital twin', Icon: Cpu },
    { id: 'telemetry', label: 'Sensor readings', Icon: Activity },
    { id: 'detection', label: 'Alerts', Icon: ShieldAlert },
  ] },
  { title: 'Lab tools', items: [
    { id: 'modbus', label: 'Modbus monitor', Icon: Radio },
    { id: 'attacks', label: 'Cyberattack laboratory', Icon: Zap },
    { id: 'experiments', label: 'Experiments', Icon: FlaskConical },
  ] },
  { title: 'Results', items: [
    { id: 'analytics', label: 'Process analytics', Icon: BarChart2 },
    { id: 'evaluation', label: 'Evaluation', Icon: ClipboardCheck },
    { id: 'datasets', label: 'Datasets & export', Icon: Database },
    { id: 'system', label: 'System health', Icon: Settings },
  ] },
] as const;

interface Props { currentPage: PageId; onNavigate: (page: PageId) => void }

export default function Sidebar({ currentPage, onNavigate }: Props) {
  return <aside className="sidebar">
    <div className="lab-brand"><span className="brand-mark"><Waves aria-hidden="true" /></span>TwinGuard-OT</div>
    <nav aria-label="Project pages" className="sidebar-nav">
      {sections.map(section => <div className="sidebar-nav-section" key={section.title}>
        <div className="sidebar-section-label">{section.title}</div>
        {section.items.map(({ id, label, Icon }) =>
          <button key={id} className={currentPage === id ? 'nav-item active' : 'nav-item'}
            aria-current={currentPage === id ? 'page' : undefined} onClick={() => onNavigate(id)}>
            <Icon size={17} aria-hidden="true" />{label}
          </button>)}
      </div>)}
    </nav>
    <select className="compact-nav" aria-label="Project page" value={currentPage}
      onChange={event => onNavigate(event.target.value as PageId)}>
      {sections.map(section => <optgroup label={section.title} key={section.title}>
        {section.items.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </optgroup>)}
    </select>
  </aside>;
}
