import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { AnomalyEvent } from '../types';

interface UseAlertsReturn {
  events: AnomalyEvent[];
  loaded: boolean;
  error: string | null;
}

/**
 * Polls the backend's deduplicated anomaly episodes.
 *
 * The server is the single source of truth: each response REPLACES the list (no client-side
 * accumulation), so a poll can never add duplicates. Episodes carry a stable `id`, which the
 * UI uses as the React key so an active episode updates in place instead of re-rendering as a
 * new card. A sequence guard drops out-of-order responses and overlapping requests.
 */
export function useAlerts(pollMs = 1000, limit = 50): UseAlertsReturn {
  const [events, setEvents] = useState<AnomalyEvent[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seqRef = useRef(0);
  const inFlightRef = useRef(false);

  useEffect(() => {
    let cancelled = false;

    const load = async () => {
      if (inFlightRef.current || document.hidden) return;
      inFlightRef.current = true;
      const seq = ++seqRef.current;
      try {
        const data = await api.detection.alerts(limit);
        if (!cancelled && seq === seqRef.current) {
          setEvents(data);
          setLoaded(true);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Failed to load alerts');
      } finally {
        inFlightRef.current = false;
      }
    };

    load();
    const timer = setInterval(load, pollMs);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [pollMs, limit]);

  return { events, error, loaded };
}
