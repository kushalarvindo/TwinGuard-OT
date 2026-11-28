import { useEffect, useState } from 'react';
import { api } from '../api';

export default function HardwarePage() {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.hardware>> | null>(null);
  const [offline, setOffline] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const next = await api.hardware(controller.signal);
        if (controller.signal.aborted) return;
        setData(next);
        setOffline(false);
      } catch {
        if (!controller.signal.aborted) setOffline(true);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 750);
      }
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);

  const sample = data?.latest;
  const status = offline ? 'Lost contact with the backend. Retrying…' : !data ? 'Checking the receiver…' : {
    live: 'Receiving USB readings',
    waiting: 'Port open. Waiting for a complete reading from the tested sketch.',
    disabled: 'Set TWINGUARD_SERIAL_PORT to the ESP32 port and restart the backend.',
    error: 'USB receiver needs attention. ' + data.message,
    stale: 'Readings stopped. Check the USB cable and board.',
  }[data.state];
  const current = !offline && data?.state === 'live';
  const rows = [
    ['Measured level', sample?.level_pct == null ? (sample ? 'Sensor unavailable' : '—') : sample.level_pct + '%'],
    ['Sensor distance', sample?.distance_cm == null ? '—' : sample.distance_cm + ' cm'],
    ['Pump command', sample ? (sample.pump_on ? 'On' : 'Off') : '—'],
    ['Float switch', sample ? (sample.float_triggered ? 'Triggered' : 'Normal') : '—'],
  ];
  return <div>
    <div className="page-header"><h1 className="page-title">Physical tank</h1>
      <p className="page-sub">Measurements from the ESP32 over USB. The board controls the pump locally.</p></div>
    <section className="panel"><div className="panel-header"><h2 className="panel-title">USB receiver {data?.port && '· ' + data.port}</h2></div>
      <div className="panel-body"><p role="status">{status}</p>
        {sample && <p>{current ? 'Received' : 'Last received'} at {new Date(sample.timestamp * 1000).toLocaleTimeString()} · {sample.status}</p>}
      </div></section>
    <div className="grid-4 reading-cards">{rows.map(([label,value]) =>
      <div className="metric-card" key={label}><div className="metric-label">{label}</div><div className="reading-number">{value}</div></div>)}</div>
    <section className="panel"><div className="panel-header"><h2 className="panel-title">Tank prediction</h2></div>
      <div className="panel-body">
        {sample?.predicted_pct != null ? <>
          <p>Predicted level <strong>{sample.predicted_pct.toFixed(1)}%</strong> · Model residual <strong>{sample.residual_pp?.toFixed(1)} pp</strong></p>
          <p>{sample.residual_alert ? 'Level discrepancy exceeds the threshold' : 'Level discrepancy within threshold'} ({data?.threshold} percentage points).</p>
        </> : <p>{data?.calibrated ? 'The model needs two consecutive valid readings.' : 'Set the measured fill rate to enable predictions. USB measurements can be viewed before calibration.'}</p>}
        {data?.log_id && <a className="text-action" href={api.datasets.downloadUrl(data.log_id)} download>Download hardware readings (CSV)</a>}
      </div></section>
  </div>;
}
