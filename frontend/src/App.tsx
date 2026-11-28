import { useState, useRef, useEffect } from 'react';
import { useTelemetry } from './hooks/useTelemetry';
import Sidebar from './components/Sidebar';
import Header from './components/Header';
import OnboardingModal from './components/OnboardingModal';
import SettingsModal from './components/SettingsModal';

import HardwarePage from './pages/HardwarePage';
import OverviewPage from './pages/OverviewPage';
import DigitalTwinPage from './pages/DigitalTwinPage';
import TelemetryPage from './pages/TelemetryPage';
import ModbusPage from './pages/ModbusPage';
import AttacksPage from './pages/AttacksPage';
import DetectionPage from './pages/DetectionPage';
import AnalyticsPage from './pages/AnalyticsPage';
import ExperimentsPage from './pages/ExperimentsPage';
import EvaluationPage from './pages/EvaluationPage';
import DatasetsPage from './pages/DatasetsPage';
import SystemPage from './pages/SystemPage';

export type PageId =
  | 'hardware'
  | 'overview'
  | 'twin'
  | 'telemetry'
  | 'modbus'
  | 'attacks'
  | 'detection'
  | 'analytics'
  | 'experiments'
  | 'evaluation'
  | 'datasets'
  | 'system';

export default function App() {
  const [page, setPage] = useState<PageId>('overview');
  const [isTourOpen, setIsTourOpen] = useState<boolean>(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState<boolean>(false);
  const telemetry = useTelemetry();

  const mainRef = useRef<HTMLElement>(null);
  const previousPage = useRef(page);
  useEffect(() => {
    if (previousPage.current !== page) {
      mainRef.current?.scrollTo(0, 0);
      mainRef.current?.focus();
      previousPage.current = page;
    }
  }, [page]);

  const renderPage = () => {
    switch (page) {
      case 'hardware':    return <HardwarePage />;
      case 'overview':    return <OverviewPage telemetry={telemetry} />;
      case 'twin':        return <DigitalTwinPage telemetry={telemetry} />;
      case 'telemetry':   return <TelemetryPage telemetry={telemetry} />;
      case 'modbus':      return <ModbusPage />;
      case 'attacks':     return <AttacksPage />;
      case 'detection':   return <DetectionPage telemetry={telemetry} />;
      case 'analytics':   return <AnalyticsPage />;
      case 'experiments': return <ExperimentsPage />;
      case 'evaluation':  return <EvaluationPage />;
      case 'datasets':    return <DatasetsPage />;
      case 'system':      return <SystemPage />;
      default:            return <OverviewPage telemetry={telemetry} />;
    }
  };

  return (
    <div className="app-shell">
      <a href="#page-content" className="skip-link">Skip to content</a>
      <Sidebar
        currentPage={page}
        onNavigate={setPage}
      />
      {page === 'hardware' ? <header className="header"><strong>ESP32 · USB hardware</strong></header> : <Header
        connected={telemetry.connected}
        latest={telemetry.latest}
        paused={telemetry.paused}
        onOpenTour={() => setIsTourOpen(true)}
        onOpenSettings={() => setIsSettingsOpen(true)}
      />}
      <main id="page-content" ref={mainRef} tabIndex={-1} className="main-content">
        {renderPage()}
      </main>

      {/* Onboarding Tour Modal */}
      <OnboardingModal
        isOpen={isTourOpen}
        onClose={() => setIsTourOpen(false)}
        onNavigate={setPage}
      />

      {/* Settings & Safety Controls Modal */}
      <SettingsModal
        isOpen={isSettingsOpen}
        paused={telemetry.paused}
        setPaused={telemetry.setPaused}
        latest={telemetry.latest}
        onClose={() => setIsSettingsOpen(false)}
      />
    </div>
  );
}
