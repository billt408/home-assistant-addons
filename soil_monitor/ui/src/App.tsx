import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  FileCode2,
  MessageSquare,
  Plus,
  RefreshCw,
  RotateCcw,
  ScrollText,
  Trash2,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';

export interface SensorAnalytics {
  sample_count?: number;
  drying_rate_pct_per_hr?: number | null;
  min_moisture_pct?: number | null;
  max_moisture_pct?: number | null;
  avg_moisture_pct?: number | null;
  avg_rssi_dbm?: number | null;
  last_irrigation_ts?: number | null;
  irrigation_events?: number;
}

export interface SensorRow {
  device_id: string;
  friendly_name: string;
  zone: string;
  chip: string;
  dry_v: number;
  wet_v: number;
  dry_alert_pct: number;
  sleep_minutes: number;
  active: boolean;
  notes: string;
  last_ts: number | null;
  last_voltage: number | null;
  last_moisture_pct: number | null;
  last_level: string | null;
  last_rssi_dbm: number | null;
  last_rssi_ts?: number | null;
  last_rssi_age_seconds?: number | null;
  is_stale: boolean;
  age_seconds: number | null;
  last_battery_ts?: number | null;
  last_battery_pct?: number | null;
  last_battery_v?: number | null;
  last_dry_sms_ts?: number | null;
  sms_armed?: boolean;
  sms_cooldown_remaining_s?: number;
  analytics?: SensorAnalytics;
}

export interface UnregisteredNode {
  device_id: string;
  chip: string | null;
  last_voltage: number | null;
  last_level: string | null;
  last_rssi_dbm: number | null;
  last_battery_pct?: number | null;
  last_battery_v?: number | null;
  topic: string | null;
  last_seen_ts: number;
  message_count: number;
}

export interface HistoryPoint {
  ts: number;
  voltage: number | null;
  moisture_pct: number | null;
  level: string;
  rssi_dbm: number | null;
}

export interface BatteryPoint {
  ts: number;
  battery_pct: number | null;
  battery_v: number | null;
}

export interface WorkerHealth {
  connected: boolean;
  error?: string | null;
}

export interface DashboardState {
  app_version: string;
  run_id: string;
  site_name: string;
  timezone: string;
  topic_prefix: string;
  mqtt_host: string;
  mqtt_port: number;
  poll_seconds: number;
  server_ts: number;
  messages_ingested: number;
  last_mqtt_ingest_ts: number | null;
  last_analytics_duration_ms: number | null;
  workers: Record<string, WorkerHealth>;
  parms_status: {
    path?: string;
    restart_required?: boolean;
    restarting?: boolean;
  };
  sms_alerts?: {
    enabled: boolean;
    provider: string;
    recipient_count: number;
    recipients: string[];
    cooldown_hours?: number;
    send_window?: string;
    send_window_timezone?: string;
    alert_log_retention_days?: number;
    in_send_window?: boolean;
    alerts_sent_count: number;
    last_alert_ts?: number | null;
    last_alert_summary?: string | null;
    last_error?: string | null;
  } | null;
  db_stats: {
    sensors_count: number;
    readings_count: number;
    battery_readings_count?: number;
    alert_logs_count?: number;
    unregistered_count: number;
    db_size_kb: number;
  };
  sensors: SensorRow[];
  unregistered: UnregisteredNode[];
}

export interface AlertLogEntry {
  id: number;
  ts: number;
  device_id: string;
  friendly_name: string;
  zone: string;
  provider: string;
  status: string;
  is_test: boolean;
  moisture_pct: number | null;
  dry_alert_pct: number | null;
  voltage: number | null;
  recipients: string[];
  sent: string[];
  errors: string[];
  message_body: string;
}

export interface SmsAlertsConfig {
  enabled: boolean;
  provider: 'twilio' | 'email_sms' | 'webhook';
  recipients: string[];
  cooldown_hours: number;
  hysteresis_pct: number;
  send_window: string;
  send_window_timezone: string;
  alert_log_retention_days: number;
  twilio_account_sid: string;
  twilio_auth_token: string;
  twilio_from_number: string;
  smtp_host: string;
  smtp_port: number;
  smtp_username: string;
  smtp_password: string;
  webhook_url: string;
  webhook_token: string;
}

interface SeriesStyle {
  color: string;
  dashArray?: string;
  label: string;
}

const SERIES_STYLES: SeriesStyle[] = [
  { color: '#0284c7', dashArray: undefined, label: 'Solid' },
  { color: '#ea580c', dashArray: '8 5', label: 'Dashed' },
  { color: '#16a34a', dashArray: '1.5 5', label: 'Dotted' },
  { color: '#9333ea', dashArray: '10 4 1.5 4', label: 'Dash-Dot' },
  { color: '#e11d48', dashArray: '4 4', label: 'Short Dash' },
  { color: '#ca8a04', dashArray: '10 3.5 1.5 3.5 1.5 3.5', label: 'Dash-Dot-Dot' },
  { color: '#0d9488', dashArray: '6 3 2 3', label: 'Med Dash-Dot' },
  { color: '#4f46e5', dashArray: '14 5', label: 'Wide Dash' },
];

function SeriesSwatch({ style }: { style: SeriesStyle }) {
  return (
    <svg width="24" height="10" viewBox="0 0 24 10" className="shrink-0" aria-hidden="true">
      <line
        x1="1.5"
        y1="5"
        x2="22.5"
        y2="5"
        stroke={style.color}
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeDasharray={style.dashArray}
      />
    </svg>
  );
}

interface RssiSignalMeta {
  label: 'Strong' | 'VGood' | 'Good' | 'Fair' | 'Weak';
  bars: number;
  barColor: string;
  textClass: string;
  boxClass: string;
  rangeTitle: string;
}

function getRssiSignalMeta(rssiDbm: number): RssiSignalMeta {
  if (rssiDbm >= -50) {
    return {
      label: 'Strong',
      bars: 4,
      barColor: '#059669',
      textClass: 'text-emerald-700 font-semibold',
      boxClass: 'bg-emerald-50 text-emerald-800 border-emerald-300 shadow-sm',
      rangeTitle: 'Excellent / Strong (>= -50 dBm)',
    };
  }
  if (rssiDbm >= -67) {
    return {
      label: 'VGood',
      bars: 4,
      barColor: '#0d9488',
      textClass: 'text-teal-700 font-semibold',
      boxClass: 'bg-teal-50 text-teal-800 border-teal-300 shadow-sm',
      rangeTitle: 'Very Good (-51 to -67 dBm)',
    };
  }
  if (rssiDbm >= -75) {
    return {
      label: 'Good',
      bars: 3,
      barColor: '#0284c7',
      textClass: 'text-sky-700 font-semibold',
      boxClass: 'bg-sky-50 text-sky-800 border-sky-300 shadow-sm',
      rangeTitle: 'Good / Reliable (-68 to -75 dBm)',
    };
  }
  if (rssiDbm >= -84) {
    return {
      label: 'Fair',
      bars: 2,
      barColor: '#d97706',
      textClass: 'text-amber-700 font-semibold',
      boxClass: 'bg-amber-50 text-amber-800 border-amber-300 shadow-sm',
      rangeTitle: 'Fair / Marginal (-76 to -84 dBm)',
    };
  }
  return {
    label: 'Weak',
    bars: 1,
    barColor: '#e11d48',
    textClass: 'text-rose-700 font-semibold',
    boxClass: 'bg-rose-50 text-rose-800 border-rose-300 shadow-sm',
    rangeTitle: 'Weak / Unreliable (<= -85 dBm)',
  };
}

function RssiStrengthBadge({ rssiDbm }: { rssiDbm: number | null | undefined }) {
  if (rssiDbm === null || rssiDbm === undefined) return null;
  const meta = getRssiSignalMeta(rssiDbm);
  return (
    <span
      title={`${meta.rangeTitle} · Measured ${rssiDbm} dBm`}
      className={`inline-flex items-center gap-1 px-1.5 py-0.5 text-[10px] font-semibold rounded border whitespace-nowrap shrink-0 ${meta.boxClass}`}
    >
      <svg width="13" height="11" viewBox="0 0 13 11" className="shrink-0" aria-hidden="true">
        {[0, 1, 2, 3].map((idx) => {
          const h = 3 + idx * 2.2;
          const active = idx < meta.bars;
          return (
            <rect
              key={idx}
              x={idx * 3.2}
              y={10.5 - h}
              width="2.2"
              height={h}
              rx="0.5"
              fill={active ? meta.barColor : '#cbd5e1'}
            />
          );
        })}
      </svg>
      <span>{meta.label}</span>
    </span>
  );
}

function formatRelativeAge(seconds: number | null): string {
  if (seconds === null || seconds < 0) return 'Never';
  if (seconds < 60) return `${Math.round(seconds)}s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m ago`;
  if (seconds < 86400) return `${(seconds / 3600).toFixed(1)}h ago`;
  return `${(seconds / 86400).toFixed(1)}d ago`;
}

function formatClock(ts: number, timeZone?: string, withSeconds = false): string {
  const opts: Intl.DateTimeFormatOptions = {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    ...(withSeconds ? { second: '2-digit' } : {}),
  };
  try {
    return new Date(ts * 1000).toLocaleString(undefined, timeZone ? { ...opts, timeZone } : opts);
  } catch {
    return new Date(ts * 1000).toLocaleString(undefined, opts);
  }
}

interface TimeRange {
  startTs: number;
  endTs: number;
}

interface ChartDragState {
  mode: 'pan' | 'select';
  anchorClientX: number;
  anchorTs: number;
  currentTs: number;
  origStart: number;
  origEnd: number;
}

const MIN_ZOOM_SPAN_SECONDS = 60; // 1-minute granularity

function clampZoomRange(
  startTs: number,
  endTs: number,
  outerMinTs: number,
  outerMaxTs: number
): TimeRange | null {
  const fullSpan = Math.max(MIN_ZOOM_SPAN_SECONDS, outerMaxTs - outerMinTs);
  let s = Math.min(startTs, endTs);
  let e = Math.max(startTs, endTs);
  let span = e - s;
  if (span >= fullSpan * 0.985) {
    return null;
  }
  if (span < MIN_ZOOM_SPAN_SECONDS) {
    const mid = (s + e) / 2;
    s = mid - MIN_ZOOM_SPAN_SECONDS / 2;
    e = mid + MIN_ZOOM_SPAN_SECONDS / 2;
    span = MIN_ZOOM_SPAN_SECONDS;
  }
  if (s < outerMinTs) {
    s = outerMinTs;
    e = Math.min(outerMaxTs, s + span);
  }
  if (e > outerMaxTs) {
    e = outerMaxTs;
    s = Math.max(outerMinTs, e - span);
  }
  return { startTs: Math.round(s), endTs: Math.round(e) };
}

function formatZoomSpan(seconds: number): string {
  if (seconds < 3600) {
    return `${Math.max(1, Math.round(seconds / 60))}m`;
  }
  if (seconds < 86400) {
    const h = seconds / 3600;
    return `${Number.isInteger(h) ? h : h.toFixed(1)}h`;
  }
  const d = seconds / 86400;
  return `${Number.isInteger(d) ? d : d.toFixed(1)}d`;
}

function sliceSeriesForWindow<T extends { ts: number }>(
  points: T[],
  minTs: number,
  maxTs: number
): T[] {
  if (!points.length) return points;
  let startIdx = 0;
  while (startIdx < points.length && points[startIdx].ts < minTs) {
    startIdx++;
  }
  const keepFrom = Math.max(0, startIdx - 1);
  let endIdx = points.length - 1;
  while (endIdx >= keepFrom && points[endIdx].ts > maxTs) {
    endIdx--;
  }
  const keepTo = Math.min(points.length - 1, endIdx + 1);
  return points.slice(keepFrom, keepTo + 1);
}

function formatLiveDateTime(ms: number, timeZone?: string): string {
  const opts: Intl.DateTimeFormatOptions = {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  };
  try {
    return new Date(ms).toLocaleString(undefined, timeZone ? { ...opts, timeZone } : opts);
  } catch {
    return new Date(ms).toLocaleString(undefined, opts);
  }
}

function formatCooldownRemaining(seconds?: number): string {
  if (!seconds || seconds <= 0) return 'Ready';
  if (seconds < 60) return `${Math.ceil(seconds)}s left`;
  const totalMins = Math.ceil(seconds / 60);
  if (totalMins < 60) return `${totalMins}m left`;
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  return mins > 0 ? `${hrs}h ${mins}m left` : `${hrs}h left`;
}

function splitSendWindow(win?: string): [string, string] {
  const parts = String(win || '09:00-19:00').split('-');
  const norm = (v: string | undefined, fb: string) =>
    v && /^\d{2}:\d{2}$/.test(v.trim()) ? v.trim() : fb;
  return [norm(parts[0], '09:00'), norm(parts[1], '19:00')];
}

function levelTextClass(level: string | null, stale: boolean): string {
  if (stale) return 'text-amber-700 font-semibold';
  if (level === 'fault' || level === 'dry') return 'text-rose-700 font-semibold';
  if (level === 'wet') return 'text-cyan-700 font-semibold';
  if (level === 'moist') return 'text-emerald-700 font-semibold';
  return 'text-slate-600';
}

export function App() {
  const [state, setState] = useState<DashboardState | null>(null);
  const [history, setHistory] = useState<Record<string, HistoryPoint[]>>({});
  const [batteryHistory, setBatteryHistory] = useState<Record<string, BatteryPoint[]>>({});
  const [hours, setHours] = useState<number>(24);
  const [batteryHours, setBatteryHours] = useState<number>(24);
  const [metric, setMetric] = useState<'moisture_pct' | 'voltage'>('moisture_pct');
  const [batteryMetric, setBatteryMetric] = useState<'battery_pct' | 'battery_v'>('battery_pct');
  const [zoneFilter, setZoneFilter] = useState<string>('ALL');
  const [searchText, setSearchText] = useState<string>('');
  const [hiddenNodes, setHiddenNodes] = useState<Record<string, boolean>>({});
  const [hiddenBatteryNodes, setHiddenBatteryNodes] = useState<Record<string, boolean>>({});
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const [batteryHoverIdx, setBatteryHoverIdx] = useState<number | null>(null);
  const [moistureZoom, setMoistureZoom] = useState<TimeRange | null>(null);
  const [batteryZoom, setBatteryZoom] = useState<TimeRange | null>(null);
  const [moistureDrag, setMoistureDrag] = useState<ChartDragState | null>(null);
  const [batteryDrag, setBatteryDrag] = useState<ChartDragState | null>(null);
  const moistureSvgRef = useRef<SVGSVGElement | null>(null);
  const batterySvgRef = useRef<SVGSVGElement | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  // Modals
  const [sensorModalOpen, setSensorModalOpen] = useState(false);
  const [editingSensor, setEditingSensor] = useState<Partial<SensorRow>>({});
  const [parmsModalOpen, setParmsModalOpen] = useState(false);
  const [parmsContent, setParmsContent] = useState('');
  const [parmsRedactedCount, setParmsRedactedCount] = useState(0);
  const [parmsError, setParmsError] = useState<string | null>(null);
  const [docsModalOpen, setDocsModalOpen] = useState(false);
  const [docsContent, setDocsContent] = useState('');
  const [smsModalOpen, setSmsModalOpen] = useState(false);
  const [smsDraft, setSmsDraft] = useState<SmsAlertsConfig>({
    enabled: false,
    provider: 'twilio',
    recipients: [],
    cooldown_hours: 12,
    hysteresis_pct: 5,
    send_window: '09:00-19:00',
    send_window_timezone: 'America/Los_Angeles',
    alert_log_retention_days: 90,
    twilio_account_sid: '',
    twilio_auth_token: '',
    twilio_from_number: '',
    smtp_host: 'smtp.gmail.com',
    smtp_port: 587,
    smtp_username: '',
    smtp_password: '',
    webhook_url: '',
    webhook_token: '',
  });
  const [newPhoneInput, setNewPhoneInput] = useState('');
  const [sendTestOnAdd, setSendTestOnAdd] = useState(true);
  const [smsBusy, setSmsBusy] = useState(false);
  const [resettingCooldownId, setResettingCooldownId] = useState<string | null>(null);
  const [checkingRssiId, setCheckingRssiId] = useState<string | null>(null);
  const [smsTestOutput, setSmsTestOutput] = useState<string | null>(null);
  const [alertLogsModalOpen, setAlertLogsModalOpen] = useState(false);
  const [alertLogs, setAlertLogs] = useState<AlertLogEntry[]>([]);
  const [alertLogsTotal, setAlertLogsTotal] = useState(0);
  const [alertLogsRetentionDays, setAlertLogsRetentionDays] = useState(90);
  const [alertLogsLoading, setAlertLogsLoading] = useState(false);
  const [alertLogsFilter, setAlertLogsFilter] = useState<'all' | 'sent' | 'errors'>('all');
  const [alertLogsDeviceFilter, setAlertLogsDeviceFilter] = useState<string>('ALL');
  const [expandedLogId, setExpandedLogId] = useState<number | null>(null);

  const notify = useCallback((kind: 'ok' | 'err', text: string) => {
    setToast({ kind, text });
    window.setTimeout(() => setToast(null), 4000);
  }, []);

  const fetchAll = useCallback(async () => {
    try {
      const mParams = new URLSearchParams({ hours: String(hours) });
      if (moistureZoom) {
        const pad = Math.min(1800, Math.max(60, Math.round((moistureZoom.endTs - moistureZoom.startTs) * 0.35)));
        mParams.set('start_ts', String(Math.floor(moistureZoom.startTs - pad)));
        mParams.set('end_ts', String(Math.ceil(moistureZoom.endTs + pad)));
      }
      const bParams = new URLSearchParams({ hours: String(batteryHours) });
      if (batteryZoom) {
        const pad = Math.min(1800, Math.max(60, Math.round((batteryZoom.endTs - batteryZoom.startTs) * 0.35)));
        bParams.set('start_ts', String(Math.floor(batteryZoom.startTs - pad)));
        bParams.set('end_ts', String(Math.ceil(batteryZoom.endTs + pad)));
      }

      const [stRes, hRes, bRes] = await Promise.all([
        fetch('api/state'),
        fetch(`api/history?${mParams.toString()}`),
        fetch(`api/battery-history?${bParams.toString()}`),
      ]);
      if (!stRes.ok) throw new Error(`HTTP ${stRes.status}`);
      const stJson: DashboardState = await stRes.json();
      setState(stJson);
      if (hRes.ok) {
        const hJson = await hRes.json();
        setHistory(hJson.series || {});
      }
      if (bRes.ok) {
        const bJson = await bRes.json();
        setBatteryHistory(bJson.series || {});
      }
    } catch (err) {
      notify('err', `Backend sync failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    } finally {
      setLoading(false);
    }
  }, [hours, batteryHours, moistureZoom, batteryZoom, notify]);

  useEffect(() => {
    const delay = moistureZoom || batteryZoom ? 160 : 0;
    const initial = window.setTimeout(fetchAll, delay);
    const timer = window.setInterval(fetchAll, Math.max(3, state?.poll_seconds || 5) * 1000);
    return () => {
      window.clearTimeout(initial);
      window.clearInterval(timer);
    };
  }, [fetchAll, state?.poll_seconds, moistureZoom, batteryZoom]);

  useEffect(() => {
    const clock = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(clock);
  }, []);

  const liveDateTime = formatLiveDateTime(nowMs, state?.timezone);

  const zones = useMemo(() => {
    const s = state?.sensors || [];
    return ['ALL', ...Array.from(new Set(s.map((x) => x.zone || 'Garden')))];
  }, [state?.sensors]);

  const filteredSensors = useMemo(() => {
    const list = state?.sensors || [];
    const q = searchText.trim().toLowerCase();
    return list.filter((s) => {
      if (zoneFilter !== 'ALL' && s.zone !== zoneFilter) return false;
      if (q && !`${s.device_id} ${s.friendly_name} ${s.zone} ${s.chip}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [state?.sensors, zoneFilter, searchText]);

  const kpis = useMemo(() => {
    const sensors = state?.sensors || [];
    const active = sensors.filter((s) => s.active);
    const dryOrFault = active.filter((s) => s.last_level === 'dry' || s.last_level === 'fault').length;
    const stale = active.filter((s) => s.is_stale).length;
    const unreg = state?.unregistered?.length || 0;
    return {
      activeCount: active.length,
      totalCount: sensors.length,
      dryOrFault,
      stale,
      unreg,
    };
  }, [state]);

  const openAddSensor = (preset?: Partial<SensorRow>) => {
    setEditingSensor({
      device_id: preset?.device_id || '',
      friendly_name: preset?.friendly_name || preset?.device_id || '',
      zone: preset?.zone || 'Garden',
      chip: preset?.chip || 'XIAO ESP32-S3',
      dry_v: preset?.dry_v ?? 2.45,
      wet_v: preset?.wet_v ?? 1.05,
      dry_alert_pct: preset?.dry_alert_pct ?? 28,
      sleep_minutes: preset?.sleep_minutes ?? 30,
      active: preset?.active ?? true,
      notes: preset?.notes || '',
    });
    setSensorModalOpen(true);
  };

  const handleSaveSensor = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await fetch('api/sensors', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(editingSensor),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.message || 'Save failed');
      setSensorModalOpen(false);
      notify('ok', `Saved node ${editingSensor.device_id}`);
      fetchAll();
    } catch (err) {
      notify('err', err instanceof Error ? err.message : 'Save error');
    }
  };

  const handleDeleteSensor = async (deviceId: string) => {
    try {
      const res = await fetch(`api/sensors/${encodeURIComponent(deviceId)}`, { method: 'DELETE' });
      if (!res.ok) throw new Error('Delete failed');
      notify('ok', `Removed sensor ${deviceId}`);
      fetchAll();
    } catch (err) {
      notify('err', err instanceof Error ? err.message : 'Delete error');
    }
  };

  const handleResetSensorCooldown = async (deviceId: string) => {
    setResettingCooldownId(deviceId);
    try {
      const res = await fetch(`api/sensors/${encodeURIComponent(deviceId)}/sms-cooldown/reset`, {
        method: 'POST',
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.message || 'Cooldown reset failed');
      notify('ok', `SMS cooldown reset for ${deviceId}`);
      fetchAll();
    } catch (err) {
      notify('err', err instanceof Error ? err.message : 'Could not reset cooldown');
    } finally {
      setResettingCooldownId(null);
    }
  };

  const handleCheckSensorRssi = async (deviceId: string) => {
    setCheckingRssiId(deviceId);
    try {
      const res = await fetch(`api/sensors/${encodeURIComponent(deviceId)}/rssi-check`, {
        method: 'POST',
      });
      const json = await res.json();
      if (!res.ok || json.status === 'error') {
        throw new Error(json.message || 'Wi-Fi signal request failed');
      }
      if (json.status === 'ok') {
        setState((prev) =>
          prev
            ? {
                ...prev,
                sensors: prev.sensors.map((row) =>
                  row.device_id === deviceId
                    ? {
                        ...row,
                        last_rssi_dbm: json.rssi_dbm,
                        last_rssi_ts: json.ts,
                        last_rssi_age_seconds: 0,
                      }
                    : row
                ),
              }
            : prev
        );
        notify('ok', `${deviceId} Wi-Fi signal: ${json.rssi_dbm} dBm`);
        fetchAll();
      } else {
        notify('err', json.message || `No immediate reply from ${deviceId} (node may be sleeping)`);
      }
    } catch (err) {
      notify('err', err instanceof Error ? err.message : 'Wi-Fi signal check failed');
    } finally {
      setCheckingRssiId(null);
    }
  };

  const handleOpenParms = async () => {
    try {
      const res = await fetch('api/parms');
      const json = await res.json();
      setParmsContent(json.content || '');
      setParmsRedactedCount(json.redacted_count || 0);
      setParmsError(null);
      setParmsModalOpen(true);
    } catch {
      notify('err', 'Could not load parms.ini');
    }
  };

  const handleSaveParms = async () => {
    setParmsError(null);
    try {
      const res = await fetch('api/parms', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: parmsContent }),
      });
      const json = await res.json();
      if (!res.ok) {
        setParmsError(json.message || 'Validation failed');
        return;
      }
      notify('ok', json.restart_required ? 'Saved parms.ini (Restart required to apply)' : 'Saved parms.ini');
      setParmsModalOpen(false);
      fetchAll();
    } catch (err) {
      setParmsError(err instanceof Error ? err.message : 'Save failed');
    }
  };

  const handleRestartEngine = async () => {
    try {
      await fetch('api/restart', { method: 'POST' });
      notify('ok', 'Graceful engine restart initiated (exit 75)');
    } catch {
      notify('err', 'Restart request failed');
    }
  };

  const handleOpenDocs = async () => {
    try {
      const res = await fetch('api/docs');
      const json = await res.json();
      const combined = (json.docs || []).map((d: { content: string }) => d.content).join('\n\n---\n\n');
      setDocsContent(combined || 'No documentation files found.');
      setDocsModalOpen(true);
    } catch {
      notify('err', 'Could not fetch docs');
    }
  };

  const handleSimulateTick = async () => {
    const firstId = state?.sensors?.[0]?.device_id || 'moisture1';
    try {
      await fetch('api/simulate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ device_id: firstId }),
      });
      notify('ok', `Simulated reading pushed for ${firstId}`);
      fetchAll();
    } catch {
      notify('err', 'Simulation failed');
    }
  };

  const fetchAlertLogs = useCallback(async (deviceId?: string) => {
    setAlertLogsLoading(true);
    try {
      const qs = new URLSearchParams({ limit: '250' });
      const targetDev = deviceId ?? alertLogsDeviceFilter;
      if (targetDev && targetDev !== 'ALL') {
        qs.set('device_id', targetDev);
      }
      const res = await fetch(`api/sms-alerts/logs?${qs.toString()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      setAlertLogs(Array.isArray(json.logs) ? json.logs : []);
      setAlertLogsTotal(Number(json.total_count ?? 0));
      setAlertLogsRetentionDays(Number(json.retention_days ?? 90));
    } catch {
      notify('err', 'Could not load sent alert log entries');
    } finally {
      setAlertLogsLoading(false);
    }
  }, [alertLogsDeviceFilter, notify]);

  const handleOpenAlertLogs = useCallback(async () => {
    setAlertLogsModalOpen(true);
    await fetchAlertLogs();
  }, [fetchAlertLogs]);

  const handleOpenSmsAlerts = async () => {
    setSmsTestOutput(null);
    try {
      const res = await fetch('api/sms-alerts');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      setSmsDraft({
        enabled: !!json.enabled,
        provider: json.provider || 'twilio',
        recipients: Array.isArray(json.recipients) ? json.recipients : [],
        cooldown_hours: Number(json.cooldown_hours ?? 12),
        hysteresis_pct: Number(json.hysteresis_pct ?? 5),
        send_window: json.send_window || '09:00-19:00',
        send_window_timezone: json.send_window_timezone || 'America/Los_Angeles',
        alert_log_retention_days: Number(json.alert_log_retention_days ?? 90),
        twilio_account_sid: json.twilio_account_sid || '',
        twilio_auth_token: json.twilio_auth_token || '',
        twilio_from_number: json.twilio_from_number || '',
        smtp_host: json.smtp_host || 'smtp.gmail.com',
        smtp_port: Number(json.smtp_port ?? 587),
        smtp_username: json.smtp_username || '',
        smtp_password: json.smtp_password || '',
        webhook_url: json.webhook_url || '',
        webhook_token: json.webhook_token || '',
      });
      setSmsModalOpen(true);
    } catch {
      notify('err', 'Could not load SMS alert settings');
    }
  };

  const handleSaveSmsAlerts = async (
    e?: React.FormEvent,
    draftOverride?: SmsAlertsConfig
  ) => {
    if (e) e.preventDefault();
    const payload = draftOverride ?? smsDraft;
    setSmsBusy(true);
    setSmsTestOutput(null);
    try {
      const res = await fetch('api/sms-alerts', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.message || 'Save failed');
      notify(
        'ok',
        `Saved SMS alerts (${payload.recipients.length} recipient${payload.recipients.length === 1 ? '' : 's'})`
      );
      fetchAll();
      return true;
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not save SMS settings';
      notify('err', msg);
      setSmsTestOutput(`ERROR: ${msg}`);
      return false;
    } finally {
      setSmsBusy(false);
    }
  };

  const handleSendTestSms = async (
    targetRecipients?: string[],
    draftOverride?: SmsAlertsConfig
  ) => {
    const saved = await handleSaveSmsAlerts(undefined, draftOverride);
    if (!saved) return;
    setSmsBusy(true);
    setSmsTestOutput(null);
    try {
      const res = await fetch('api/sms-alerts/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: targetRecipients?.length
          ? JSON.stringify({ recipients: targetRecipients })
          : undefined,
      });
      const json = await res.json();
      if (!res.ok) {
        setSmsTestOutput(`ERROR: ${json.message || (json.errors || []).join('; ') || 'Send failed'}`);
        return;
      }
      setSmsTestOutput(`Sent test alert to ${(json.sent || []).join(', ')}`);
      fetchAll();
    } catch (err) {
      setSmsTestOutput(`ERROR: ${err instanceof Error ? err.message : 'Send failed'}`);
    } finally {
      setSmsBusy(false);
    }
  };

  const handleAppendCarrierGateway = (domain: string) => {
    const raw = newPhoneInput.trim();
    if (!raw) {
      if (smsDraft.smtp_username.includes('@')) {
        setNewPhoneInput(smsDraft.smtp_username.trim());
      }
      return;
    }
    const localPart = raw.includes('@') ? raw.split('@')[0] : raw;
    let digits = localPart.replace(/\D/g, '');
    if (digits.length === 11 && digits.startsWith('1')) {
      digits = digits.slice(1);
    }
    if (digits.length === 10) {
      setNewPhoneInput(`${digits}@${domain}`);
    } else if (/^[^\s@]+$/.test(localPart)) {
      setNewPhoneInput(`${localPart}@${domain}`);
    }
  };

  const handleAddPhoneNumber = async () => {
    const clean = newPhoneInput.trim();
    if (!clean) return;
    if (smsDraft.provider === 'email_sms' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clean)) {
      setSmsTestOutput(
        `ERROR: Email-to-SMS requires a carrier email address (like 4085551234@vtext.com) or an email address — click a carrier button below to convert a 10-digit number.`
      );
      return;
    }
    const nextRecipients = smsDraft.recipients.includes(clean)
      ? smsDraft.recipients
      : [...smsDraft.recipients, clean];
    const nextDraft = { ...smsDraft, recipients: nextRecipients };
    setSmsDraft(nextDraft);
    setNewPhoneInput('');

    if (sendTestOnAdd) {
      await handleSendTestSms([clean], nextDraft);
    }
  };

  const sensorStyleMap = useMemo(() => {
    const map: Record<string, SeriesStyle> = {};
    (state?.sensors || []).forEach((s, idx) => {
      map[s.device_id] = SERIES_STYLES[idx % SERIES_STYLES.length];
    });
    return map;
  }, [state?.sensors]);

  // Shared wall-clock right edge so stacked Moisture and Battery charts always align vertically
  const sharedMaxTs = useMemo(() => {
    let latest = Math.max(Math.floor(nowMs / 1000), state?.server_ts ?? 0);
    Object.values(history).forEach((pts) => {
      pts.forEach((p) => {
        if (p.ts > latest) latest = p.ts;
      });
    });
    Object.values(batteryHistory).forEach((pts) => {
      pts.forEach((p) => {
        if (p.ts > latest) latest = p.ts;
      });
    });
    return latest;
  }, [nowMs, state?.server_ts, history, batteryHistory]);

  // Build aligned SVG chart geometry with pan/zoom support
  const chartModel = useMemo(() => {
    const visibleSensors = (state?.sensors || []).filter((s) => !hiddenNodes[s.device_id]);
    const outerMaxTs = sharedMaxTs;
    const outerMinTs = outerMaxTs - hours * 3600;
    const activeRange = moistureZoom
      ? clampZoomRange(moistureZoom.startTs, moistureZoom.endTs, outerMinTs, outerMaxTs)
      : null;
    const minTs = activeRange ? activeRange.startTs : outerMinTs;
    const maxTs = activeRange ? activeRange.endTs : outerMaxTs;
    const tsSpan = Math.max(MIN_ZOOM_SPAN_SECONDS, maxTs - minTs);

    const rawSeriesList = visibleSensors
      .map((s) => ({
        sensor: s,
        style: sensorStyleMap[s.device_id] || SERIES_STYLES[0],
        points: (history[s.device_id] || []).filter((p) =>
          metric === 'moisture_pct' ? p.moisture_pct !== null : p.voltage !== null
        ),
      }))
      .filter((entry) => entry.points.length > 0);

    const seriesList = rawSeriesList
      .map((entry) => ({
        ...entry,
        points: sliceSeriesForWindow(entry.points, minTs, maxTs),
      }))
      .filter((entry) => entry.points.length > 0);

    const visiblePts = seriesList.flatMap((e) =>
      e.points.filter((p) => p.ts >= minTs && p.ts <= maxTs).map((p) => p.ts)
    );

    const yMin = metric === 'moisture_pct' ? 0 : 0.6;
    const yMax = metric === 'moisture_pct' ? 100 : 2.8;
    const width = 920;
    const height = 280;
    const padL = 46;
    const padR = 16;
    const padT = 18;
    const padB = 34;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    const toX = (ts: number) => padL + ((ts - minTs) / tsSpan) * plotW;
    const toY = (val: number) => {
      const clamped = Math.max(yMin, Math.min(yMax, val));
      return padT + plotH - ((clamped - yMin) / (yMax - yMin)) * plotH;
    };

    const uniqueSortedTs = Array.from(new Set(visiblePts)).sort((a, b) => a - b);

    return {
      width,
      height,
      padL,
      padR,
      padT,
      padB,
      plotW,
      plotH,
      outerMinTs,
      outerMaxTs,
      minTs,
      maxTs,
      tsSpan,
      isZoomed: activeRange !== null,
      hasData: rawSeriesList.length > 0,
      yMin,
      yMax,
      seriesList,
      uniqueSortedTs,
      toX,
      toY,
    };
  }, [state?.sensors, sharedMaxTs, sensorStyleMap, hiddenNodes, history, metric, hours, moistureZoom]);

  const hoverTs =
    hoverIdx !== null && chartModel.uniqueSortedTs[hoverIdx] !== undefined
      ? chartModel.uniqueSortedTs[hoverIdx]
      : null;

  // Build separate Battery % SVG chart geometry with pan/zoom support
  const batteryChartModel = useMemo(() => {
    const visibleSensors = (state?.sensors || []).filter((s) => !hiddenBatteryNodes[s.device_id]);
    const outerMaxTs = sharedMaxTs;
    const outerMinTs = outerMaxTs - batteryHours * 3600;
    const activeRange = batteryZoom
      ? clampZoomRange(batteryZoom.startTs, batteryZoom.endTs, outerMinTs, outerMaxTs)
      : null;
    const minTs = activeRange ? activeRange.startTs : outerMinTs;
    const maxTs = activeRange ? activeRange.endTs : outerMaxTs;
    const tsSpan = Math.max(MIN_ZOOM_SPAN_SECONDS, maxTs - minTs);

    const rawSeriesList = visibleSensors
      .map((s) => ({
        sensor: s,
        style: sensorStyleMap[s.device_id] || SERIES_STYLES[0],
        points: (batteryHistory[s.device_id] || []).filter((p) =>
          batteryMetric === 'battery_pct' ? p.battery_pct !== null : p.battery_v !== null
        ),
      }))
      .filter((entry) => entry.points.length > 0);

    const seriesList = rawSeriesList
      .map((entry) => ({
        ...entry,
        points: sliceSeriesForWindow(entry.points, minTs, maxTs),
      }))
      .filter((entry) => entry.points.length > 0);

    const visiblePts = seriesList.flatMap((e) =>
      e.points.filter((p) => p.ts >= minTs && p.ts <= maxTs).map((p) => p.ts)
    );

    const yMin = batteryMetric === 'battery_pct' ? 0 : 3.2;
    const yMax = batteryMetric === 'battery_pct' ? 100 : 4.3;
    const width = 920;
    const height = 250;
    const padL = 46;
    const padR = 16;
    const padT = 18;
    const padB = 34;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    const toX = (ts: number) => padL + ((ts - minTs) / tsSpan) * plotW;
    const toY = (val: number) => {
      const clamped = Math.max(yMin, Math.min(yMax, val));
      return padT + plotH - ((clamped - yMin) / (yMax - yMin)) * plotH;
    };

    const uniqueSortedTs = Array.from(new Set(visiblePts)).sort((a, b) => a - b);

    return {
      width,
      height,
      padL,
      padR,
      padT,
      padB,
      plotW,
      plotH,
      outerMinTs,
      outerMaxTs,
      minTs,
      maxTs,
      tsSpan,
      isZoomed: activeRange !== null,
      hasData: rawSeriesList.length > 0,
      yMin,
      yMax,
      seriesList,
      uniqueSortedTs,
      toX,
      toY,
    };
  }, [state?.sensors, sharedMaxTs, sensorStyleMap, hiddenBatteryNodes, batteryHistory, batteryMetric, batteryHours, batteryZoom]);

  const batteryHoverTs =
    batteryHoverIdx !== null && batteryChartModel.uniqueSortedTs[batteryHoverIdx] !== undefined
      ? batteryChartModel.uniqueSortedTs[batteryHoverIdx]
      : null;

  const zoomChartByFactor = useCallback(
    (
      model: { outerMinTs: number; outerMaxTs: number; minTs: number; maxTs: number; tsSpan: number },
      setZoom: React.Dispatch<React.SetStateAction<TimeRange | null>>,
      factor: number,
      anchorFrac = 0.5
    ) => {
      const clampedFrac = Math.max(0, Math.min(1, anchorFrac));
      const anchorTs = model.minTs + clampedFrac * model.tsSpan;
      const nextSpan = Math.max(
        MIN_ZOOM_SPAN_SECONDS,
        Math.min(model.outerMaxTs - model.outerMinTs, model.tsSpan * factor)
      );
      const nextStart = anchorTs - clampedFrac * nextSpan;
      const nextEnd = nextStart + nextSpan;
      setZoom(clampZoomRange(nextStart, nextEnd, model.outerMinTs, model.outerMaxTs));
    },
    []
  );

  const panChartByFraction = useCallback(
    (
      model: { outerMinTs: number; outerMaxTs: number; minTs: number; maxTs: number; tsSpan: number },
      setZoom: React.Dispatch<React.SetStateAction<TimeRange | null>>,
      fraction: number
    ) => {
      const delta = Math.round(model.tsSpan * fraction);
      setZoom(clampZoomRange(model.minTs + delta, model.maxTs + delta, model.outerMinTs, model.outerMaxTs));
    },
    []
  );

  useEffect(() => {
    const el = moistureSvgRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (Math.abs(e.deltaY) < 0.5) return;
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      const svgX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * chartModel.width;
      const frac = Math.max(0, Math.min(1, (svgX - chartModel.padL) / chartModel.plotW));
      const factor = e.deltaY < 0 ? 0.72 : 1.38;
      zoomChartByFactor(chartModel, setMoistureZoom, factor, frac);
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [chartModel, zoomChartByFactor]);

  useEffect(() => {
    const el = batterySvgRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (Math.abs(e.deltaY) < 0.5) return;
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      const svgX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * batteryChartModel.width;
      const frac = Math.max(0, Math.min(1, (svgX - batteryChartModel.padL) / batteryChartModel.plotW));
      const factor = e.deltaY < 0 ? 0.72 : 1.38;
      zoomChartByFactor(batteryChartModel, setBatteryZoom, factor, frac);
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [batteryChartModel, zoomChartByFactor]);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      {/* Three-Zone Top Bar */}
      <header className="bg-white border-b border-slate-200 sticky top-0 z-30">
        <div className="max-w-[1380px] mx-auto px-6 py-3.5 flex items-center justify-between gap-8">
          <span className="text-base font-bold tracking-tight text-slate-900 whitespace-nowrap shrink-0">
            {state?.site_name || 'Yard Soil Monitor'}
          </span>

          <nav className="hidden md:flex items-center gap-6 text-sm font-medium text-slate-600">
            <button
              type="button"
              onClick={handleOpenSmsAlerts}
              className="py-1 border-b-2 border-transparent hover:text-slate-900 hover:border-slate-300 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              SMS Alerts
            </button>
            <button
              type="button"
              onClick={handleOpenAlertLogs}
              className="py-1 border-b-2 border-transparent hover:text-slate-900 hover:border-slate-300 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              Alert Log
            </button>
            <button
              type="button"
              onClick={handleOpenParms}
              className="py-1 border-b-2 border-transparent hover:text-slate-900 hover:border-slate-300 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              parms.ini
            </button>
            <button
              type="button"
              onClick={handleOpenDocs}
              className="py-1 border-b-2 border-transparent hover:text-slate-900 hover:border-slate-300 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              Docs
            </button>
            <button
              type="button"
              onClick={fetchAll}
              className="py-1 border-b-2 border-transparent hover:text-slate-900 hover:border-slate-300 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              Refresh
            </button>
          </nav>

          <div className="flex items-center gap-4 shrink-0">
            <span className="hidden lg:inline-block text-xs font-mono text-slate-600 tabular-nums whitespace-nowrap">
              {liveDateTime}
            </span>
            <button
              type="button"
              onClick={() => openAddSensor()}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              Add Sensor
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-[1380px] w-full mx-auto px-6 py-6 space-y-6">
        {toast && (
          <div
            className={`px-4 py-2.5 rounded-md border text-xs font-medium ${
              toast.kind === 'ok'
                ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                : 'bg-rose-50 border-rose-200 text-rose-900'
            }`}
          >
            {toast.text}
          </div>
        )}

        {/* Workspace Toolbar & Runtime Metadata */}
        <section className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-slate-200">
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <span>
              Version:{' '}
              <strong className="font-mono text-slate-900">
                {state?.app_version ? `v${state.app_version}` : '--'}
              </strong>
            </span>
            <span aria-hidden="true">·</span>
            <span>
              Now:{' '}
              <strong className="font-mono text-slate-900 tabular-nums">{liveDateTime}</strong>
            </span>
            <span aria-hidden="true">·</span>
            <span>MQTT: <strong className="font-mono text-slate-900">{state?.topic_prefix || 'tumi'}/+/moisture</strong></span>
            <span aria-hidden="true">·</span>
            <span>Broker: <strong className="font-mono text-slate-900">{state ? `${state.mqtt_host}:${state.mqtt_port}` : '--'}</strong></span>
            <span aria-hidden="true">·</span>
            <span>TZ: <strong className="font-mono text-slate-900">{state?.timezone || '--'}</strong></span>
            <span aria-hidden="true">·</span>
            <span>
              Parms:{' '}
              <strong className={`font-mono ${state?.parms_status?.restart_required ? 'text-amber-700' : 'text-emerald-700'}`}>
                {state?.parms_status?.restart_required ? 'Restart Required' : 'In Sync'}
              </strong>
            </span>
            <span aria-hidden="true">·</span>
            <span>
              SMS:{' '}
              <strong
                className={`font-mono ${
                  !state?.sms_alerts?.enabled
                    ? 'text-slate-500'
                    : state?.sms_alerts?.in_send_window === false
                    ? 'text-amber-700'
                    : 'text-emerald-700'
                }`}
              >
                {state?.sms_alerts?.enabled
                  ? `Active (${state.sms_alerts.recipient_count} num${
                      state.sms_alerts.in_send_window === false ? ' · Quiet' : ''
                    })`
                  : `Off (${state?.sms_alerts?.recipient_count ?? 0} num)`}
              </strong>
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {state?.parms_status?.restart_required && (
              <button
                type="button"
                onClick={handleRestartEngine}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-amber-900 bg-amber-100 border border-amber-300 rounded-md hover:bg-amber-200 cursor-pointer whitespace-nowrap"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Apply Restart
              </button>
            )}
            <button
              type="button"
              onClick={handleOpenSmsAlerts}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-slate-700 bg-white border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer whitespace-nowrap"
            >
              <MessageSquare className="w-3.5 h-3.5" />
              Text Alerts
            </button>
            <button
              type="button"
              onClick={handleOpenAlertLogs}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-slate-700 bg-white border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer whitespace-nowrap"
            >
              <ScrollText className="w-3.5 h-3.5" />
              Alert Log{state?.db_stats?.alert_logs_count ? ` (${state.db_stats.alert_logs_count})` : ''}
            </button>
            <button
              type="button"
              onClick={handleSimulateTick}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-slate-700 bg-white border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer whitespace-nowrap"
            >
              <Activity className="w-3.5 h-3.5" />
              Test Reading
            </button>
          </div>
        </section>

        {/* Full-Width 4-Column KPI Strip */}
        <section className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-white border border-slate-200 rounded-lg p-4">
            <div className="text-xs text-slate-500">Active Yard Nodes</div>
            <div className="mt-1 text-2xl font-semibold text-slate-900 font-mono tabular-nums">
              {kpis.activeCount} / {kpis.totalCount}
            </div>
            <div className="mt-1 text-xs text-slate-500 tabular-nums">
              {state?.db_stats?.readings_count ?? 0} stored readings · {state?.db_stats?.db_size_kb ?? 0} KB
            </div>
          </div>

          <div className="bg-white border border-slate-200 rounded-lg p-4">
            <div className="text-xs text-slate-500">Dry / Fault Alerts</div>
            <div className={`mt-1 text-2xl font-semibold font-mono tabular-nums ${kpis.dryOrFault > 0 ? 'text-rose-700' : 'text-emerald-700'}`}>
              {kpis.dryOrFault}
            </div>
            <div className="mt-1 text-xs text-slate-500">Threshold &lt; node dry_alert_pct or &lt; 0.40V</div>
          </div>

          <div className="bg-white border border-slate-200 rounded-lg p-4">
            <div className="text-xs text-slate-500">Stale Watchdog</div>
            <div className={`mt-1 text-2xl font-semibold font-mono tabular-nums ${kpis.stale > 0 ? 'text-amber-700' : 'text-slate-900'}`}>
              {kpis.stale}
            </div>
            <div className="mt-1 text-xs text-slate-500">Missed wake window ({kpis.unreg} unregistered)</div>
          </div>

          <div className="bg-white border border-slate-200 rounded-lg p-4">
            <div className="text-xs text-slate-500">Async Worker Health</div>
            <div className="mt-1 text-2xl font-semibold text-slate-900 font-mono tabular-nums">
              {Object.values(state?.workers || {}).filter((w) => w.connected).length} / {Object.keys(state?.workers || {}).length || 6}
            </div>
            <div className="mt-1 text-xs text-slate-500 font-mono tabular-nums">
              Pool: {state?.last_analytics_duration_ms !== null && state?.last_analytics_duration_ms !== undefined ? `${state.last_analytics_duration_ms}ms` : '--'}
            </div>
          </div>
        </section>

        {/* Unregistered MQTT Auto-Discovery Banner */}
        {(state?.unregistered?.length || 0) > 0 && (
          <section className="bg-cyan-50/70 border border-cyan-200 rounded-lg p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  Unregistered MQTT Nodes Detected ({state?.unregistered.length})
                </h2>
                <p className="text-xs text-slate-600">
                  Nodes publishing valid payloads to <span className="font-mono">{state?.topic_prefix}/+/moisture</span> can be added with 1 click.
                </p>
              </div>
            </div>
            <div className="divide-y divide-cyan-200/70 bg-white border border-cyan-200 rounded-md">
              {state?.unregistered.map((u) => (
                <div key={u.device_id} className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-4 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <strong className="font-mono text-slate-900">{u.device_id}</strong>
                    <span aria-hidden="true">·</span>
                    <span className="text-slate-600">{u.chip || 'ESP32'}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono tabular-nums">{u.last_voltage !== null ? `${u.last_voltage.toFixed(3)} V` : '--'}</span>
                    <span aria-hidden="true">·</span>
                    <span className="inline-flex items-center gap-1.5 font-mono tabular-nums">
                      {u.last_rssi_dbm !== null ? `${u.last_rssi_dbm} dBm (${formatClock(u.last_seen_ts, state?.timezone, true)})` : '--'}
                      <RssiStrengthBadge rssiDbm={u.last_rssi_dbm} />
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="text-slate-500">{u.message_count} msgs</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => openAddSensor({ device_id: u.device_id, friendly_name: u.device_id, chip: u.chip || 'XIAO ESP32-S3' })}
                    className="px-3 py-1.5 text-xs font-medium text-white bg-cyan-700 rounded hover:bg-cyan-800 cursor-pointer whitespace-nowrap"
                  >
                    Register Sensor
                  </button>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Historical Multi-Sensor Interactive Chart */}
        <section className="bg-white border border-slate-200 rounded-lg p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Multi-Sensor Historical Timeline
              </h2>
              <p className="text-xs text-slate-500">
                Drag to zoom (or pan when zoomed) · Scroll wheel zooms down to 1m · Double-click resets.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <div className="flex items-center gap-0.5 p-1 bg-slate-100 rounded-md text-xs">
                <button
                  type="button"
                  title="Pan earlier"
                  disabled={!chartModel.isZoomed || chartModel.minTs <= chartModel.outerMinTs + 1}
                  onClick={() => panChartByFraction(chartModel, setMoistureZoom, -0.35)}
                  className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-35 cursor-pointer"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  title="Zoom out"
                  disabled={!chartModel.isZoomed}
                  onClick={() => zoomChartByFactor(chartModel, setMoistureZoom, 1.5, 0.5)}
                  className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-35 cursor-pointer"
                >
                  <ZoomOut className="w-3.5 h-3.5" />
                </button>
                <span className="px-1.5 font-mono text-[11px] text-slate-700 tabular-nums whitespace-nowrap">
                  {chartModel.isZoomed ? `Zoom ${formatZoomSpan(chartModel.tsSpan)}` : `${hours < 48 ? `${hours}h` : `${Math.round(hours / 24)}d`}`}
                </span>
                <button
                  type="button"
                  title="Zoom in (1m min)"
                  disabled={chartModel.tsSpan <= MIN_ZOOM_SPAN_SECONDS + 1}
                  onClick={() => zoomChartByFactor(chartModel, setMoistureZoom, 0.6, 0.75)}
                  className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-35 cursor-pointer"
                >
                  <ZoomIn className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  title="Pan later"
                  disabled={!chartModel.isZoomed || chartModel.maxTs >= chartModel.outerMaxTs - 1}
                  onClick={() => panChartByFraction(chartModel, setMoistureZoom, 0.35)}
                  className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-35 cursor-pointer"
                >
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
                {chartModel.isZoomed && (
                  <button
                    type="button"
                    onClick={() => setMoistureZoom(null)}
                    className="ml-0.5 px-2 py-0.5 text-[11px] font-medium bg-white text-cyan-800 rounded shadow-xs hover:bg-slate-50 cursor-pointer whitespace-nowrap"
                  >
                    Reset
                  </button>
                )}
              </div>

              <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                {[6, 24, 168, 720].map((h) => (
                  <button
                    key={h}
                    type="button"
                    onClick={() => {
                      setMoistureZoom(null);
                      setHours(h);
                    }}
                    className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                      hours === h ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    {h < 48 ? `${h}h` : `${Math.round(h / 24)}d`}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                <button
                  type="button"
                  onClick={() => setMetric('moisture_pct')}
                  className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                    metric === 'moisture_pct' ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Moisture %
                </button>
                <button
                  type="button"
                  onClick={() => setMetric('voltage')}
                  className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                    metric === 'voltage' ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Voltage (V)
                </button>
              </div>
            </div>
          </div>

          {!chartModel.hasData && !chartModel.isZoomed ? (
            <div className="h-[240px] flex flex-col items-center justify-center border border-dashed border-slate-200 rounded-md text-center px-6">
              <p className="text-sm font-medium text-slate-700">No time-series readings in this window</p>
              <p className="text-xs text-slate-500 mt-1">
                Register an ESP32 node publishing to {state?.topic_prefix || 'tumi'}/+/moisture or click Test Reading above.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="overflow-x-auto">
                <svg
                  ref={moistureSvgRef}
                  viewBox={`0 0 ${chartModel.width} ${chartModel.height}`}
                  className={`w-full h-[280px] select-none ${
                    moistureDrag?.mode === 'pan'
                      ? 'cursor-grabbing'
                      : chartModel.isZoomed
                      ? 'cursor-grab'
                      : 'cursor-crosshair'
                  }`}
                  onDoubleClick={() => setMoistureZoom(null)}
                  onMouseDown={(e) => {
                    if (e.button !== 0) return;
                    const rect = e.currentTarget.getBoundingClientRect();
                    const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * chartModel.width;
                    const clampedX = Math.max(chartModel.padL, Math.min(chartModel.padL + chartModel.plotW, relX));
                    const ts = chartModel.minTs + ((clampedX - chartModel.padL) / chartModel.plotW) * chartModel.tsSpan;
                    const mode = e.shiftKey || !chartModel.isZoomed ? 'select' : 'pan';
                    setMoistureDrag({
                      mode,
                      anchorClientX: e.clientX,
                      anchorTs: ts,
                      currentTs: ts,
                      origStart: chartModel.minTs,
                      origEnd: chartModel.maxTs,
                    });
                  }}
                  onMouseLeave={() => {
                    setHoverIdx(null);
                    setMoistureDrag(null);
                  }}
                  onMouseUp={() => {
                    if (moistureDrag?.mode === 'select') {
                      const diff = Math.abs(moistureDrag.currentTs - moistureDrag.anchorTs);
                      if (diff >= 10) {
                        setMoistureZoom(
                          clampZoomRange(
                            moistureDrag.anchorTs,
                            moistureDrag.currentTs,
                            chartModel.outerMinTs,
                            chartModel.outerMaxTs
                          )
                        );
                      }
                    }
                    setMoistureDrag(null);
                  }}
                  onMouseMove={(e) => {
                    const rect = e.currentTarget.getBoundingClientRect();
                    const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * chartModel.width;
                    if (moistureDrag) {
                      if (moistureDrag.mode === 'select') {
                        const clampedX = Math.max(chartModel.padL, Math.min(chartModel.padL + chartModel.plotW, relX));
                        const ts = chartModel.minTs + ((clampedX - chartModel.padL) / chartModel.plotW) * chartModel.tsSpan;
                        setMoistureDrag((prev) => (prev ? { ...prev, currentTs: ts } : null));
                      } else {
                        const plotScreenW = (chartModel.plotW / chartModel.width) * Math.max(1, rect.width);
                        const deltaPx = e.clientX - moistureDrag.anchorClientX;
                        const deltaTs = (deltaPx / Math.max(1, plotScreenW)) * (moistureDrag.origEnd - moistureDrag.origStart);
                        setMoistureZoom(
                          clampZoomRange(
                            moistureDrag.origStart - deltaTs,
                            moistureDrag.origEnd - deltaTs,
                            chartModel.outerMinTs,
                            chartModel.outerMaxTs
                          )
                        );
                      }
                      return;
                    }
                    if (!chartModel.uniqueSortedTs.length) return;
                    const targetTs =
                      chartModel.minTs +
                      ((relX - chartModel.padL) / chartModel.plotW) * chartModel.tsSpan;
                    let bestIdx = 0;
                    let bestDiff = Infinity;
                    chartModel.uniqueSortedTs.forEach((t, i) => {
                      const d = Math.abs(t - targetTs);
                      if (d < bestDiff) {
                        bestDiff = d;
                        bestIdx = i;
                      }
                    });
                    setHoverIdx(bestIdx);
                  }}
                >
                  <defs>
                    <clipPath id="moisture-plot-clip">
                      <rect
                        x={chartModel.padL}
                        y={chartModel.padT - 6}
                        width={chartModel.plotW}
                        height={chartModel.plotH + 12}
                      />
                    </clipPath>
                  </defs>

                  {/* Moisture threshold bands */}
                  {metric === 'moisture_pct' && (
                    <>
                      <rect
                        x={chartModel.padL}
                        y={chartModel.toY(28)}
                        width={chartModel.plotW}
                        height={chartModel.toY(0) - chartModel.toY(28)}
                        fill="#fef2f2"
                      />
                      <rect
                        x={chartModel.padL}
                        y={chartModel.toY(100)}
                        width={chartModel.plotW}
                        height={chartModel.toY(65) - chartModel.toY(100)}
                        fill="#ecfeff"
                      />
                    </>
                  )}

                  {/* Horizontal gridlines */}
                  {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
                    const val = chartModel.yMin + frac * (chartModel.yMax - chartModel.yMin);
                    const y = chartModel.toY(val);
                    return (
                      <g key={frac}>
                        <line
                          x1={chartModel.padL}
                          x2={chartModel.width - chartModel.padR}
                          y1={y}
                          y2={y}
                          stroke="#e2e8f0"
                          strokeDasharray="3 3"
                        />
                        <text
                          x={chartModel.padL - 8}
                          y={y + 4}
                          textAnchor="end"
                          className="fill-slate-500 text-[10px] font-mono"
                        >
                          {metric === 'moisture_pct' ? `${Math.round(val)}%` : `${val.toFixed(1)}V`}
                        </text>
                      </g>
                    );
                  })}

                  {/* Lines clipped cleanly to plot bounds */}
                  <g clipPath="url(#moisture-plot-clip)">
                    {chartModel.seriesList.map(({ sensor, style, points }) => {
                      const pathData = points
                        .map((p, idx) => {
                          const val = metric === 'moisture_pct' ? p.moisture_pct! : p.voltage!;
                          return `${idx === 0 ? 'M' : 'L'} ${chartModel.toX(p.ts).toFixed(1)} ${chartModel.toY(val).toFixed(1)}`;
                        })
                        .join(' ');
                      const lastPt = points[points.length - 1];
                      const lastVal = lastPt ? (metric === 'moisture_pct' ? lastPt.moisture_pct! : lastPt.voltage!) : null;
                      return (
                        <g key={sensor.device_id}>
                          <path
                            d={pathData}
                            fill="none"
                            stroke={style.color}
                            strokeWidth="2.25"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            strokeDasharray={style.dashArray}
                          />
                          {lastPt && lastVal !== null && (
                            <circle
                              cx={chartModel.toX(lastPt.ts)}
                              cy={chartModel.toY(lastVal)}
                              r="3"
                              fill={style.color}
                              stroke="#ffffff"
                              strokeWidth="1.2"
                            />
                          )}
                        </g>
                      );
                    })}
                  </g>

                  {/* Drag-to-zoom selection highlight */}
                  {moistureDrag?.mode === 'select' && (() => {
                    const x1 = chartModel.toX(Math.min(moistureDrag.anchorTs, moistureDrag.currentTs));
                    const x2 = chartModel.toX(Math.max(moistureDrag.anchorTs, moistureDrag.currentTs));
                    return (
                      <rect
                        x={x1}
                        y={chartModel.padT}
                        width={Math.max(2, x2 - x1)}
                        height={chartModel.plotH}
                        fill="#0891b2"
                        fillOpacity="0.14"
                        stroke="#0891b2"
                        strokeWidth="1"
                        strokeDasharray="3 3"
                      />
                    );
                  })()}

                  {/* Hover crosshair */}
                  {hoverTs !== null && !moistureDrag && (
                    <line
                      x1={chartModel.toX(hoverTs)}
                      x2={chartModel.toX(hoverTs)}
                      y1={chartModel.padT}
                      y2={chartModel.height - chartModel.padB}
                      stroke="#64748b"
                      strokeDasharray="4 4"
                    />
                  )}

                  {/* X-axis start/mid/end timestamps */}
                  <text x={chartModel.padL} y={chartModel.height - 8} className="fill-slate-500 text-[10px] font-mono">
                    {formatClock(chartModel.minTs, state?.timezone, chartModel.tsSpan <= 900)}
                  </text>
                  <text
                    x={chartModel.padL + chartModel.plotW / 2}
                    y={chartModel.height - 8}
                    textAnchor="middle"
                    className="fill-slate-400 text-[10px] font-mono"
                  >
                    {formatClock((chartModel.minTs + chartModel.maxTs) / 2, state?.timezone, chartModel.tsSpan <= 900)}
                  </text>
                  <text
                    x={chartModel.width - chartModel.padR}
                    y={chartModel.height - 8}
                    textAnchor="end"
                    className="fill-slate-500 text-[10px] font-mono"
                  >
                    {formatClock(chartModel.maxTs, state?.timezone, chartModel.tsSpan <= 900)}
                  </text>
                </svg>
              </div>

              {/* Interactive Series Legend & Hover Inspect */}
              <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  {(state?.sensors || []).map((s, idx) => {
                    const hidden = !!hiddenNodes[s.device_id];
                    const style = sensorStyleMap[s.device_id] || SERIES_STYLES[idx % SERIES_STYLES.length];
                    return (
                      <button
                        key={s.device_id}
                        type="button"
                        onClick={() => setHiddenNodes((prev) => ({ ...prev, [s.device_id]: !prev[s.device_id] }))}
                        className={`inline-flex items-center gap-2 px-2.5 py-1 rounded border text-xs cursor-pointer transition-opacity ${
                          hidden ? 'opacity-45 bg-slate-50 border-slate-200' : 'bg-white border-slate-300'
                        }`}
                      >
                        <SeriesSwatch style={style} />
                        <span className="font-medium text-slate-800">{s.friendly_name}</span>
                      </button>
                    );
                  })}
                </div>
                {hoverTs !== null && (
                  <span className="font-mono text-slate-600 tabular-nums">
                    Cursor: {formatClock(hoverTs, state?.timezone, chartModel.tsSpan <= 3600)}
                  </span>
                )}
              </div>
            </div>
          )}
        </section>

        {/* Separate Battery Power Remaining (%) Chart */}
        <section className="bg-white border border-slate-200 rounded-lg p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Battery Power Remaining (%)
              </h2>
              <p className="text-xs text-slate-500">
                Tracks LiPo % remaining &amp; cell voltage published to <span className="font-mono">{state?.topic_prefix || 'tumi'}/+/battery</span> · Drag or scroll to zoom (1m min).
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <div className="flex items-center gap-0.5 p-1 bg-slate-100 rounded-md text-xs">
                <button
                  type="button"
                  title="Pan earlier"
                  disabled={!batteryChartModel.isZoomed || batteryChartModel.minTs <= batteryChartModel.outerMinTs + 1}
                  onClick={() => panChartByFraction(batteryChartModel, setBatteryZoom, -0.35)}
                  className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-35 cursor-pointer"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  title="Zoom out"
                  disabled={!batteryChartModel.isZoomed}
                  onClick={() => zoomChartByFactor(batteryChartModel, setBatteryZoom, 1.5, 0.5)}
                  className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-35 cursor-pointer"
                >
                  <ZoomOut className="w-3.5 h-3.5" />
                </button>
                <span className="px-1.5 font-mono text-[11px] text-slate-700 tabular-nums whitespace-nowrap">
                  {batteryChartModel.isZoomed ? `Zoom ${formatZoomSpan(batteryChartModel.tsSpan)}` : `${batteryHours < 48 ? `${batteryHours}h` : `${Math.round(batteryHours / 24)}d`}`}
                </span>
                <button
                  type="button"
                  title="Zoom in (1m min)"
                  disabled={batteryChartModel.tsSpan <= MIN_ZOOM_SPAN_SECONDS + 1}
                  onClick={() => zoomChartByFactor(batteryChartModel, setBatteryZoom, 0.6, 0.75)}
                  className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-35 cursor-pointer"
                >
                  <ZoomIn className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  title="Pan later"
                  disabled={!batteryChartModel.isZoomed || batteryChartModel.maxTs >= batteryChartModel.outerMaxTs - 1}
                  onClick={() => panChartByFraction(batteryChartModel, setBatteryZoom, 0.35)}
                  className="p-1 text-slate-600 hover:text-slate-900 disabled:opacity-35 cursor-pointer"
                >
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
                {batteryChartModel.isZoomed && (
                  <button
                    type="button"
                    onClick={() => setBatteryZoom(null)}
                    className="ml-0.5 px-2 py-0.5 text-[11px] font-medium bg-white text-cyan-800 rounded shadow-xs hover:bg-slate-50 cursor-pointer whitespace-nowrap"
                  >
                    Reset
                  </button>
                )}
              </div>

              <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                {[6, 24, 168, 720].map((h) => (
                  <button
                    key={h}
                    type="button"
                    onClick={() => {
                      setBatteryZoom(null);
                      setBatteryHours(h);
                    }}
                    className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                      batteryHours === h ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    {h < 48 ? `${h}h` : `${Math.round(h / 24)}d`}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                <button
                  type="button"
                  onClick={() => setBatteryMetric('battery_pct')}
                  className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                    batteryMetric === 'battery_pct' ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Battery %
                </button>
                <button
                  type="button"
                  onClick={() => setBatteryMetric('battery_v')}
                  className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                    batteryMetric === 'battery_v' ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Voltage (V)
                </button>
              </div>
            </div>
          </div>

          {!batteryChartModel.hasData && !batteryChartModel.isZoomed ? (
            <div className="h-[200px] flex flex-col items-center justify-center border border-dashed border-slate-200 rounded-md text-center px-6">
              <p className="text-sm font-medium text-slate-700">No battery telemetry recorded in this window</p>
              <p className="text-xs text-slate-500 mt-1">
                Publish <span className="font-mono">battery_pct</span> / <span className="font-mono">battery_v</span> to{' '}
                <span className="font-mono">{state?.topic_prefix || 'tumi'}/+/battery</span> (or include in moisture JSON) or click Test Reading above.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="overflow-x-auto">
                <svg
                  ref={batterySvgRef}
                  viewBox={`0 0 ${batteryChartModel.width} ${batteryChartModel.height}`}
                  className={`w-full h-[250px] select-none ${
                    batteryDrag?.mode === 'pan'
                      ? 'cursor-grabbing'
                      : batteryChartModel.isZoomed
                      ? 'cursor-grab'
                      : 'cursor-crosshair'
                  }`}
                  onDoubleClick={() => setBatteryZoom(null)}
                  onMouseDown={(e) => {
                    if (e.button !== 0) return;
                    const rect = e.currentTarget.getBoundingClientRect();
                    const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * batteryChartModel.width;
                    const clampedX = Math.max(batteryChartModel.padL, Math.min(batteryChartModel.padL + batteryChartModel.plotW, relX));
                    const ts = batteryChartModel.minTs + ((clampedX - batteryChartModel.padL) / batteryChartModel.plotW) * batteryChartModel.tsSpan;
                    const mode = e.shiftKey || !batteryChartModel.isZoomed ? 'select' : 'pan';
                    setBatteryDrag({
                      mode,
                      anchorClientX: e.clientX,
                      anchorTs: ts,
                      currentTs: ts,
                      origStart: batteryChartModel.minTs,
                      origEnd: batteryChartModel.maxTs,
                    });
                  }}
                  onMouseLeave={() => {
                    setBatteryHoverIdx(null);
                    setBatteryDrag(null);
                  }}
                  onMouseUp={() => {
                    if (batteryDrag?.mode === 'select') {
                      const diff = Math.abs(batteryDrag.currentTs - batteryDrag.anchorTs);
                      if (diff >= 10) {
                        setBatteryZoom(
                          clampZoomRange(
                            batteryDrag.anchorTs,
                            batteryDrag.currentTs,
                            batteryChartModel.outerMinTs,
                            batteryChartModel.outerMaxTs
                          )
                        );
                      }
                    }
                    setBatteryDrag(null);
                  }}
                  onMouseMove={(e) => {
                    const rect = e.currentTarget.getBoundingClientRect();
                    const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * batteryChartModel.width;
                    if (batteryDrag) {
                      if (batteryDrag.mode === 'select') {
                        const clampedX = Math.max(batteryChartModel.padL, Math.min(batteryChartModel.padL + batteryChartModel.plotW, relX));
                        const ts = batteryChartModel.minTs + ((clampedX - batteryChartModel.padL) / batteryChartModel.plotW) * batteryChartModel.tsSpan;
                        setBatteryDrag((prev) => (prev ? { ...prev, currentTs: ts } : null));
                      } else {
                        const plotScreenW = (batteryChartModel.plotW / batteryChartModel.width) * Math.max(1, rect.width);
                        const deltaPx = e.clientX - batteryDrag.anchorClientX;
                        const deltaTs = (deltaPx / Math.max(1, plotScreenW)) * (batteryDrag.origEnd - batteryDrag.origStart);
                        setBatteryZoom(
                          clampZoomRange(
                            batteryDrag.origStart - deltaTs,
                            batteryDrag.origEnd - deltaTs,
                            batteryChartModel.outerMinTs,
                            batteryChartModel.outerMaxTs
                          )
                        );
                      }
                      return;
                    }
                    if (!batteryChartModel.uniqueSortedTs.length) return;
                    const targetTs =
                      batteryChartModel.minTs +
                      ((relX - batteryChartModel.padL) / batteryChartModel.plotW) * batteryChartModel.tsSpan;
                    let bestIdx = 0;
                    let bestDiff = Infinity;
                    batteryChartModel.uniqueSortedTs.forEach((t, i) => {
                      const d = Math.abs(t - targetTs);
                      if (d < bestDiff) {
                        bestDiff = d;
                        bestIdx = i;
                      }
                    });
                    setBatteryHoverIdx(bestIdx);
                  }}
                >
                  <defs>
                    <clipPath id="battery-plot-clip">
                      <rect
                        x={batteryChartModel.padL}
                        y={batteryChartModel.padT - 6}
                        width={batteryChartModel.plotW}
                        height={batteryChartModel.plotH + 12}
                      />
                    </clipPath>
                  </defs>

                  {batteryMetric === 'battery_pct' && (
                    <>
                      <rect
                        x={batteryChartModel.padL}
                        y={batteryChartModel.toY(20)}
                        width={batteryChartModel.plotW}
                        height={batteryChartModel.toY(0) - batteryChartModel.toY(20)}
                        fill="#fef2f2"
                      />
                      <rect
                        x={batteryChartModel.padL}
                        y={batteryChartModel.toY(100)}
                        width={batteryChartModel.plotW}
                        height={batteryChartModel.toY(80) - batteryChartModel.toY(100)}
                        fill="#ecfeff"
                      />
                    </>
                  )}

                  {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
                    const val = batteryChartModel.yMin + frac * (batteryChartModel.yMax - batteryChartModel.yMin);
                    const y = batteryChartModel.toY(val);
                    return (
                      <g key={frac}>
                        <line
                          x1={batteryChartModel.padL}
                          x2={batteryChartModel.width - batteryChartModel.padR}
                          y1={y}
                          y2={y}
                          stroke="#e2e8f0"
                          strokeDasharray="3 3"
                        />
                        <text
                          x={batteryChartModel.padL - 8}
                          y={y + 4}
                          textAnchor="end"
                          className="fill-slate-500 text-[10px] font-mono"
                        >
                          {batteryMetric === 'battery_pct' ? `${Math.round(val)}%` : `${val.toFixed(1)}V`}
                        </text>
                      </g>
                    );
                  })}

                  <g clipPath="url(#battery-plot-clip)">
                    {batteryChartModel.seriesList.map(({ sensor, style, points }) => {
                      const pathData = points
                        .map((p, idx) => {
                          const val = batteryMetric === 'battery_pct' ? p.battery_pct! : p.battery_v!;
                          return `${idx === 0 ? 'M' : 'L'} ${batteryChartModel.toX(p.ts).toFixed(1)} ${batteryChartModel.toY(val).toFixed(1)}`;
                        })
                        .join(' ');
                      const lastPt = points[points.length - 1];
                      const lastVal = lastPt ? (batteryMetric === 'battery_pct' ? lastPt.battery_pct! : lastPt.battery_v!) : null;
                      return (
                        <g key={sensor.device_id}>
                          <path
                            d={pathData}
                            fill="none"
                            stroke={style.color}
                            strokeWidth="2.25"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            strokeDasharray={style.dashArray}
                          />
                          {lastPt && lastVal !== null && (
                            <circle
                              cx={batteryChartModel.toX(lastPt.ts)}
                              cy={batteryChartModel.toY(lastVal)}
                              r="3"
                              fill={style.color}
                              stroke="#ffffff"
                              strokeWidth="1.2"
                            />
                          )}
                        </g>
                      );
                    })}
                  </g>

                  {batteryDrag?.mode === 'select' && (() => {
                    const x1 = batteryChartModel.toX(Math.min(batteryDrag.anchorTs, batteryDrag.currentTs));
                    const x2 = batteryChartModel.toX(Math.max(batteryDrag.anchorTs, batteryDrag.currentTs));
                    return (
                      <rect
                        x={x1}
                        y={batteryChartModel.padT}
                        width={Math.max(2, x2 - x1)}
                        height={batteryChartModel.plotH}
                        fill="#0891b2"
                        fillOpacity="0.14"
                        stroke="#0891b2"
                        strokeWidth="1"
                        strokeDasharray="3 3"
                      />
                    );
                  })()}

                  {batteryHoverTs !== null && !batteryDrag && (
                    <line
                      x1={batteryChartModel.toX(batteryHoverTs)}
                      x2={batteryChartModel.toX(batteryHoverTs)}
                      y1={batteryChartModel.padT}
                      y2={batteryChartModel.height - batteryChartModel.padB}
                      stroke="#64748b"
                      strokeDasharray="4 4"
                    />
                  )}

                  <text x={batteryChartModel.padL} y={batteryChartModel.height - 8} className="fill-slate-500 text-[10px] font-mono">
                    {formatClock(batteryChartModel.minTs, state?.timezone, batteryChartModel.tsSpan <= 900)}
                  </text>
                  <text
                    x={batteryChartModel.padL + batteryChartModel.plotW / 2}
                    y={batteryChartModel.height - 8}
                    textAnchor="middle"
                    className="fill-slate-400 text-[10px] font-mono"
                  >
                    {formatClock((batteryChartModel.minTs + batteryChartModel.maxTs) / 2, state?.timezone, batteryChartModel.tsSpan <= 900)}
                  </text>
                  <text
                    x={batteryChartModel.width - batteryChartModel.padR}
                    y={batteryChartModel.height - 8}
                    textAnchor="end"
                    className="fill-slate-500 text-[10px] font-mono"
                  >
                    {formatClock(batteryChartModel.maxTs, state?.timezone, batteryChartModel.tsSpan <= 900)}
                  </text>
                </svg>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  {(state?.sensors || []).map((s, idx) => {
                    const hidden = !!hiddenBatteryNodes[s.device_id];
                    const style = sensorStyleMap[s.device_id] || SERIES_STYLES[idx % SERIES_STYLES.length];
                    return (
                      <button
                        key={s.device_id}
                        type="button"
                        onClick={() => setHiddenBatteryNodes((prev) => ({ ...prev, [s.device_id]: !prev[s.device_id] }))}
                        className={`inline-flex items-center gap-2 px-2.5 py-1 rounded border text-xs cursor-pointer transition-opacity ${
                          hidden ? 'opacity-45 bg-slate-50 border-slate-200' : 'bg-white border-slate-300'
                        }`}
                      >
                        <SeriesSwatch style={style} />
                        <span className="font-medium text-slate-800">{s.friendly_name}</span>
                        <span className="font-mono text-slate-500">
                          {s.last_battery_pct !== null && s.last_battery_pct !== undefined
                            ? `${s.last_battery_pct.toFixed(0)}%`
                            : '--'}
                        </span>
                      </button>
                    );
                  })}
                </div>
                {batteryHoverTs !== null && (
                  <span className="font-mono text-slate-600 tabular-nums">
                    Cursor: {formatClock(batteryHoverTs, state?.timezone, batteryChartModel.tsSpan <= 3600)}
                  </span>
                )}
              </div>
            </div>
          )}
        </section>

        {/* Yard Sensor Fleet Table + CRUD */}
        <section className="bg-white border border-slate-200 rounded-lg overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">Yard Sensor Fleet</h2>
              <p className="text-xs text-slate-500">
                Calibrate dry/wet thresholds, sleep cadence, and inspect ProcessPool drying slopes without reflashing nodes.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                {zones.map((z) => (
                  <button
                    key={z}
                    type="button"
                    onClick={() => setZoneFilter(z)}
                    className={`px-2.5 py-1 text-xs rounded transition-colors cursor-pointer whitespace-nowrap ${
                      zoneFilter === z ? 'bg-white text-slate-900 font-medium shadow-xs' : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    {z}
                  </button>
                ))}
              </div>
              <input
                type="search"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="Filter nodes..."
                className="rounded-md border border-slate-300 px-3 py-1.5 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-cyan-600"
              />
            </div>
          </div>

          {loading ? (
            <div className="p-6 text-xs text-slate-500">Loading sensor telemetry...</div>
          ) : filteredSensors.length === 0 ? (
            <div className="p-8 text-center space-y-2">
              <p className="text-sm font-medium text-slate-700">No sensors match the current filter</p>
              <button
                type="button"
                onClick={() => openAddSensor()}
                className="px-3.5 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 cursor-pointer"
              >
                Register First Sensor
              </button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-slate-600">
                    <th className="py-2.5 px-4 font-semibold">Node / Zone</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Moisture</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Voltage</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Battery</th>
                    <th className="py-2.5 px-4 font-semibold">State</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Drying Rate</th>
                    <th className="py-2.5 px-4 font-semibold">Wi-Fi RSSI</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Last Seen</th>
                    <th className="py-2.5 px-4 font-semibold">Last SMS / Cooldown</th>
                    <th className="py-2.5 px-4 font-semibold text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredSensors.map((s) => {
                    const cooldownLeft = s.sms_cooldown_remaining_s ?? 0;
                    const needsReset = cooldownLeft > 0 || s.sms_armed === false;
                    const batPct = s.last_battery_pct;
                    const batTone =
                      batPct === null || batPct === undefined
                        ? 'text-slate-400'
                        : batPct < 20
                        ? 'text-rose-700 font-semibold'
                        : batPct < 35
                        ? 'text-amber-700 font-semibold'
                        : 'text-emerald-700 font-semibold';
                    return (
                      <tr key={s.device_id} className={`hover:bg-slate-50/75 ${!s.active ? 'opacity-55' : ''}`}>
                        <td className="py-2.5 px-4">
                          <div className="font-medium text-slate-900">{s.friendly_name}</div>
                          <div className="text-[11px] text-slate-500 font-mono">
                            {s.device_id} · {s.zone} · {s.chip}
                          </div>
                        </td>
                        <td className="py-2.5 px-4 text-right font-mono tabular-nums font-semibold text-slate-900">
                          {s.last_moisture_pct !== null ? `${s.last_moisture_pct.toFixed(1)}%` : '--'}
                        </td>
                        <td className="py-2.5 px-4 text-right font-mono tabular-nums text-slate-700">
                          {s.last_voltage !== null ? `${s.last_voltage.toFixed(3)} V` : '--'}
                        </td>
                        <td className="py-2.5 px-4 text-right font-mono tabular-nums">
                          <div className={batTone}>
                            {batPct !== null && batPct !== undefined ? `${batPct.toFixed(0)}%` : '--'}
                          </div>
                          {s.last_battery_v !== null && s.last_battery_v !== undefined && (
                            <div className="text-[10px] text-slate-500">{s.last_battery_v.toFixed(2)}V</div>
                          )}
                        </td>
                        <td className={`py-2.5 px-4 uppercase tracking-wide text-[11px] ${levelTextClass(s.last_level, s.is_stale)}`}>
                          {s.is_stale ? 'STALE' : s.last_level || 'WAIT'}
                        </td>
                        <td className="py-2.5 px-4 text-right font-mono tabular-nums text-slate-700">
                          {s.analytics?.drying_rate_pct_per_hr !== null && s.analytics?.drying_rate_pct_per_hr !== undefined
                            ? `${s.analytics.drying_rate_pct_per_hr > 0 ? '+' : ''}${s.analytics.drying_rate_pct_per_hr.toFixed(2)}%/h`
                            : '--'}
                        </td>
                        <td className="py-2.5 px-4 whitespace-nowrap">
                          {(() => {
                            const rssiTs = s.last_rssi_ts || (s.last_rssi_dbm !== null ? s.last_ts : null);
                            const rssiAge =
                              s.last_rssi_age_seconds !== undefined && s.last_rssi_age_seconds !== null
                                ? s.last_rssi_age_seconds
                                : rssiTs
                                ? Math.max(0, Math.floor(nowMs / 1000) - rssiTs)
                                : null;
                            const isChecking = checkingRssiId === s.device_id;
                            const rssiTone =
                              s.last_rssi_dbm === null || s.last_rssi_dbm === undefined
                                ? 'text-slate-400'
                                : getRssiSignalMeta(s.last_rssi_dbm).textClass;
                            return (
                              <div>
                                <div className="flex items-center gap-2">
                                  <span className={`font-mono tabular-nums ${rssiTone}`}>
                                    {s.last_rssi_dbm !== null && s.last_rssi_dbm !== undefined ? `${s.last_rssi_dbm} dBm` : '--'}
                                  </span>
                                  <button
                                    type="button"
                                    disabled={isChecking || !s.active}
                                    onClick={() => handleCheckSensorRssi(s.device_id)}
                                    title="Request current Wi-Fi RSSI from node over MQTT"
                                    className="inline-flex items-center gap-1 px-1.5 py-0.5 text-[10px] font-medium text-cyan-800 bg-cyan-50 border border-cyan-300 rounded hover:bg-cyan-100 disabled:opacity-45 cursor-pointer whitespace-nowrap shrink-0"
                                  >
                                    <RefreshCw className={`w-2.5 h-2.5 ${isChecking ? 'animate-spin' : ''}`} />
                                    {isChecking ? 'Checking...' : 'Check'}
                                  </button>
                                  <RssiStrengthBadge rssiDbm={s.last_rssi_dbm} />
                                </div>
                                <div className="text-[10px] font-mono tabular-nums text-slate-500 mt-0.5">
                                  {rssiTs
                                    ? `${formatClock(rssiTs, state?.timezone, true)} · ${formatRelativeAge(rssiAge)}`
                                    : 'No signal yet'}
                                </div>
                              </div>
                            );
                          })()}
                        </td>
                        <td className="py-2.5 px-4 text-right font-mono tabular-nums text-slate-600">
                          {formatRelativeAge(s.age_seconds)}
                        </td>
                        <td className="py-2.5 px-4 whitespace-nowrap">
                          <div className="font-mono tabular-nums text-slate-700 text-[11px]">
                            {s.last_dry_sms_ts ? formatClock(s.last_dry_sms_ts, state?.timezone) : 'Never'}
                          </div>
                          <div className="flex items-center gap-2 mt-0.5 text-[11px]">
                            <span
                              className={`font-mono tabular-nums ${
                                cooldownLeft > 0
                                  ? 'text-amber-700 font-semibold'
                                  : s.sms_armed === false
                                  ? 'text-slate-600'
                                  : 'text-emerald-700'
                              }`}
                            >
                              {cooldownLeft > 0
                                ? formatCooldownRemaining(cooldownLeft)
                                : s.sms_armed === false
                                ? 'Needs recovery'
                                : 'Ready'}
                            </span>
                            {needsReset && (
                              <button
                                type="button"
                                disabled={resettingCooldownId === s.device_id}
                                onClick={() => handleResetSensorCooldown(s.device_id)}
                                className="px-1.5 py-0.5 text-[10px] font-medium text-amber-800 bg-amber-50 border border-amber-300 rounded hover:bg-amber-100 disabled:opacity-50 cursor-pointer"
                              >
                                {resettingCooldownId === s.device_id ? '...' : 'Reset'}
                              </button>
                            )}
                          </div>
                        </td>
                        <td className="py-2.5 px-4 text-right space-x-2 whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => openAddSensor(s)}
                            className="text-cyan-700 hover:text-cyan-900 font-medium cursor-pointer"
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDeleteSensor(s.device_id)}
                            className="text-rose-600 hover:text-rose-800 font-medium cursor-pointer inline-flex items-center gap-1"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Worker Health Registry Strip */}
        <section className="bg-white border border-slate-200 rounded-lg p-5">
          <h3 className="text-sm font-semibold text-slate-900 mb-3">
            Parallel Async Worker &amp; ProcessPool Telemetry
          </h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
            {Object.entries(state?.workers || {}).map(([name, info]) => (
              <div key={name} className="px-3.5 py-2.5 rounded-md border border-slate-200 bg-slate-50/70 flex items-center justify-between gap-2">
                <div>
                  <div className="font-mono font-semibold text-slate-800">{name}</div>
                  {info.error && <div className="text-[11px] text-rose-700 truncate max-w-[210px]">{info.error}</div>}
                </div>
                <span className={`font-mono font-semibold ${info.connected ? 'text-emerald-700' : 'text-amber-700'}`}>
                  {info.connected ? 'RUNNING' : 'IDLE / ERR'}
                </span>
              </div>
            ))}
          </div>
        </section>
      </main>

      <footer className="border-t border-slate-200 bg-white">
        <div className="max-w-[1380px] mx-auto px-6 py-3 flex flex-wrap items-center justify-between gap-4 text-xs text-slate-500">
          <span>{state?.site_name || 'Yard Soil Monitor'}</span>
          <span className="font-mono">
            {state?.app_version ? `v${state.app_version}` : '--'}
          </span>
        </div>
      </footer>

      {/* Add / Edit Sensor Modal */}
      {sensorModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4">
          <form
            onSubmit={handleSaveSensor}
            className="bg-white border border-slate-200 rounded-lg max-w-lg w-full p-5 space-y-4 shadow-xl"
          >
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <h3 className="text-base font-semibold text-slate-900">Configure Yard Sensor Node</h3>
              <button type="button" onClick={() => setSensorModalOpen(false)} className="text-slate-400 hover:text-slate-700 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block font-medium text-slate-700 mb-1">MQTT device_id</label>
                <input
                  required
                  value={editingSensor.device_id || ''}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, device_id: e.target.value }))}
                  placeholder="moisture2"
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Friendly Plant / Bed Name</label>
                <input
                  required
                  value={editingSensor.friendly_name || ''}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, friendly_name: e.target.value }))}
                  placeholder="Raised Bed Tomato"
                  className="w-full rounded border border-slate-300 px-3 py-1.5"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Yard Zone</label>
                <input
                  value={editingSensor.zone || 'Garden'}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, zone: e.target.value }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Hardware Chip</label>
                <select
                  value={editingSensor.chip || 'XIAO ESP32-S3'}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, chip: e.target.value }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 bg-white"
                >
                  <option value="XIAO ESP32-S3">XIAO ESP32-S3</option>
                  <option value="XIAO ESP32-C3">XIAO ESP32-C3</option>
                </select>
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Dry Calibration (V)</label>
                <input
                  type="number"
                  step="0.01"
                  value={editingSensor.dry_v ?? 2.45}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, dry_v: parseFloat(e.target.value) }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Wet Calibration (V)</label>
                <input
                  type="number"
                  step="0.01"
                  value={editingSensor.wet_v ?? 1.05}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, wet_v: parseFloat(e.target.value) }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Dry Alert (%)</label>
                <input
                  type="number"
                  step="1"
                  value={editingSensor.dry_alert_pct ?? 28}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, dry_alert_pct: parseFloat(e.target.value) }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Deep Sleep (min)</label>
                <input
                  type="number"
                  step="1"
                  value={editingSensor.sleep_minutes ?? 30}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, sleep_minutes: parseInt(e.target.value, 10) }))}
                  className="w-full rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
              </div>
            </div>

            <div className="flex items-center justify-between pt-3 border-t border-slate-200">
              <label className="inline-flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={editingSensor.active ?? true}
                  onChange={(e) => setEditingSensor((p) => ({ ...p, active: e.target.checked }))}
                />
                Sensor Active (Watchdog Enabled)
              </label>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setSensorModalOpen(false)}
                  className="px-3.5 py-1.5 text-xs font-medium text-slate-700 border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 cursor-pointer"
                >
                  Save Node
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {/* Edit parms.ini Modal */}
      {parmsModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-lg max-w-3xl w-full p-5 space-y-4 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <div>
                <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                  <FileCode2 className="w-4 h-4 text-cyan-700" />
                  Edit parms.ini
                </h3>
                <p className="text-xs text-slate-500">
                  {parmsRedactedCount} secret field(s) masked with &lt;REDACTED&gt; and preserved automatically on save.
                </p>
              </div>
              <button type="button" onClick={() => setParmsModalOpen(false)} className="text-slate-400 hover:text-slate-700 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>

            {parmsError && (
              <div className="p-2.5 rounded bg-rose-50 border border-rose-200 text-xs text-rose-800 font-mono">
                {parmsError}
              </div>
            )}

            <textarea
              value={parmsContent}
              onChange={(e) => setParmsContent(e.target.value)}
              rows={16}
              spellCheck={false}
              className="w-full rounded-md border border-slate-300 bg-slate-950 text-slate-100 p-3 font-mono text-xs leading-relaxed"
            />

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-200">
              <button
                type="button"
                onClick={() => setParmsModalOpen(false)}
                className="px-3.5 py-1.5 text-xs font-medium text-slate-700 border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSaveParms}
                className="px-4 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 cursor-pointer"
              >
                Validate &amp; Save
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Docs Modal */}
      {docsModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-lg max-w-3xl w-full p-5 space-y-4 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-cyan-700" />
                Yard Soil Monitor Documentation
              </h3>
              <button type="button" onClick={() => setDocsModalOpen(false)} className="text-slate-400 hover:text-slate-700 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <pre className="max-h-[420px] overflow-auto bg-slate-50 border border-slate-200 rounded p-4 text-xs font-mono whitespace-pre-wrap text-slate-800">
              {docsContent}
            </pre>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setDocsModalOpen(false)}
                className="px-4 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md cursor-pointer"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Friendly Dry-Soil SMS Alerts Modal */}
      {smsModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4">
          <form
            onSubmit={handleSaveSmsAlerts}
            className="bg-white border border-slate-200 rounded-lg max-w-2xl w-full p-5 space-y-4 shadow-xl max-h-[92vh] overflow-y-auto"
          >
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <div>
                <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                  <MessageSquare className="w-4 h-4 text-cyan-700" />
                  Dry-Soil Text Message Alerts ([sms_alerts])
                </h3>
                <p className="text-xs text-slate-500">
                  Saves recipients cleanly into /data/parms.ini [sms_alerts] and takes effect immediately.
                </p>
              </div>
              <button type="button" onClick={() => setSmsModalOpen(false)} className="text-slate-400 hover:text-slate-700 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>

            <label className="flex items-center justify-between p-3 rounded-md border border-slate-200 bg-slate-50 text-xs cursor-pointer">
              <div>
                <div className="font-semibold text-slate-900">Enable Dry-Territory SMS Alerts</div>
                <div className="text-slate-500">Sends a text whenever an active sensor drops to or below its Dry Alert %.</div>
              </div>
              <input
                type="checkbox"
                checked={smsDraft.enabled}
                onChange={(e) => setSmsDraft((p) => ({ ...p, enabled: e.target.checked }))}
                className="w-4 h-4"
              />
            </label>

            {/* Phone Numbers Builder */}
            <div className="space-y-2 text-xs">
              <label className="block font-semibold text-slate-800">
                Recipient Phone Numbers ({smsDraft.recipients.length})
              </label>
              <div className="flex gap-2">
                <input
                  value={newPhoneInput}
                  onChange={(e) => setNewPhoneInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      handleAddPhoneNumber();
                    }
                  }}
                  placeholder={smsDraft.provider === 'email_sms' ? '4085551234@vtext.com or you@gmail.com' : '+14085551234'}
                  className="flex-1 rounded border border-slate-300 px-3 py-1.5 font-mono"
                />
                <button
                  type="button"
                  disabled={smsBusy || !newPhoneInput.trim()}
                  onClick={handleAddPhoneNumber}
                  className="px-3.5 py-1.5 font-medium text-white bg-cyan-700 rounded hover:bg-cyan-800 disabled:opacity-50 cursor-pointer whitespace-nowrap"
                >
                  {sendTestOnAdd ? 'Add & Send Test' : 'Add Number'}
                </button>
              </div>
              {smsDraft.provider === 'email_sms' && (
                <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-600">
                  <span>Carrier gateway:</span>
                  {[
                    { domain: 'vtext.com', label: 'Verizon' },
                    { domain: 'txt.att.net', label: 'AT&T' },
                    { domain: 'tmomail.net', label: 'T-Mobile' },
                    { domain: 'msg.fi.google.com', label: 'Google Fi' },
                  ].map((c) => (
                    <button
                      key={c.domain}
                      type="button"
                      onClick={() => handleAppendCarrierGateway(c.domain)}
                      className="px-2 py-0.5 rounded border border-slate-200 bg-slate-50 hover:bg-slate-100 font-mono text-slate-700 cursor-pointer"
                    >
                      @{c.domain} ({c.label})
                    </button>
                  ))}
                  {smsDraft.smtp_username.includes('@') && (
                    <button
                      type="button"
                      onClick={() => setNewPhoneInput(smsDraft.smtp_username.trim())}
                      className="px-2 py-0.5 rounded border border-cyan-200 bg-cyan-50 hover:bg-cyan-100 font-mono text-cyan-800 cursor-pointer"
                    >
                      Use {smsDraft.smtp_username.trim()}
                    </button>
                  )}
                </div>
              )}
              <label className="inline-flex items-center gap-2 text-slate-600 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={sendTestOnAdd}
                  onChange={(e) => setSendTestOnAdd(e.target.checked)}
                />
                <span>Automatically save and send a test text to the new number when added</span>
              </label>
              {smsDraft.recipients.length === 0 ? (
                <div className="p-2.5 rounded border border-dashed border-slate-200 text-slate-500">
                  No phone numbers added yet. Enter a number above and click {sendTestOnAdd ? 'Add & Send Test' : 'Add Number'}.
                </div>
              ) : (
                <div className="divide-y divide-slate-100 border border-slate-200 rounded-md">
                  {smsDraft.recipients.map((num) => (
                    <div key={num} className="px-3 py-2 flex items-center justify-between gap-2 bg-white">
                      <span className="font-mono text-slate-900">{num}</span>
                      <div className="flex items-center gap-3">
                        <button
                          type="button"
                          disabled={smsBusy}
                          onClick={() => handleSendTestSms([num])}
                          className="text-cyan-700 hover:text-cyan-900 font-medium disabled:opacity-50 cursor-pointer"
                        >
                          Send Test
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setSmsDraft((p) => ({
                              ...p,
                              recipients: p.recipients.filter((x) => x !== num),
                            }))
                          }
                          className="text-rose-600 hover:text-rose-800 inline-flex items-center gap-1 cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                          Remove
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Provider Tabs */}
            <div className="space-y-3 text-xs">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <span className="font-semibold text-slate-800">SMS Delivery Provider</span>
                <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                  {(
                    [
                      { id: 'twilio', label: 'Twilio SMS API' },
                      { id: 'email_sms', label: 'Email-to-SMS (SMTP)' },
                      { id: 'webhook', label: 'Webhook' },
                    ] as const
                  ).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setSmsDraft((p) => ({ ...p, provider: opt.id }))}
                      className={`px-2.5 py-1 rounded cursor-pointer transition-colors ${
                        smsDraft.provider === opt.id ? 'bg-white font-medium text-slate-900 shadow-xs' : 'text-slate-600'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {smsDraft.provider === 'twilio' && (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 p-3 rounded border border-slate-200 bg-slate-50/70">
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">Account SID</label>
                    <input
                      value={smsDraft.twilio_account_sid}
                      onChange={(e) => setSmsDraft((p) => ({ ...p, twilio_account_sid: e.target.value }))}
                      placeholder="ACxxxxxxxx..."
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">Auth Token</label>
                    <input
                      type="password"
                      value={smsDraft.twilio_auth_token}
                      onChange={(e) => setSmsDraft((p) => ({ ...p, twilio_auth_token: e.target.value }))}
                      placeholder="<REDACTED>"
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">From Number</label>
                    <input
                      value={smsDraft.twilio_from_number}
                      onChange={(e) => setSmsDraft((p) => ({ ...p, twilio_from_number: e.target.value }))}
                      placeholder="+14085550000"
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                    />
                  </div>
                </div>
              )}

              {smsDraft.provider === 'email_sms' && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3 rounded border border-slate-200 bg-slate-50/70">
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">SMTP Host</label>
                    <input
                      value={smsDraft.smtp_host}
                      onChange={(e) => setSmsDraft((p) => ({ ...p, smtp_host: e.target.value }))}
                      placeholder="smtp.gmail.com"
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">SMTP Port</label>
                    <input
                      type="number"
                      value={smsDraft.smtp_port}
                      onChange={(e) => setSmsDraft((p) => ({ ...p, smtp_port: parseInt(e.target.value, 10) || 587 }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">SMTP Username / Email</label>
                    <input
                      value={smsDraft.smtp_username}
                      onChange={(e) => setSmsDraft((p) => ({ ...p, smtp_username: e.target.value }))}
                      placeholder="you@gmail.com"
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">
                      App Password{' '}
                      {smsDraft.smtp_password === '<REDACTED>' && (
                        <span className="font-normal text-slate-500">(saved — overwrite to replace)</span>
                      )}
                    </label>
                    <input
                      type="password"
                      value={smsDraft.smtp_password}
                      onChange={(e) => setSmsDraft((p) => ({ ...p, smtp_password: e.target.value }))}
                      placeholder="16-char Google App Password"
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                    />
                  </div>
                  <div className="sm:col-span-2 text-[11px] text-slate-500">
                    Tries port 587 (STARTTLS) with automatic port 465 (SSL) &amp; IPv4 fallback · Gmail requires 2-Step Verification + a 16-char App Password (myaccount.google.com/apppasswords).
                  </div>
                </div>
              )}

              {smsDraft.provider === 'webhook' && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3 rounded border border-slate-200 bg-slate-50/70">
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">Webhook HTTPS URL</label>
                    <input
                      value={smsDraft.webhook_url}
                      onChange={(e) => setSmsDraft((p) => ({ ...p, webhook_url: e.target.value }))}
                      placeholder="https://textbelt.com/text or HA webhook"
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">Optional Bearer Token</label>
                    <input
                      type="password"
                      value={smsDraft.webhook_token}
                      onChange={(e) => setSmsDraft((p) => ({ ...p, webhook_token: e.target.value }))}
                      placeholder="<REDACTED>"
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                    />
                  </div>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Repeat Cooldown (hours)</label>
                  <input
                    type="number"
                    step="0.5"
                    value={smsDraft.cooldown_hours}
                    onChange={(e) => setSmsDraft((p) => ({ ...p, cooldown_hours: parseFloat(e.target.value) || 12 }))}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Recovery Hysteresis (%)</label>
                  <input
                    type="number"
                    step="1"
                    value={smsDraft.hysteresis_pct}
                    onChange={(e) => setSmsDraft((p) => ({ ...p, hysteresis_pct: parseFloat(e.target.value) || 5 }))}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Alert Log Retention (days)</label>
                  <input
                    type="number"
                    min={1}
                    max={3650}
                    step="1"
                    value={smsDraft.alert_log_retention_days}
                    onChange={(e) =>
                      setSmsDraft((p) => ({
                        ...p,
                        alert_log_retention_days: Math.max(1, Math.min(3650, parseInt(e.target.value, 10) || 90)),
                      }))
                    }
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono"
                  />
                </div>
              </div>

              {/* Allowed Send Window */}
              <div className="p-3 rounded border border-slate-200 bg-slate-50/70 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-slate-800">Allowed Send Window (Quiet Hours)</span>
                  {state?.sms_alerts && state.sms_alerts.in_send_window !== undefined && (
                    <span
                      className={`font-mono text-[11px] font-semibold ${
                        state.sms_alerts.in_send_window ? 'text-emerald-700' : 'text-amber-700'
                      }`}
                    >
                      {state.sms_alerts.in_send_window ? 'Allowed Now' : 'Quiet Hours (paused until window opens)'}
                    </span>
                  )}
                </div>
                {(() => {
                  const [winStart, winEnd] = splitSendWindow(smsDraft.send_window);
                  return (
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                      <div>
                        <label className="block font-medium text-slate-700 mb-1">Start Time</label>
                        <input
                          type="time"
                          value={winStart}
                          onChange={(e) =>
                            setSmsDraft((p) => ({
                              ...p,
                              send_window: `${e.target.value || '09:00'}-${winEnd}`,
                            }))
                          }
                          className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                        />
                      </div>
                      <div>
                        <label className="block font-medium text-slate-700 mb-1">End Time</label>
                        <input
                          type="time"
                          value={winEnd}
                          onChange={(e) =>
                            setSmsDraft((p) => ({
                              ...p,
                              send_window: `${winStart}-${e.target.value || '19:00'}`,
                            }))
                          }
                          className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono bg-white"
                        />
                      </div>
                      <div>
                        <label className="block font-medium text-slate-700 mb-1">Timezone</label>
                        <select
                          value={smsDraft.send_window_timezone}
                          onChange={(e) => setSmsDraft((p) => ({ ...p, send_window_timezone: e.target.value }))}
                          className="w-full rounded border border-slate-300 px-2.5 py-1.5 bg-white"
                        >
                          <option value="America/Los_Angeles">Pacific (PST/PDT)</option>
                          <option value="America/Denver">Mountain (MST/MDT)</option>
                          <option value="America/Chicago">Central (CST/CDT)</option>
                          <option value="America/New_York">Eastern (EST/EDT)</option>
                          <option value="UTC">UTC</option>
                        </select>
                      </div>
                    </div>
                  );
                })()}
                <div className="text-[11px] text-slate-500">
                  Automatic dry-soil texts/emails only send inside this window (default 9:00 AM – 7:00 PM PST). Alerts triggered during quiet hours hold without burning cooldown and send once the window opens. Manual Test buttons always send anytime.
                </div>
              </div>
            </div>

            {/* Per-Sensor Last SMS & Cooldown Controls */}
            <div className="space-y-2 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-slate-800">Sensor Alert Cooldowns</span>
                <span className="text-[11px] font-mono text-slate-500">
                  Last SMS Sent:{' '}
                  <strong className="text-slate-700">
                    {state?.sms_alerts?.last_alert_ts ? formatClock(state.sms_alerts.last_alert_ts, state?.timezone) : 'Never'}
                  </strong>
                </span>
              </div>
              <div className="divide-y divide-slate-100 border border-slate-200 rounded-md max-h-40 overflow-y-auto">
                {(state?.sensors || []).length === 0 ? (
                  <div className="p-2.5 text-slate-500">No sensors registered yet.</div>
                ) : (
                  (state?.sensors || []).map((s) => {
                    const cooldownLeft = s.sms_cooldown_remaining_s ?? 0;
                    const needsReset = cooldownLeft > 0 || s.sms_armed === false;
                    return (
                      <div key={s.device_id} className="px-3 py-2 flex items-center justify-between gap-2 bg-white">
                        <div>
                          <div className="font-medium text-slate-900">
                            {s.friendly_name}{' '}
                            <span className="font-mono text-[11px] text-slate-500">({s.device_id})</span>
                          </div>
                          <div className="text-[11px] text-slate-500 font-mono">
                            Last SMS: {s.last_dry_sms_ts ? formatClock(s.last_dry_sms_ts, state?.timezone) : 'Never'} ·{' '}
                            <span className={cooldownLeft > 0 ? 'text-amber-700 font-semibold' : 'text-emerald-700'}>
                              {cooldownLeft > 0
                                ? formatCooldownRemaining(cooldownLeft)
                                : s.sms_armed === false
                                ? 'Needs hysteresis recovery'
                                : 'Ready'}
                            </span>
                          </div>
                        </div>
                        <button
                          type="button"
                          disabled={!needsReset || resettingCooldownId === s.device_id}
                          onClick={() => handleResetSensorCooldown(s.device_id)}
                          className="px-2.5 py-1 text-[11px] font-medium text-amber-800 bg-amber-50 border border-amber-300 rounded hover:bg-amber-100 disabled:opacity-40 cursor-pointer whitespace-nowrap"
                        >
                          {resettingCooldownId === s.device_id ? 'Resetting...' : 'Reset Cooldown'}
                        </button>
                      </div>
                    );
                  })
                )}
              </div>
            </div>

            {/* Live SMS Payload Preview */}
            <div className="space-y-1.5 text-xs">
              <div className="font-semibold text-slate-800">Text Message Payload Preview</div>
              <pre className="p-3 rounded bg-slate-950 text-slate-100 font-mono text-[11px] leading-relaxed overflow-x-auto">
{`[${state?.site_name || 'Yard Soil Monitor'}] DRY SOIL ALERT
Location: Raised Beds - Front Tomato Bed (moisture1)
Date/Time: 2026-12-19 09:55:10 PST
Moisture: 24.3% (Threshold <= 28.0%)
Voltage: 2.110 V (Dry=2.45V / Wet=1.05V)
State: DRY | Chip: XIAO ESP32-S3 | RSSI: -58 dBm`}
              </pre>
            </div>

            {smsTestOutput && (
              <div
                className={`p-2.5 rounded border text-xs font-mono ${
                  smsTestOutput.startsWith('ERROR:')
                    ? 'bg-rose-50 border-rose-200 text-rose-900'
                    : 'bg-emerald-50 border-emerald-200 text-emerald-900'
                }`}
              >
                {smsTestOutput}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-200">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={smsBusy || smsDraft.recipients.length === 0}
                  onClick={() => handleSendTestSms()}
                  className="px-3.5 py-1.5 text-xs font-medium text-cyan-800 bg-cyan-50 border border-cyan-300 rounded-md hover:bg-cyan-100 disabled:opacity-50 cursor-pointer"
                >
                  Save &amp; Send Test to All
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSmsModalOpen(false);
                    handleOpenAlertLogs();
                  }}
                  className="px-3 py-1.5 text-xs font-medium text-slate-700 border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer"
                >
                  View Alert Log
                </button>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setSmsModalOpen(false)}
                  className="px-3.5 py-1.5 text-xs font-medium text-slate-700 border border-slate-300 rounded-md hover:bg-slate-50 cursor-pointer"
                >
                  Close
                </button>
                <button
                  type="submit"
                  disabled={smsBusy}
                  className="px-4 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
                >
                  Save SMS Settings
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {/* Sent Alert Log Viewer Modal */}
      {alertLogsModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-lg max-w-5xl w-full p-5 space-y-4 shadow-xl max-h-[92vh] flex flex-col">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <div>
                <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                  <ScrollText className="w-4 h-4 text-cyan-700" />
                  Sent Alert Log
                </h3>
                <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500 mt-0.5 tabular-nums">
                  <span>{alertLogsTotal} stored entr{alertLogsTotal === 1 ? 'y' : 'ies'}</span>
                  <span aria-hidden="true">·</span>
                  <span>Retained {alertLogsRetentionDays} day{alertLogsRetentionDays === 1 ? '' : 's'}</span>
                  <span aria-hidden="true">·</span>
                  <button
                    type="button"
                    onClick={() => {
                      setAlertLogsModalOpen(false);
                      handleOpenSmsAlerts();
                    }}
                    className="text-cyan-700 hover:text-cyan-900 font-medium cursor-pointer"
                  >
                    Change retention
                  </button>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setAlertLogsModalOpen(false)}
                className="text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
              <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
                {(
                  [
                    { id: 'all', label: 'All' },
                    { id: 'sent', label: 'Sent' },
                    { id: 'errors', label: 'Errors' },
                  ] as const
                ).map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setAlertLogsFilter(tab.id)}
                    className={`px-3 py-1 rounded cursor-pointer transition-colors ${
                      alertLogsFilter === tab.id ? 'bg-white font-medium text-slate-900 shadow-xs' : 'text-slate-600'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-2">
                <select
                  value={alertLogsDeviceFilter}
                  onChange={(e) => {
                    const nextDev = e.target.value;
                    setAlertLogsDeviceFilter(nextDev);
                    fetchAlertLogs(nextDev);
                  }}
                  className="rounded border border-slate-300 px-2.5 py-1.5 bg-white text-xs"
                >
                  <option value="ALL">All Sensors</option>
                  {(state?.sensors || []).map((s) => (
                    <option key={s.device_id} value={s.device_id}>
                      {s.friendly_name} ({s.device_id})
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={alertLogsLoading}
                  onClick={() => fetchAlertLogs()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-slate-700 bg-white border border-slate-300 rounded hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${alertLogsLoading ? 'animate-spin' : ''}`} />
                  Refresh
                </button>
              </div>
            </div>

            {(() => {
              const visibleLogs = alertLogs.filter((entry) => {
                if (alertLogsFilter === 'sent') return entry.status === 'ok' || entry.status === 'partial';
                if (alertLogsFilter === 'errors') return entry.status === 'error' || entry.errors.length > 0;
                return true;
              });
              return (
                <div className="flex-1 overflow-auto border border-slate-200 rounded-md">
                  {alertLogsLoading && visibleLogs.length === 0 ? (
                    <div className="p-6 text-xs text-slate-500">Loading alert log entries...</div>
                  ) : visibleLogs.length === 0 ? (
                    <div className="p-8 text-center text-xs text-slate-500 space-y-1">
                      <p className="text-sm font-medium text-slate-700">No alert log entries match this filter</p>
                      <p>Automatic dry-soil texts and manual test alerts are recorded here automatically.</p>
                    </div>
                  ) : (
                    <table className="w-full text-left border-collapse text-xs">
                      <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 sticky top-0">
                        <tr>
                          <th className="py-2.5 px-3 font-semibold">Date / Time</th>
                          <th className="py-2.5 px-3 font-semibold">Sensor</th>
                          <th className="py-2.5 px-3 font-semibold">Type</th>
                          <th className="py-2.5 px-3 font-semibold text-right">Moisture</th>
                          <th className="py-2.5 px-3 font-semibold">Provider &amp; Recipients</th>
                          <th className="py-2.5 px-3 font-semibold">Status</th>
                          <th className="py-2.5 px-3 font-semibold text-right">Message</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {visibleLogs.map((entry) => {
                          const isExpanded = expandedLogId === entry.id;
                          const statusClass =
                            entry.status === 'ok'
                              ? 'text-emerald-700 font-semibold'
                              : entry.status === 'partial'
                              ? 'text-amber-700 font-semibold'
                              : 'text-rose-700 font-semibold';
                          return (
                            <React.Fragment key={entry.id}>
                              <tr className="hover:bg-slate-50/75 align-top">
                                <td className="py-2.5 px-3 font-mono tabular-nums text-slate-700 whitespace-nowrap">
                                  {formatLiveDateTime(entry.ts * 1000, state?.timezone)}
                                </td>
                                <td className="py-2.5 px-3">
                                  <div className="font-medium text-slate-900">{entry.friendly_name || entry.device_id}</div>
                                  <div className="text-[11px] font-mono text-slate-500">
                                    {entry.device_id}{entry.zone ? ` · ${entry.zone}` : ''}
                                  </div>
                                </td>
                                <td className="py-2.5 px-3 text-slate-700 whitespace-nowrap">
                                  {entry.is_test ? 'Manual Test' : 'Dry Alert'}
                                </td>
                                <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-800 whitespace-nowrap">
                                  <div>{entry.moisture_pct !== null ? `${entry.moisture_pct.toFixed(1)}%` : '--'}</div>
                                  <div className="text-[10px] text-slate-500">
                                    {entry.voltage !== null ? `${entry.voltage.toFixed(3)}V` : ''}
                                  </div>
                                </td>
                                <td className="py-2.5 px-3">
                                  <div className="font-mono text-slate-800">
                                    {entry.provider} · {entry.sent.length}/{entry.recipients.length} sent
                                  </div>
                                  <div className="text-[11px] font-mono text-slate-500 truncate max-w-[240px]">
                                    {(entry.sent.length ? entry.sent : entry.recipients).join(', ') || '--'}
                                  </div>
                                </td>
                                <td className={`py-2.5 px-3 uppercase tracking-wide text-[11px] whitespace-nowrap ${statusClass}`}>
                                  {entry.status === 'ok' ? 'SENT' : entry.status === 'partial' ? 'PARTIAL' : 'FAILED'}
                                </td>
                                <td className="py-2.5 px-3 text-right whitespace-nowrap">
                                  <button
                                    type="button"
                                    onClick={() => setExpandedLogId(isExpanded ? null : entry.id)}
                                    className="text-cyan-700 hover:text-cyan-900 font-medium cursor-pointer"
                                  >
                                    {isExpanded ? 'Hide' : 'Details'}
                                  </button>
                                </td>
                              </tr>
                              {isExpanded && (
                                <tr className="bg-slate-50/70">
                                  <td colSpan={7} className="px-4 py-3 space-y-2">
                                    {entry.errors.length > 0 && (
                                      <div className="p-2 rounded border border-rose-200 bg-rose-50 text-rose-900 font-mono text-[11px]">
                                        Errors: {entry.errors.join(' | ')}
                                      </div>
                                    )}
                                    <pre className="p-3 rounded bg-slate-950 text-slate-100 font-mono text-[11px] leading-relaxed whitespace-pre-wrap">
                                      {entry.message_body || '(no message body captured)'}
                                    </pre>
                                  </td>
                                </tr>
                              )}
                            </React.Fragment>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </div>
              );
            })()}

            <div className="flex justify-end pt-1">
              <button
                type="button"
                onClick={() => setAlertLogsModalOpen(false)}
                className="px-4 py-1.5 text-xs font-medium text-white bg-slate-900 rounded-md hover:bg-slate-800 cursor-pointer"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
