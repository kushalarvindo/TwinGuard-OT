import { useState } from 'react';
import { Activity, Box, Droplets, Waves } from 'lucide-react';
import { Area, AreaChart, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import ThreeTankRig from '../components/ThreeTankRig';
import type { useTelemetry } from '../hooks/useTelemetry';

function LevelGauge({ label, value, target, sensor = false }: {
  label: string; value?: number; target?: number; sensor?: boolean;
}) {
  return <figure className={sensor ? 'level-gauge sensor' : 'level-gauge'}>
    <div className="vessel" aria-hidden="true">
      {value !== undefined && <div className="water" style={{ height: Math.max(0, Math.min(100, value)) + '%' }} />}
      {target !== undefined && <div className="target-line" style={{ bottom: target + '%' }} />}
    </div>
    <figcaption>{label}<strong>{value === undefined ? '—' : value.toFixed(1) + '%'}</strong></figcaption>
  </figure>;
}

export default function OverviewPage({ telemetry }: { telemetry: ReturnType<typeof useTelemetry> }) {
  const { latest, history } = telemetry;
  const [view, setView] = useState<'diagram' | 'model'>('diagram');
  const data = history.slice(-150).map(frame => ({
    time: new Date(frame.timestamp * 1000).toLocaleTimeString(),
    tank: frame.true_level, sensor: frame.sensor_level, score: frame.anomaly_score,
  }));
  const metrics = [
    { label: 'Model residual', value: latest && latest.residual.toFixed(2) + ' pp', detail: 'Gap between the predicted level and the sensor, in percentage points.' },
    { label: 'Detector score', value: latest?.anomaly_score.toFixed(3), detail: latest ? (latest.is_anomaly ? 'The detector flagged this reading.' : 'The detector did not flag this reading.') : 'Appears with the first reading.' },
    { label: 'Controller alarm', value: latest && (['Clear', 'Low level', 'High level', 'Safety interlock'][latest.alarm_state] ?? 'Unknown'), detail: latest ? 'Controller mode · ' + latest.plc_mode : 'Reported by the simulated controller.' },
  ];
  const tooltipStyle = { background: 'var(--bg-overlay)', color: 'var(--text-primary)', border: '1px solid var(--border)', borderRadius: 12 };
  return <div className="overview">
    <div className="page-header"><h1 className="page-title">Tank overview</h1>
      <p className="page-sub">Follow the water level in the simulator and the reading its sensor sends to the controller.</p>
    </div>
    {latest?.active_attack && <p className="attack-active-banner">Active simulation scenario · {latest.active_attack.replace(/_/g, ' ')}</p>}
    <section className="tank-stage" aria-labelledby="tank-title">
      <div className="tank-description">
        <Waves size={34} aria-hidden="true" />
        <h2 id="tank-title">Water tank</h2>
        <p>{latest ? 'The pump fills the simulated tank. Compare its level with the reading the controller receives.' :
          'Waiting for the first reading. Start the TwinGuard backend on the lab laptop. This view updates automatically when the simulator sends data.'}</p>
        {latest && <div className="view-switch" role="group" aria-label="Tank view">
          <button aria-pressed={view === 'diagram'} onClick={() => setView('diagram')}><Droplets size={15} />Diagram</button>
          <button aria-pressed={view === 'model'} onClick={() => setView('model')}><Box size={15} />3D model</button>
        </div>}
      </div>
      {view === 'model' && latest ? <ThreeTankRig frame={latest} height={280} /> :
        <div className="gauge-pair">
          <LevelGauge label="Simulated tank" value={latest?.true_level} target={latest?.setpoint} />
          <LevelGauge label="Sensor reading" value={latest?.sensor_level} target={latest?.setpoint} sensor />
        </div>}
    </section>
    <dl className="actuator-strip">
      {[
        ['Pump', latest && (latest.pump_state ? 'On' : 'Off')],
        ['Outlet valve', latest && (latest.valve_state ? 'Open' : 'Closed')],
        ['Target level', latest && latest.setpoint + '%'],
        ['Control limits', latest && latest.low_threshold + '% – ' + latest.high_threshold + '%'],
      ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '—'}</dd></div>)}
    </dl>
    <div className="grid-3 reading-cards">{metrics.map(metric =>
      <section className="metric-card" key={metric.label}><h2 className="metric-label">{metric.label}</h2>
        <strong className="reading-number">{metric.value ?? '—'}</strong><p className="metric-sub">{metric.detail}</p>
      </section>)}</div>
    <div className="grid-2">
      <section className="panel"><div className="panel-header"><h2 className="panel-title">Level over time</h2></div>
        <div className="panel-body"><p className="chart-key">Solid line · simulated tank　 Dashed line · sensor</p>
        {data.length ? <ResponsiveContainer width="100%" height={160}><LineChart data={data}>
          <XAxis dataKey="time" minTickGap={48} tick={{ fontSize: 10 }} /><YAxis domain={[0, 100]} width={40} unit="%" />
          <Tooltip contentStyle={tooltipStyle} />{latest && <ReferenceLine y={latest.setpoint} stroke="var(--text-muted)" strokeDasharray="2 5" />}
          <Line dataKey="tank" name="Simulated tank" unit="%" stroke="var(--chart-blue)" dot={false} isAnimationActive={false} />
          <Line dataKey="sensor" name="Sensor reading" unit="%" stroke="var(--chart-purple)" strokeDasharray="5 3" dot={false} isAnimationActive={false} />
        </LineChart></ResponsiveContainer> : <p className="chart-empty">Level history will appear here.</p>}</div>
      </section>
      <section className="panel"><div className="panel-header"><h2 className="panel-title">Detector score over time</h2></div>
        <div className="panel-body"><p className="chart-key">Use Alerts to see which condition the detector observed.</p>
        {data.length ? <ResponsiveContainer width="100%" height={160}><AreaChart data={data}>
          <XAxis dataKey="time" minTickGap={48} tick={{ fontSize: 10 }} /><YAxis width={40} />
          <Tooltip contentStyle={tooltipStyle} /><Area dataKey="score" name="Detector score" stroke="var(--chart-amber)" fill="var(--color-amber-bg)" isAnimationActive={false} />
        </AreaChart></ResponsiveContainer> : <p className="chart-empty">Score history will appear here.</p>}</div>
      </section>
    </div>
    {latest && <details className="readout-details"><summary><Activity size={16} /> More process readings</summary>
      <dl className="actuator-strip">
        {[
          ['Inflow', latest.inflow.toFixed(2) + ' %/s'], ['Outflow', latest.outflow.toFixed(2) + ' %/s'],
          ['Request rate', latest.request_rate.toFixed(1) + ' per second'], ['Overflow', latest.is_overflow ? 'Yes' : 'No'],
        ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl></details>}
  </div>;
}
