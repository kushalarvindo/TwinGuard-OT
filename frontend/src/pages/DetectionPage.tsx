import { useTelemetry } from '../hooks/useTelemetry';
import { useAlerts } from '../hooks/useAlerts';
import type { AnomalyEvent } from '../types';
import { ShieldAlert, ShieldOff } from 'lucide-react';

interface Props { telemetry: ReturnType<typeof useTelemetry>; }



function fmtTs(ts: number) {
  return new Date(ts * 1000).toLocaleString();
}

function fmtDuration(sec: number) {
  if (sec < 1) return '<1s';
  if (sec < 60) return `${Math.round(sec)}s`;
  return `${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s`;
}

function barClass(sev: AnomalyEvent['severity']) {
  return ['CRITICAL', 'HIGH', 'MEDIUM', 'INFO'].includes(sev) ? sev : 'INFO';
}

export default function DetectionPage({ telemetry }: Props) {
  const { latest } = telemetry;

  // Alert feed = the backend's deduplicated anomaly episodes (one card per anomaly, updated in
  // place). It must NOT be derived from telemetry frames: every 5 Hz frame flagged is_anomaly
  // would otherwise become its own "alert".
  const { events: alerts, error, loaded } = useAlerts();
  const activeCount = alerts.filter(a => a.status === 'ACTIVE').length;

  const det = latest && telemetry.connected && !telemetry.paused ? {
    is_anomaly: latest.is_anomaly,
    anomaly_score: latest.anomaly_score,
  } : null;

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Alerts</h1>
        <div className="page-sub">See which readings triggered a check. Repeated observations are grouped into one incident until the condition clears.</div>
      </div>

      {/* Detection status */}
      <div className="grid-3" style={{ marginBottom: 14 }}>
        <div className="metric-card" style={{ borderColor: det?.is_anomaly ? 'rgba(239,68,68,0.3)' : 'rgba(34,197,94,0.2)' }}>
          <div className="metric-label">Detection Status</div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 4 }}>
            {det?.is_anomaly
              ? <ShieldOff size={28} color="var(--color-red)" />
              : <ShieldAlert size={28} color={det ? 'var(--color-green)' : 'var(--text-muted)'} />}
            <div>
              <div style={{ fontSize: 14, fontWeight: 700, color: !det ? 'var(--text-muted)' : det.is_anomaly ? 'var(--color-red)' : 'var(--color-green)' }}>
                {!det ? (telemetry.paused ? 'Readings paused' : 'Waiting for readings') : det.is_anomaly ? 'Flagged reading' : 'No flag'}
              </div>
              <div style={{ fontSize: 10, color: 'var(--text-muted)' }}>Latest simulator reading</div>
            </div>
          </div>
        </div>
        <div className="metric-card">
          <div className="metric-label">Anomaly Score</div>
          <div className="metric-value" style={{ color: det?.is_anomaly ? 'var(--color-red)' : 'var(--text-primary)' }}>
            {det ? det.anomaly_score.toFixed(4) : '—'}
          </div>
          <div className="metric-sub">Score reported by the detection engine</div>
        </div>
        <div className="metric-card">
          <div className="metric-label">Recent incidents</div>
          <div className="metric-value" style={{ color: activeCount > 0 ? 'var(--color-red)' : alerts.length > 0 ? 'var(--color-amber)' : 'var(--text-primary)' }}>
            {loaded ? alerts.length : '—'}
          </div>
          <div className="metric-sub">{loaded ? activeCount + ' active · ' + (alerts.length - activeCount) + ' resolved' : 'Waiting for incident history'}</div>
        </div>
      </div>

      {/* Active spoofing indicator */}
      {det && latest?.sensor_spoofed && (
        <div className="attack-active-banner" style={{ marginBottom: 14 }}>
          Simulated sensor override · Tank level {latest.true_level.toFixed(1)}% vs Reported: {latest.sensor_level.toFixed(1)}%
          · Model residual {latest.residual.toFixed(1)} pp
        </div>
      )}

      {/* Alert feed */}
      <div className="panel">
        <div className="panel-header">
          <span className="panel-title">Incident history</span>
          <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>Latest 50 incidents</span>
        </div>
        {error && <p className="feed-notice" role="status">{loaded ? "Could not refresh. Showing the last saved list." : "Incident history is unavailable."} The dashboard will retry automatically.</p>}
        <div style={{ maxHeight: 500, overflowY: 'auto' }}>
          {alerts.length === 0 ? (
            <div className="empty-state">
              <ShieldAlert size={24} style={{ marginBottom: 8, opacity: 0.3 }} />
              {loaded ? 'No recorded incidents yet.' : error ? 'No history to display yet.' : 'Loading incident history…'}
            </div>
          ) : (
            alerts.map(e => (
              <div key={e.id} className="alert-item" >
                <div className={`alert-bar ${barClass(e.severity)}`} />
                <div style={{ flex: 1 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                    <div className="alert-title">
                      <span className="mono" style={{ color: 'var(--text-muted)', marginRight: 8 }}>{e.rule_id}</span>
                      {e.rule_name.replace(/_/g, ' ')}
                    </div>
                    <span className={`badge ${e.status === 'ACTIVE' ? 'red' : 'gray'}`} style={{ flexShrink: 0 }}>
                      {e.status}
                    </span>
                  </div>
                  <div className="alert-meta">{e.explanation}</div>
                  <div className="alert-meta">
                    Score: {e.anomaly_score.toFixed(4)} · Residual: {e.residual.toFixed(1)} pp · Level: {e.sensor_level.toFixed(1)}%
                    {' · '}{e.severity} · {e.source.replace(/_/g, ' ')}
                  </div>
                  <div className="alert-meta" style={{ marginTop: 2, fontFamily: 'var(--font-mono)', fontSize: 10 }}>
                    First seen {fmtTs(e.first_seen)} · Last seen {fmtTs(e.last_seen)} · {fmtDuration(e.duration_sec)} · ×{e.occurrence_count}
                  </div>
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      {/* Detection rules */}
      <div className="panel" style={{ marginTop: 14 }}>
        <div className="panel-header"><span className="panel-title">Detection Rules</span></div>
        <div className="panel-body no-pad">
          {[
            { id: 'R001', name: 'Unexpected Pump Activation', category: 'PHYSICAL', desc: 'Pump ON while sensor level ≥ high threshold' },
            { id: 'R002', name: 'Process Residual Violation', category: 'HYBRID', desc: 'Reported level differs from the model reference by more than the configured limit' },
            { id: 'R003', name: 'Impossible Level Rate', category: 'PHYSICAL', desc: 'Rate of change exceeds max physical pump capacity' },
            { id: 'R004', name: 'High Request Rate Flood', category: 'CYBER', desc: 'Modbus request rate > 30 r/s — suspected DoS' },
            { id: 'R005', name: 'Abnormal Setpoint', category: 'HYBRID', desc: 'Setpoint outside safe operating envelope [15%, 90%]' },
            { id: 'R006', name: 'Frozen Sensor Detection', category: 'PHYSICAL', desc: 'Sensor static for > 15 scans while pump active' },
          ].map(r => (
            <div key={r.id} style={{ padding: '8px 14px', borderBottom: '1px solid var(--border-light)', display: 'flex', gap: 12, alignItems: 'flex-start' }}>
              <span className="mono" style={{ color: 'var(--text-muted)', fontSize: 11, minWidth: 40 }}>{r.id}</span>
              <div>
                <div style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--text-primary)', marginBottom: 2 }}>{r.name}</div>
                <div style={{ fontSize: 10.5, color: 'var(--text-muted)' }}>{r.desc}</div>
              </div>
              <span className={`badge ${r.category === 'PHYSICAL' ? 'blue' : r.category === 'CYBER' ? 'amber' : 'red'}`} style={{ marginLeft: 'auto', flexShrink: 0 }}>
                {r.category}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
