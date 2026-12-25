(function (global) {
  'use strict';

  var SoilCharts = global.SoilCharts;
  var SoilModals = global.SoilModals;
  var escapeHtml = SoilModals.escapeHtml;
  var formatClock = SoilModals.formatClock;
  var formatLiveDateTime = SoilModals.formatLiveDateTime;
  var formatCooldownRemaining = SoilModals.formatCooldownRemaining;

  var ICON_REFRESH_SM =
    '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"></path>' +
    '<path d="M21 3v5h-5"></path>' +
    '<path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"></path>' +
    '<path d="M8 16H3v5"></path>' +
    '</svg>';

  var ICON_TRASH_SM =
    '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M3 6h18"></path>' +
    '<path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"></path>' +
    '<path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"></path>' +
    '</svg>';

  var ICON_ZAP_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"></path>' +
    '</svg>';

  var ICON_EDIT_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M12 20h9"></path>' +
    '<path d="M16.376 3.622a1 1 0 0 1 3.002 3.002L7.368 18.635a2 2 0 0 1-.855.506l-2.872.838a.5.5 0 0 1-.62-.62l.838-2.872a2 2 0 0 1 .506-.854z"></path>' +
    '</svg>';

  var ICON_CHEVRON_DOWN_SM =
    '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="m6 9 6 6 6-6"></path>' +
    '</svg>';

  var ICON_GLOBE_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<circle cx="12" cy="12" r="10"></circle>' +
    '<path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"></path>' +
    '<path d="M2 12h20"></path>' +
    '</svg>';

  var ICON_TERM_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<rect width="18" height="18" x="3" y="3" rx="2"></rect>' +
    '<path d="m8 9 3 3-3 3"></path>' +
    '<path d="M13 15h3"></path>' +
    '</svg>';

  var ICON_PULSE_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"></path>' +
    '</svg>';

  var ICON_WIFI_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M12 20h.01"></path>' +
    '<path d="M5 12.859a10 10 0 0 1 14 0"></path>' +
    '<path d="M8.5 16.429a5 5 0 0 1 7 0"></path>' +
    '</svg>';

  var ICON_RESTART_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"></path>' +
    '<path d="M3 3v5h5"></path>' +
    '</svg>';

  var ICON_SUN_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<circle cx="12" cy="12" r="4"></circle>' +
    '<path d="M12 2v2"></path><path d="M12 20v2"></path>' +
    '<path d="m4.93 4.93 1.41 1.41"></path><path d="m17.66 17.66 1.41 1.41"></path>' +
    '<path d="M2 12h2"></path><path d="M20 12h2"></path>' +
    '</svg>';

  var ICON_MOON_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"></path>' +
    '</svg>';

  var ICON_SLIDERS_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<line x1="4" x2="20" y1="9" y2="9"></line>' +
    '<line x1="4" x2="20" y1="15" y2="15"></line>' +
    '<line x1="10" x2="8" y1="3" y2="21"></line>' +
    '<line x1="16" x2="14" y1="3" y2="21"></line>' +
    '</svg>';

  var ICON_PAUSE_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<rect x="6" y="4" width="4" height="16" rx="1"></rect>' +
    '<rect x="14" y="4" width="4" height="16" rx="1"></rect>' +
    '</svg>';

  var ICON_PLAY_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<polygon points="6 3 20 12 6 21 6 3"></polygon>' +
    '</svg>';

  var ICON_BELL_OFF_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M8.7 3A6 6 0 0 1 18 8a21.3 21.3 0 0 0 .6 5"></path>' +
    '<path d="M17 17H3s3-2 3-9a4.67 4.67 0 0 1 .3-1.7"></path>' +
    '<path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"></path>' +
    '<path d="m2 2 20 20"></path>' +
    '</svg>';

  var ICON_FILE_SM =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"></path>' +
    '<polyline points="14 2 14 8 20 8"></polyline>' +
    '</svg>';

  var appState = {
    data: null,
    history: {},
    batteryHistory: {},
    wifiHistory: {},
    tempHistory: {},
    hours: 24,
    batteryHours: 24,
    wifiHours: 24,
    tempHours: 24,
    metric: 'moisture_pct',
    batteryMetric: 'battery_pct',
    tempMetric: 'temp_f',
    zoneFilter: 'ALL',
    searchText: '',
    hiddenNodes: {},
    hiddenBatteryNodes: {},
    hiddenWifiNodes: {},
    hiddenTempNodes: {},
    moistureZoom: null,
    batteryZoom: null,
    wifiZoom: null,
    tempZoom: null,
    moistureYAuto: false,
    batteryYAuto: false,
    wifiYAuto: false,
    tempYAuto: false,
    openActionsDeviceId: null,
    loading: true,
    nowMs: Date.now(),
    resettingCooldownId: null,
    checkingRssiId: null,
    lastZonesKey: '',
  };

  var toastTimer = null;
  var pollTimer = null;
  var zoomFetchTimer = null;

  function notify(kind, text) {
    var banner = document.getElementById('toast-banner');
    if (!banner) return;
    banner.textContent = text;
    banner.className = 'toast-banner ' + (kind === 'ok' ? 'toast-ok' : 'toast-err');
    if (toastTimer) {
      global.clearTimeout(toastTimer);
    }
    toastTimer = global.setTimeout(function () {
      banner.classList.add('hidden');
    }, 4000);
  }

  function getRssiSignalMeta(rssiDbm) {
    if (rssiDbm >= -50) {
      return {
        label: 'Strong',
        bars: 4,
        barColor: '#059669',
        textClass: 'text-emerald-700 font-semibold',
        badgeClass: 'rssi-badge rssi-badge-strong',
        rangeTitle: 'Excellent / Strong (>= -50 dBm)',
      };
    }
    if (rssiDbm >= -67) {
      return {
        label: 'VGood',
        bars: 4,
        barColor: '#0d9488',
        textClass: 'text-teal-700 font-semibold',
        badgeClass: 'rssi-badge rssi-badge-vgood',
        rangeTitle: 'Very Good (-51 to -67 dBm)',
      };
    }
    if (rssiDbm >= -75) {
      return {
        label: 'Good',
        bars: 3,
        barColor: '#0284c7',
        textClass: 'text-sky-700 font-semibold',
        badgeClass: 'rssi-badge rssi-badge-good',
        rangeTitle: 'Good / Reliable (-68 to -75 dBm)',
      };
    }
    if (rssiDbm >= -84) {
      return {
        label: 'Fair',
        bars: 2,
        barColor: '#d97706',
        textClass: 'text-amber-700 font-semibold',
        badgeClass: 'rssi-badge rssi-badge-fair',
        rangeTitle: 'Fair / Marginal (-76 to -84 dBm)',
      };
    }
    return {
      label: 'Weak',
      bars: 1,
      barColor: '#e11d48',
      textClass: 'text-rose-700 font-semibold',
      badgeClass: 'rssi-badge rssi-badge-weak',
      rangeTitle: 'Weak / Unreliable (<= -85 dBm)',
    };
  }

  function renderRssiStrengthBadge(rssiDbm) {
    if (rssiDbm === null || rssiDbm === undefined) return '';
    var meta = getRssiSignalMeta(rssiDbm);
    var rects = [0, 1, 2, 3]
      .map(function (idx) {
        var h = 3 + idx * 2.2;
        var active = idx < meta.bars;
        return (
          '<rect x="' +
          (idx * 3.2).toFixed(1) +
          '" y="' +
          (10.5 - h).toFixed(1) +
          '" width="2.2" height="' +
          h.toFixed(1) +
          '" rx="0.5" fill="' +
          (active ? meta.barColor : '#cbd5e1') +
          '"></rect>'
        );
      })
      .join('');
    return (
      '<span title="' +
      escapeHtml(meta.rangeTitle + ' · Measured ' + rssiDbm + ' dBm') +
      '" class="' +
      meta.badgeClass +
      '">' +
      '<svg width="13" height="11" viewBox="0 0 13 11" style="flex-shrink:0;" aria-hidden="true">' +
      rects +
      '</svg>' +
      '<span>' +
      escapeHtml(meta.label) +
      '</span></span>'
    );
  }

  function formatRelativeAge(seconds) {
    if (seconds === null || seconds === undefined || seconds < 0) return 'Never';
    if (seconds < 60) return Math.round(seconds) + 's ago';
    if (seconds < 3600) return Math.round(seconds / 60) + 'm ago';
    if (seconds < 86400) return (seconds / 3600).toFixed(1) + 'h ago';
    return (seconds / 86400).toFixed(1) + 'd ago';
  }

  function levelTextClass(level, stale) {
    if (level === 'no_sensor') return 'state-nosensor';
    if (stale) return 'text-amber-700 font-semibold';
    if (level === 'fault' || level === 'dry') return 'text-rose-700 font-semibold';
    if (level === 'wet') return 'text-cyan-700 font-semibold';
    if (level === 'moist') return 'text-emerald-700 font-semibold';
    return 'text-slate-600';
  }

  function buildSensorStyleMap(sensors) {
    var map = {};
    (sensors || []).forEach(function (s, idx) {
      map[s.device_id] = SoilCharts.SERIES_STYLES[idx % SoilCharts.SERIES_STYLES.length];
    });
    return map;
  }

  function computeSharedMaxTs() {
    var serverTs = appState.data && appState.data.server_ts ? appState.data.server_ts : 0;
    var latest = Math.max(Math.floor(appState.nowMs / 1000), serverTs);
    Object.keys(appState.history).forEach(function (k) {
      (appState.history[k] || []).forEach(function (p) {
        if (p.ts > latest) latest = p.ts;
      });
    });
    Object.keys(appState.batteryHistory).forEach(function (k) {
      (appState.batteryHistory[k] || []).forEach(function (p) {
        if (p.ts > latest) latest = p.ts;
      });
    });
    Object.keys(appState.wifiHistory).forEach(function (k) {
      (appState.wifiHistory[k] || []).forEach(function (p) {
        if (p.ts > latest) latest = p.ts;
      });
    });
    Object.keys(appState.tempHistory).forEach(function (k) {
      (appState.tempHistory[k] || []).forEach(function (p) {
        if (p.ts > latest) latest = p.ts;
      });
    });
    return latest;
  }

  var modals = SoilModals.createModalsController({
    getState: function () {
      return appState.data;
    },
    getResettingCooldownId: function () {
      return appState.resettingCooldownId;
    },
    notify: notify,
    fetchAll: fetchAll,
    resetSensorCooldown: handleResetSensorCooldown,
  });

  var moistureChartCtrl = SoilCharts.createInteractiveChartController({
    svgId: 'moisture-svg',
    clipId: 'moisture-plot-clip',
    emptyId: 'moisture-empty',
    wrapId: 'moisture-chart-wrap',
    legendId: 'moisture-legend',
    cursorId: 'moisture-cursor',
    statsId: 'm-stats',
    panLeftId: 'm-pan-left',
    zoomOutId: 'm-zoom-out',
    zoomLabelId: 'm-zoom-label',
    zoomInId: 'm-zoom-in',
    panRightId: 'm-pan-right',
    zoomResetId: 'm-zoom-reset',
    lowBandTop: 28,
    highBandBottom: 65,
    showBatteryBadge: false,
    onZoomChange: function (nextRange, shouldRefetch) {
      appState.moistureZoom = nextRange;
      renderMoistureChart();
      if (shouldRefetch) scheduleZoomFetch();
    },
    onToggleNode: function (deviceId) {
      appState.hiddenNodes[deviceId] = !appState.hiddenNodes[deviceId];
      renderMoistureChart();
    },
  });

  var batteryChartCtrl = SoilCharts.createInteractiveChartController({
    svgId: 'battery-svg',
    clipId: 'battery-plot-clip',
    emptyId: 'battery-empty',
    wrapId: 'battery-chart-wrap',
    legendId: 'battery-legend',
    cursorId: 'battery-cursor',
    statsId: 'b-stats',
    panLeftId: 'b-pan-left',
    zoomOutId: 'b-zoom-out',
    zoomLabelId: 'b-zoom-label',
    zoomInId: 'b-zoom-in',
    panRightId: 'b-pan-right',
    zoomResetId: 'b-zoom-reset',
    lowBandTop: 20,
    highBandBottom: 80,
    showBatteryBadge: true,
    onZoomChange: function (nextRange, shouldRefetch) {
      appState.batteryZoom = nextRange;
      renderBatteryChart();
      if (shouldRefetch) scheduleZoomFetch();
    },
    onToggleNode: function (deviceId) {
      appState.hiddenBatteryNodes[deviceId] = !appState.hiddenBatteryNodes[deviceId];
      renderBatteryChart();
    },
  });

  var wifiChartCtrl = SoilCharts.createInteractiveChartController({
    svgId: 'wifi-svg',
    clipId: 'wifi-plot-clip',
    emptyId: 'wifi-empty',
    wrapId: 'wifi-chart-wrap',
    legendId: 'wifi-legend',
    cursorId: 'wifi-cursor',
    statsId: 'w-stats',
    panLeftId: 'w-pan-left',
    zoomOutId: 'w-zoom-out',
    zoomLabelId: 'w-zoom-label',
    zoomInId: 'w-zoom-in',
    panRightId: 'w-pan-right',
    zoomResetId: 'w-zoom-reset',
    rssiBands: true,
    showRssiBadge: true,
    onZoomChange: function (nextRange, shouldRefetch) {
      appState.wifiZoom = nextRange;
      renderWifiChart();
      if (shouldRefetch) scheduleZoomFetch();
    },
    onToggleNode: function (deviceId) {
      appState.hiddenWifiNodes[deviceId] = !appState.hiddenWifiNodes[deviceId];
      renderWifiChart();
    },
  });

  var tempChartCtrl = SoilCharts.createInteractiveChartController({
    svgId: 'temp-svg',
    clipId: 'temp-plot-clip',
    emptyId: 'temp-empty',
    wrapId: 'temp-chart-wrap',
    legendId: 'temp-legend',
    cursorId: 'temp-cursor',
    statsId: 't-stats',
    panLeftId: 't-pan-left',
    zoomOutId: 't-zoom-out',
    zoomLabelId: 't-zoom-label',
    zoomInId: 't-zoom-in',
    panRightId: 't-pan-right',
    zoomResetId: 't-zoom-reset',
    tempBands: true,
    showTempBadge: true,
    onZoomChange: function (nextRange, shouldRefetch) {
      appState.tempZoom = nextRange;
      renderTempChart();
      if (shouldRefetch) scheduleZoomFetch();
    },
    onToggleNode: function (deviceId) {
      appState.hiddenTempNodes[deviceId] = !appState.hiddenTempNodes[deviceId];
      renderTempChart();
    },
  });

  function scheduleZoomFetch() {
    if (zoomFetchTimer) global.clearTimeout(zoomFetchTimer);
    zoomFetchTimer = global.setTimeout(fetchAll, 160);
  }

  function scheduleNextPoll() {
    if (pollTimer) global.clearTimeout(pollTimer);
    var sec = Math.max(3, (appState.data && appState.data.poll_seconds) || 5);
    pollTimer = global.setTimeout(fetchAll, sec * 1000);
  }

  async function fetchAll() {
    if (pollTimer) {
      global.clearTimeout(pollTimer);
      pollTimer = null;
    }
    try {
      var mParams = new URLSearchParams({ hours: String(appState.hours) });
      if (appState.moistureZoom) {
        var mPad = Math.min(
          1800,
          Math.max(60, Math.round((appState.moistureZoom.endTs - appState.moistureZoom.startTs) * 0.35))
        );
        mParams.set('start_ts', String(Math.floor(appState.moistureZoom.startTs - mPad)));
        mParams.set('end_ts', String(Math.ceil(appState.moistureZoom.endTs + mPad)));
      }

      var bParams = new URLSearchParams({ hours: String(appState.batteryHours) });
      if (appState.batteryZoom) {
        var bPad = Math.min(
          1800,
          Math.max(60, Math.round((appState.batteryZoom.endTs - appState.batteryZoom.startTs) * 0.35))
        );
        bParams.set('start_ts', String(Math.floor(appState.batteryZoom.startTs - bPad)));
        bParams.set('end_ts', String(Math.ceil(appState.batteryZoom.endTs + bPad)));
      }

      var wParams = new URLSearchParams({ hours: String(appState.wifiHours) });
      if (appState.wifiZoom) {
        var wPad = Math.min(
          1800,
          Math.max(60, Math.round((appState.wifiZoom.endTs - appState.wifiZoom.startTs) * 0.35))
        );
        wParams.set('start_ts', String(Math.floor(appState.wifiZoom.startTs - wPad)));
        wParams.set('end_ts', String(Math.ceil(appState.wifiZoom.endTs + wPad)));
      }

      var tParams = new URLSearchParams({ hours: String(appState.tempHours) });
      if (appState.tempZoom) {
        var tPad = Math.min(
          1800,
          Math.max(60, Math.round((appState.tempZoom.endTs - appState.tempZoom.startTs) * 0.35))
        );
        tParams.set('start_ts', String(Math.floor(appState.tempZoom.startTs - tPad)));
        tParams.set('end_ts', String(Math.ceil(appState.tempZoom.endTs + tPad)));
      }

      var responses = await Promise.all([
        fetch('api/state'),
        fetch('api/history?' + mParams.toString()),
        fetch('api/battery-history?' + bParams.toString()),
        fetch('api/wifi-history?' + wParams.toString()),
        fetch('api/temperature-history?' + tParams.toString()),
      ]);
      var stRes = responses[0];
      var hRes = responses[1];
      var bRes = responses[2];
      var wRes = responses[3];
      var tRes = responses[4];

      if (!stRes.ok) throw new Error('HTTP ' + stRes.status);
      appState.data = await stRes.json();
      if (hRes.ok) {
        var hJson = await hRes.json();
        appState.history = hJson.series || {};
      }
      if (bRes.ok) {
        var bJson = await bRes.json();
        appState.batteryHistory = bJson.series || {};
      }
      if (wRes.ok) {
        var wJson = await wRes.json();
        appState.wifiHistory = wJson.series || {};
      }
      if (tRes.ok) {
        var tJson = await tRes.json();
        appState.tempHistory = tJson.series || {};
      }
    } catch (err) {
      notify('err', 'Backend sync failed: ' + (err && err.message ? err.message : 'Unknown error'));
    } finally {
      appState.loading = false;
      renderAll();
      modals.updateSmsCooldownsIfOpen();
      scheduleNextPoll();
    }
  }

  async function handleDeleteSensor(deviceId) {
    try {
      var res = await fetch('api/sensors/' + encodeURIComponent(deviceId), { method: 'DELETE' });
      if (!res.ok) throw new Error('Delete failed');
      notify('ok', 'Removed sensor ' + deviceId);
      fetchAll();
    } catch (err) {
      notify('err', err && err.message ? err.message : 'Delete error');
    }
  }

  async function handleResetSensorCooldown(deviceId, alertType) {
    var mode = alertType || 'all';
    appState.resettingCooldownId = deviceId;
    renderFleetTable();
    try {
      var res = await fetch('api/sensors/' + encodeURIComponent(deviceId) + '/sms-cooldown/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ alert_type: mode }),
      });
      var json = await res.json();
      if (!res.ok) throw new Error(json.message || 'Cooldown reset failed');
      var label = mode === 'battery' ? 'Battery SMS cooldown' : mode === 'dry' ? 'Dry SMS cooldown' : 'SMS cooldown';
      notify('ok', label + ' reset for ' + deviceId);
      await fetchAll();
    } catch (err) {
      notify('err', err && err.message ? err.message : 'Could not reset cooldown');
    } finally {
      appState.resettingCooldownId = null;
      renderFleetTable();
    }
  }

  function getSensorRowById(deviceId) {
    var list = (appState.data && appState.data.sensors) || [];
    return list.find(function (r) {
      return r.device_id === deviceId;
    }) || { device_id: deviceId, friendly_name: deviceId, sleep_minutes: 30 };
  }

  async function executeWithWakeWait(sensor, actionLabel, asyncAttemptFn, onSuccessFn) {
    try {
      var res = await asyncAttemptFn();
      if (res && (res.status === 'sleeping' || res.status === 'timeout')) {
        modals.openWakeWaitModal({
          sensor: sensor,
          actionLabel: actionLabel,
          sleepMinutes: res.sleep_minutes || sensor.sleep_minutes,
          lastContactTs: res.last_contact_ts || sensor.last_ts || sensor.last_rssi_ts,
          estWakeTs: res.estimated_next_wake_ts,
          sinceTs: Math.floor(Date.now() / 1000) - 2,
          onResume: function () {
            executeWithWakeWait(sensor, actionLabel, asyncAttemptFn, onSuccessFn);
          },
        });
        return;
      }
      if (res && (res.status === 'error' || res.status === 'http_online_no_mqtt' || res.status === 'http_online_no_signal')) {
        throw new Error(res.message || actionLabel + ' failed');
      }
      if (typeof onSuccessFn === 'function') {
        onSuccessFn(res);
      }
    } catch (err) {
      notify('err', (err && err.message) ? err.message : (actionLabel + ' failed'));
    }
  }

  async function handleOpenDeviceUrl(row) {
    notify('ok', 'Checking ' + row.device_id + ' web console...');
    await executeWithWakeWait(
      row,
      'Open Device Web UI',
      async function () {
        var r = await fetch('api/sensors/' + encodeURIComponent(row.device_id) + '/probe');
        var j = await r.json();
        if (!r.ok) throw new Error(j.message || 'Probe failed');
        if (!j.online) {
          return {
            status: 'sleeping',
            sleep_minutes: j.sleep_minutes,
            last_contact_ts: j.last_contact_ts,
            estimated_next_wake_ts: j.estimated_next_wake_ts,
          };
        }
        return { status: 'ok', probe: j };
      },
      function () {
        modals.openDeviceWebModal(row);
      }
    );
  }

  async function handleRestartDevice(row) {
    await executeWithWakeWait(
      row,
      'Restart ESP32',
      async function () {
        var r = await fetch('api/sensors/' + encodeURIComponent(row.device_id) + '/restart', {
          method: 'POST',
        });
        var j = await r.json();
        if (!r.ok && j.status !== 'sleeping') {
          throw new Error(j.message || 'Restart command failed');
        }
        return j;
      },
      function (j) {
        notify('ok', (j && j.message) || ('Restart triggered on ' + row.device_id));
        fetchAll();
      }
    );
  }

  async function handleForceReading(row, onCapturedCb) {
    notify('ok', 'Requesting live sample from ' + row.device_id + '...');
    await executeWithWakeWait(
      row,
      'Force Reading',
      async function () {
        var r = await fetch('api/sensors/' + encodeURIComponent(row.device_id) + '/read-now', {
          method: 'POST',
        });
        var j = await r.json();
        if (!r.ok && j.status !== 'sleeping') {
          throw new Error(j.message || 'Force reading failed');
        }
        return j;
      },
      function (j) {
        var rd = (j && j.reading) || {};
        if (rd.level === 'no_sensor' || rd.moisture_sensor_present === false) {
          var rssiTxt = rd.rssi_dbm != null ? rd.rssi_dbm + ' dBm' : 'no moisture sensor';
          var viaTxt = j && j.source === 'http_web' ? ' via HTTP :80' : '';
          notify('ok', row.device_id + ' heartbeat OK (' + rssiTxt + viaTxt + ')');
        } else {
          var vStr = rd.voltage != null ? Number(rd.voltage).toFixed(3) + 'V' : '--';
          var pStr = rd.moisture_pct != null ? Number(rd.moisture_pct).toFixed(1) + '%' : '--';
          notify('ok', row.device_id + ' live sample: ' + vStr + ' (' + pStr + ')');
        }
        fetchAll();
        if (typeof onCapturedCb === 'function') onCapturedCb(rd);
      }
    );
  }

  async function handleToggleKeepAwake(row) {
    var nextHold = !row.keep_awake;
    try {
      var res = await fetch('api/sensors/' + encodeURIComponent(row.device_id) + '/keep-awake', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ keep_awake: nextHold }),
      });
      var json = await res.json();
      if (!res.ok) throw new Error(json.message || 'Failed to update keep-awake mode');
      notify(
        'ok',
        nextHold
          ? 'Keep Awake enabled (retained deep_sleep=OFF) for ' + row.device_id
          : 'Keep Awake cleared (retained deep_sleep=ON) for ' + row.device_id
      );
      fetchAll();
    } catch (err) {
      notify('err', err && err.message ? err.message : 'Keep Awake update failed');
    }
  }

  async function handleSleepNow(row) {
    try {
      var res = await fetch('api/sensors/' + encodeURIComponent(row.device_id) + '/sleep-now', {
        method: 'POST',
      });
      var json = await res.json();
      if (!res.ok) throw new Error(json.message || 'Sleep Now failed');
      notify('ok', json.message || ('Sent sleep_now to ' + row.device_id));
      fetchAll();
    } catch (err) {
      notify('err', err && err.message ? err.message : 'Sleep Now failed');
    }
  }

  async function handleToggleActive(row) {
    var nextActive = !row.active;
    try {
      var res = await fetch('api/sensors/' + encodeURIComponent(row.device_id) + '/active', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ active: nextActive }),
      });
      var json = await res.json();
      if (!res.ok) throw new Error(json.message || 'Failed to toggle monitoring');
      notify(
        'ok',
        nextActive
          ? 'Resumed monitoring for ' + row.device_id
          : 'Paused monitoring (watchdog & SMS silenced) for ' + row.device_id
      );
      fetchAll();
    } catch (err) {
      notify('err', err && err.message ? err.message : 'Toggle monitoring failed');
    }
  }

  async function handleCheckSensorRssi(deviceId, allowWakeWait) {
    if (allowWakeWait === undefined) allowWakeWait = true;
    appState.checkingRssiId = deviceId;
    renderFleetTable();
    var timedOutMeta = null;
    try {
      var res = await fetch('api/sensors/' + encodeURIComponent(deviceId) + '/rssi-check', {
        method: 'POST',
      });
      var json = await res.json();
      if (!res.ok || json.status === 'error' || json.status === 'http_online_no_signal') {
        throw new Error(json.message || 'Wi-Fi signal request failed');
      }
      if (json.status === 'ok') {
        if (appState.data && Array.isArray(appState.data.sensors)) {
          appState.data.sensors = appState.data.sensors.map(function (row) {
            if (row.device_id !== deviceId) return row;
            return Object.assign({}, row, {
              last_rssi_dbm: json.rssi_dbm,
              last_rssi_ts: json.ts,
              last_rssi_age_seconds: 0,
              ip_address: json.ip_address || row.ip_address,
            });
          });
        }
        var viaSuffix = json.source === 'http_web' ? ' (HTTP :80)' : '';
        notify('ok', deviceId + ' Wi-Fi signal: ' + json.rssi_dbm + ' dBm' + viaSuffix);
        fetchAll();
      } else if (allowWakeWait) {
        timedOutMeta = json;
      } else {
        notify('err', json.message || 'No immediate reply from ' + deviceId + ' (node may be sleeping)');
      }
    } catch (err) {
      notify('err', err && err.message ? err.message : 'Wi-Fi signal check failed');
    } finally {
      appState.checkingRssiId = null;
      renderFleetTable();
    }

    if (timedOutMeta) {
      var rowObj = getSensorRowById(deviceId);
      modals.openWakeWaitModal({
        sensor: rowObj,
        actionLabel: 'Check Signal (Wi-Fi RSSI)',
        sleepMinutes: timedOutMeta.sleep_minutes || rowObj.sleep_minutes,
        lastContactTs: timedOutMeta.last_contact_ts || rowObj.last_ts || rowObj.last_rssi_ts,
        estWakeTs: timedOutMeta.estimated_next_wake_ts,
        sinceTs: Math.floor(Date.now() / 1000) - 2,
        onResume: function () {
          handleCheckSensorRssi(deviceId, true);
        },
      });
    }
  }

  async function handleRestartEngine() {
    try {
      await fetch('api/restart', { method: 'POST' });
      notify('ok', 'Graceful engine restart initiated (exit 75)');
    } catch (_err) {
      notify('err', 'Restart request failed');
    }
  }

  async function handleSimulateTick() {
    var firstId =
      (appState.data &&
        appState.data.sensors &&
        appState.data.sensors[0] &&
        appState.data.sensors[0].device_id) ||
      'moisture1';
    try {
      await fetch('api/simulate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ device_id: firstId }),
      });
      notify('ok', 'Simulated reading pushed for ' + firstId);
      fetchAll();
    } catch (_err) {
      notify('err', 'Simulation failed');
    }
  }

  function renderClockAndMeta() {
    var st = appState.data;
    var tz = st ? st.timezone : undefined;
    var liveStr = formatLiveDateTime(appState.nowMs, tz);
    var headerClock = document.getElementById('header-live-clock');
    var metaNow = document.getElementById('meta-now');
    if (headerClock) headerClock.textContent = liveStr;
    if (metaNow) metaNow.textContent = liveStr;
  }

  function renderHeaderToolbarKpis() {
    var st = appState.data;
    var siteName = (st && st.site_name) || 'Sensor Monitor';
    document.title = siteName + ' — Home Assistant';
    document.getElementById('header-site-name').textContent = siteName;
    document.getElementById('footer-site-name').textContent = siteName;
    document.getElementById('footer-version').textContent = st && st.app_version ? 'v' + st.app_version : '--';

    document.getElementById('meta-version').textContent = st && st.app_version ? 'v' + st.app_version : '--';
    document.getElementById('meta-mqtt').textContent = ((st && st.topic_prefix) || 'tumi') + '/+/moisture';
    document.getElementById('meta-broker').textContent = st ? st.mqtt_host + ':' + st.mqtt_port : '--';
    document.getElementById('meta-tz').textContent = (st && st.timezone) || '--';

    var parmsEl = document.getElementById('meta-parms');
    var restartReq = !!(st && st.parms_status && st.parms_status.restart_required);
    parmsEl.textContent = restartReq ? 'Restart Required' : 'In Sync';
    parmsEl.className = 'font-mono ' + (restartReq ? 'text-amber-700' : 'text-emerald-700');

    var restartBtn = document.getElementById('btn-apply-restart');
    restartBtn.classList.toggle('hidden', !restartReq);

    var smsInfo = st && st.sms_alerts;
    var smsEl = document.getElementById('meta-sms');
    if (smsInfo && smsInfo.enabled) {
      smsEl.textContent =
        'Active (' +
        smsInfo.recipient_count +
        ' num' +
        (smsInfo.in_send_window === false ? ' · Quiet' : '') +
        ')';
      smsEl.className =
        'font-mono ' + (smsInfo.in_send_window === false ? 'text-amber-700' : 'text-emerald-700');
    } else {
      smsEl.textContent = 'Off (' + (smsInfo ? smsInfo.recipient_count : 0) + ' num)';
      smsEl.className = 'font-mono text-slate-500';
    }

    var alertLogLabel = document.getElementById('btn-alert-log-label');
    if (alertLogLabel) alertLogLabel.textContent = 'Alert Log';

    // KPIs
    var sensors = (st && st.sensors) || [];
    var active = sensors.filter(function (s) {
      return s.active;
    });
    var dryOrFault = active.filter(function (s) {
      return (
        s.moisture_sensor_present !== false &&
        s.sensor_mode !== 'none' &&
        (s.last_level === 'dry' || s.last_level === 'fault')
      );
    }).length;
    var lowBatCount = active.filter(function (s) {
      var batThresh = s.battery_alert_pct != null ? s.battery_alert_pct : 20;
      return (
        s.last_battery_pct !== null &&
        s.last_battery_pct !== undefined &&
        s.last_battery_pct <= batThresh
      );
    }).length;
    var totalAlerts = active.filter(function (s) {
      var isDry =
        s.moisture_sensor_present !== false &&
        s.sensor_mode !== 'none' &&
        (s.last_level === 'dry' || s.last_level === 'fault');
      var batThresh = s.battery_alert_pct != null ? s.battery_alert_pct : 20;
      var isLowBat =
        s.last_battery_pct !== null &&
        s.last_battery_pct !== undefined &&
        s.last_battery_pct <= batThresh;
      return isDry || isLowBat;
    }).length;
    var stale = active.filter(function (s) {
      return s.is_stale;
    }).length;
    var unregCount = (st && st.unregistered && st.unregistered.length) || 0;

    document.getElementById('kpi-active').textContent = active.length + ' / ' + sensors.length;
    document.getElementById('kpi-readings').textContent =
      ((st && st.db_stats && st.db_stats.readings_count) || 0) +
      ' stored readings · ' +
      ((st && st.db_stats && st.db_stats.db_size_kb) || 0) +
      ' KB';

    var alertsEl = document.getElementById('kpi-alerts');
    alertsEl.textContent = String(totalAlerts);
    alertsEl.className =
      'kpi-value font-mono tabular-nums ' + (totalAlerts > 0 ? 'text-rose-700' : 'text-emerald-700');
    var alertsSubEl = document.getElementById('kpi-alerts-sub');
    if (alertsSubEl) {
      alertsSubEl.textContent =
        totalAlerts > 0
          ? 'Dry/Fault: ' + dryOrFault + ' · Low Battery: ' + lowBatCount
          : 'Dry <= dry_alert_pct · Bat <= battery_alert_pct · < 0.40V';
    }

    var staleEl = document.getElementById('kpi-stale');
    staleEl.textContent = String(stale);
    staleEl.className =
      'kpi-value font-mono tabular-nums ' + (stale > 0 ? 'text-amber-700' : 'text-slate-900');

    document.getElementById('kpi-unreg').textContent = 'Missed wake window (' + unregCount + ' unregistered)';

    var workers = (st && st.workers) || {};
    var workerKeys = Object.keys(workers);
    var connectedCount = workerKeys.filter(function (k) {
      return workers[k] && workers[k].connected;
    }).length;
    document.getElementById('kpi-workers').textContent =
      connectedCount + ' / ' + (workerKeys.length || 6);

    var poolMs = st && st.last_analytics_duration_ms;
    document.getElementById('kpi-pool').textContent =
      'Pool: ' + (poolMs !== null && poolMs !== undefined ? poolMs + 'ms' : '--');

    // Row 2 Launcher Card summaries
    var batNodes = sensors.filter(function (s) {
      return s.last_battery_pct !== null && s.last_battery_pct !== undefined;
    });
    var batValEl = document.getElementById('launcher-bat-val');
    var batSubEl = document.getElementById('launcher-bat-sub');
    if (batValEl && batSubEl) {
      if (batNodes.length > 0) {
        var batAvg =
          batNodes.reduce(function (acc, s) {
            return acc + Number(s.last_battery_pct);
          }, 0) / batNodes.length;
        var minBatNode = batNodes.reduce(function (best, s) {
          return Number(s.last_battery_pct) < Number(best.last_battery_pct) ? s : best;
        }, batNodes[0]);
        batValEl.textContent = batAvg.toFixed(0) + '%';
        batValEl.className =
          'kpi-value font-mono tabular-nums ' +
          (Number(minBatNode.last_battery_pct) <= 20 ? 'text-rose-700' : 'text-slate-900');
        batSubEl.textContent =
          batNodes.length +
          ' node' +
          (batNodes.length === 1 ? '' : 's') +
          ' · Low: ' +
          Number(minBatNode.last_battery_pct).toFixed(0) +
          '% (' +
          minBatNode.friendly_name +
          ')';
      } else {
        batValEl.textContent = '--%';
        batValEl.className = 'kpi-value font-mono tabular-nums text-slate-900';
        batSubEl.textContent = 'No battery telemetry yet';
      }
    }

    var wifiNodes = sensors.filter(function (s) {
      return s.last_rssi_dbm !== null && s.last_rssi_dbm !== undefined;
    });
    var wifiValEl = document.getElementById('launcher-wifi-val');
    var wifiSubEl = document.getElementById('launcher-wifi-sub');
    if (wifiValEl && wifiSubEl) {
      if (wifiNodes.length > 0) {
        var wifiAvg = Math.round(
          wifiNodes.reduce(function (acc, s) {
            return acc + Number(s.last_rssi_dbm);
          }, 0) / wifiNodes.length
        );
        var weakNode = wifiNodes.reduce(function (best, s) {
          return Number(s.last_rssi_dbm) < Number(best.last_rssi_dbm) ? s : best;
        }, wifiNodes[0]);
        var wifiMeta = getRssiSignalMeta(wifiAvg);
        wifiValEl.textContent = wifiAvg + ' dBm';
        wifiValEl.className = 'kpi-value font-mono tabular-nums';
        wifiSubEl.textContent =
          wifiNodes.length +
          ' node' +
          (wifiNodes.length === 1 ? '' : 's') +
          ' (' +
          wifiMeta.label +
          ') · Min: ' +
          weakNode.last_rssi_dbm +
          ' dBm';
      } else {
        wifiValEl.textContent = '-- dBm';
        wifiValEl.className = 'kpi-value font-mono tabular-nums';
        wifiSubEl.textContent = 'No Wi-Fi signal telemetry yet';
      }
    }

    var tempNodes = sensors.filter(function (s) {
      return s.last_temp_f !== null && s.last_temp_f !== undefined;
    });
    var tempValEl = document.getElementById('launcher-temp-val');
    var tempSubEl = document.getElementById('launcher-temp-sub');
    if (tempValEl && tempSubEl) {
      if (tempNodes.length > 0) {
        var tempFAvg =
          tempNodes.reduce(function (acc, s) {
            return acc + Number(s.last_temp_f);
          }, 0) / tempNodes.length;
        var tempCAvg = (tempFAvg - 32) * (5 / 9);
        var minT = Math.min.apply(
          null,
          tempNodes.map(function (s) {
            return Number(s.last_temp_f);
          })
        );
        var maxT = Math.max.apply(
          null,
          tempNodes.map(function (s) {
            return Number(s.last_temp_f);
          })
        );
        tempValEl.textContent = tempFAvg.toFixed(1) + '°F';
        tempValEl.className =
          'kpi-value font-mono tabular-nums ' +
          (minT <= 35 || maxT >= 95 ? 'text-amber-700' : 'text-slate-900');
        tempSubEl.textContent =
          tempNodes.length === 1
            ? tempNodes[0].friendly_name + ' · ' + tempCAvg.toFixed(1) + '°C'
            : tempNodes.length +
              ' nodes · ' +
              minT.toFixed(1) +
              '–' +
              maxT.toFixed(1) +
              '°F (' +
              tempCAvg.toFixed(1) +
              '°C avg)';
      } else {
        tempValEl.textContent = '--°F';
        tempValEl.className = 'kpi-value font-mono tabular-nums';
        tempSubEl.textContent = 'No temperature telemetry yet';
      }
    }

    var lWorkersVal = document.getElementById('launcher-workers-val');
    var lWorkersSub = document.getElementById('launcher-workers-sub');
    if (lWorkersVal && lWorkersSub) {
      lWorkersVal.textContent = connectedCount + ' / ' + (workerKeys.length || 6);
      lWorkersSub.textContent =
        'Pool: ' + (poolMs !== null && poolMs !== undefined ? poolMs + 'ms' : '--');
    }

    var prefix = (st && st.topic_prefix) || 'tumi';
    document.getElementById('moisture-empty-sub').textContent =
      'Register an ESP32 node publishing to ' + prefix + '/+/moisture or click Test Reading above.';
    var batPrefixEl = document.getElementById('battery-topic-prefix');
    if (batPrefixEl) batPrefixEl.textContent = prefix;
    var batEmptyEl = document.getElementById('battery-empty-sub');
    if (batEmptyEl) {
      batEmptyEl.innerHTML =
        'Publish <span class="font-mono">battery_pct</span> / <span class="font-mono">battery_v</span> to <span class="font-mono">' +
        escapeHtml(prefix) +
        '/+/battery</span> (or include in moisture JSON) or click Test Reading above.';
    }
    var wifiPrefixEl = document.getElementById('wifi-topic-prefix');
    if (wifiPrefixEl) wifiPrefixEl.textContent = prefix;
    var wifiEmptyEl = document.getElementById('wifi-empty-sub');
    if (wifiEmptyEl) {
      wifiEmptyEl.innerHTML =
        'Publish <span class="font-mono">rssi_dbm</span> / <span class="font-mono">wifi_rssi</span> to <span class="font-mono">' +
        escapeHtml(prefix) +
        '/+/signal</span> or <span class="font-mono">' +
        escapeHtml(prefix) +
        '/+/moisture</span>, or click Check in Sensor Fleet.';
    }
    var tempPrefixEl = document.getElementById('temp-topic-prefix');
    if (tempPrefixEl) tempPrefixEl.textContent = prefix;
    var tempEmptyEl = document.getElementById('temp-empty-sub');
    if (tempEmptyEl) {
      tempEmptyEl.innerHTML =
        'Publish <span class="font-mono">temp_f</span> / <span class="font-mono">temp_c</span> to <span class="font-mono">' +
        escapeHtml(prefix) +
        '/+/temperature</span> or <span class="font-mono">' +
        escapeHtml(prefix) +
        '/+/moisture</span>, or click Test Reading above.';
    }

    renderClockAndMeta();
  }

  function renderUnregisteredSection() {
    var sec = document.getElementById('unregistered-section');
    var st = appState.data;
    var unreg = (st && st.unregistered) || [];
    if (!unreg.length) {
      sec.classList.add('hidden');
      sec.innerHTML = '';
      return;
    }
    var tz = st ? st.timezone : undefined;
    var prefix = (st && st.topic_prefix) || 'tumi';
    sec.innerHTML =
      '<div>' +
      '  <h2 class="unreg-title">Unregistered MQTT Nodes Detected (' +
      unreg.length +
      ')</h2>' +
      '  <p class="unreg-sub">Nodes publishing valid payloads to <span class="font-mono">' +
      escapeHtml(prefix) +
      '/+/moisture</span> can be added with 1 click.</p>' +
      '</div>' +
      '<div class="unreg-list">' +
      unreg
        .map(function (u) {
          var rssiPart =
            u.last_rssi_dbm !== null && u.last_rssi_dbm !== undefined
              ? escapeHtml(u.last_rssi_dbm + ' dBm (' + formatClock(u.last_seen_ts, tz, true) + ')')
              : '--';
          var netParts = [];
          if (u.ip_address) netParts.push(u.ip_address);
          if (u.node_name && u.node_name !== u.device_id) netParts.push(u.node_name);
          var netHtml = netParts.length
            ? '<span aria-hidden="true">·</span><span class="font-mono text-slate-700">' +
              escapeHtml(netParts.join(' · ')) +
              '</span>'
            : '';
          return (
            '<div class="unreg-row">' +
            '  <div class="unreg-meta">' +
            '    <strong class="font-mono text-slate-900">' +
            escapeHtml(u.device_id) +
            '</strong>' +
            '    <span aria-hidden="true">·</span>' +
            '    <span class="text-slate-600">' +
            escapeHtml(u.chip || 'ESP32') +
            '</span>' +
            netHtml +
            '    <span aria-hidden="true">·</span>' +
            '    <span class="font-mono tabular-nums">' +
            (u.last_voltage !== null && u.last_voltage !== undefined
              ? u.last_voltage.toFixed(3) + ' V'
              : '--') +
            '</span>' +
            '    <span aria-hidden="true">·</span>' +
            '    <span style="display:inline-flex;align-items:center;gap:6px;" class="font-mono tabular-nums">' +
            rssiPart +
            renderRssiStrengthBadge(u.last_rssi_dbm) +
            '    </span>' +
            '    <span aria-hidden="true">·</span>' +
            '    <span class="text-slate-500">' +
            escapeHtml(u.message_count) +
            ' msgs</span>' +
            '  </div>' +
            '  <button type="button" data-register-unreg="' +
            escapeHtml(u.device_id) +
            '" class="btn-cyan">Register Sensor</button>' +
            '</div>'
          );
        })
        .join('') +
      '</div>';
    sec.classList.remove('hidden');

    sec.querySelectorAll('button[data-register-unreg]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var devId = btn.getAttribute('data-register-unreg');
        var found = unreg.find(function (u) {
          return u.device_id === devId;
        });
        modals.openSensorModal({
          device_id: devId,
          friendly_name: devId,
          chip: (found && found.chip) || 'XIAO ESP32-S3',
          ip_address: (found && found.ip_address) || '',
          node_name: (found && found.node_name) || '',
          firmware_version: (found && found.firmware_version) || '',
        });
      });
    });
  }

  function renderMoistureChart() {
    var sensors = (appState.data && appState.data.sensors) || [];
    moistureChartCtrl.render({
      sensors: sensors,
      historyByDevice: appState.history,
      hiddenNodes: appState.hiddenNodes,
      sensorStyleMap: buildSensorStyleMap(sensors),
      metric: appState.metric,
      pctMetric: 'moisture_pct',
      pctField: 'moisture_pct',
      voltField: 'voltage',
      hours: appState.hours,
      zoomRange: appState.moistureZoom,
      sharedMaxTs: computeSharedMaxTs(),
      height: 440,
      yAutoScale: appState.moistureYAuto,
      yMinPct: 0,
      yMaxPct: 100,
      yMinVolt: 0.6,
      yMaxVolt: 2.8,
      skipNoSensor: true,
      timezone: appState.data ? appState.data.timezone : undefined,
    });
  }

  function renderBatteryChart() {
    var sensors = (appState.data && appState.data.sensors) || [];
    batteryChartCtrl.render({
      sensors: sensors,
      historyByDevice: appState.batteryHistory,
      hiddenNodes: appState.hiddenBatteryNodes,
      sensorStyleMap: buildSensorStyleMap(sensors),
      metric: appState.batteryMetric,
      pctMetric: 'battery_pct',
      pctField: 'battery_pct',
      voltField: 'battery_v',
      hours: appState.batteryHours,
      zoomRange: appState.batteryZoom,
      sharedMaxTs: computeSharedMaxTs(),
      height: 410,
      yAutoScale: appState.batteryYAuto,
      yMinPct: 0,
      yMaxPct: 100,
      yMinVolt: 3.2,
      yMaxVolt: 4.3,
      timezone: appState.data ? appState.data.timezone : undefined,
    });
  }

  function renderWifiChart() {
    var sensors = (appState.data && appState.data.sensors) || [];
    wifiChartCtrl.render({
      sensors: sensors,
      historyByDevice: appState.wifiHistory,
      hiddenNodes: appState.hiddenWifiNodes,
      sensorStyleMap: buildSensorStyleMap(sensors),
      metric: 'rssi_dbm',
      fieldKey: 'rssi_dbm',
      isPct: false,
      hours: appState.wifiHours,
      zoomRange: appState.wifiZoom,
      sharedMaxTs: computeSharedMaxTs(),
      height: 410,
      padL: 62,
      yAutoScale: appState.wifiYAuto,
      yMin: -100,
      yMax: -20,
      yTicks: [-100, -80, -60, -40, -20],
      yUnit: ' dBm',
      yDecimals: 0,
      timezone: appState.data ? appState.data.timezone : undefined,
    });
  }

  function renderTempChart() {
    var sensors = (appState.data && appState.data.sensors) || [];
    var isC = appState.tempMetric === 'temp_c';
    tempChartCtrl.render({
      sensors: sensors,
      historyByDevice: appState.tempHistory,
      hiddenNodes: appState.hiddenTempNodes,
      sensorStyleMap: buildSensorStyleMap(sensors),
      metric: appState.tempMetric,
      fieldKey: appState.tempMetric,
      isPct: false,
      hours: appState.tempHours,
      zoomRange: appState.tempZoom,
      sharedMaxTs: computeSharedMaxTs(),
      height: 410,
      padL: 56,
      yAutoScale: appState.tempYAuto,
      yMin: isC ? -5 : 20,
      yMax: isC ? 45 : 115,
      yTicks: isC ? [0, 10, 20, 30, 40] : [20, 40, 60, 80, 100],
      yUnit: isC ? '°C' : '°F',
      yDecimals: 0,
      timezone: appState.data ? appState.data.timezone : undefined,
    });
  }

  function renderZoneButtons() {
    var sensors = (appState.data && appState.data.sensors) || [];
    var zones = ['ALL'];
    sensors.forEach(function (x) {
      var z = x.zone || 'Garden';
      if (zones.indexOf(z) === -1) zones.push(z);
    });
    if (zones.indexOf(appState.zoneFilter) === -1) {
      appState.zoneFilter = 'ALL';
    }
    var key = zones.join('|') + '::' + appState.zoneFilter;
    if (key === appState.lastZonesKey) return;
    appState.lastZonesKey = key;

    var sel = document.getElementById('zone-filter-select');
    if (!sel) return;
    sel.innerHTML = zones
      .map(function (z) {
        return (
          '<option value="' +
          escapeHtml(z) +
          '"' +
          (appState.zoneFilter === z ? ' selected' : '') +
          '>' +
          escapeHtml(z) +
          '</option>'
        );
      })
      .join('');
    sel.value = appState.zoneFilter;
  }

  function renderFleetTable() {
    renderZoneButtons();
    var container = document.getElementById('fleet-body');
    if (appState.loading) {
      container.innerHTML = '<div class="table-loading">Loading sensor telemetry...</div>';
      return;
    }

    var st = appState.data;
    var tz = st ? st.timezone : undefined;
    var list = (st && st.sensors) || [];
    var q = appState.searchText.trim().toLowerCase();
    var filtered = list.filter(function (s) {
      if (appState.zoneFilter !== 'ALL' && s.zone !== appState.zoneFilter) return false;
      if (
        q &&
        (
          s.device_id +
          ' ' +
          s.friendly_name +
          ' ' +
          s.zone +
          ' ' +
          s.chip +
          ' ' +
          (s.ip_address || '') +
          ' ' +
          (s.node_name || '') +
          ' ' +
          (s.firmware_version || '')
        )
          .toLowerCase()
          .indexOf(q) === -1
      ) {
        return false;
      }
      return true;
    });

    if (filtered.length === 0) {
      container.innerHTML =
        '<div class="table-empty">' +
        '  <p class="empty-title">No sensors match the current filter</p>' +
        '  <button type="button" id="empty-register-sensor-btn" class="btn-primary">Register First Sensor</button>' +
        '</div>';
      document
        .getElementById('empty-register-sensor-btn')
        .addEventListener('click', function () {
          modals.openSensorModal();
        });
      return;
    }

    var rowsHtml = filtered
      .map(function (s) {
        var dryCooldownLeft = s.sms_cooldown_remaining_s != null ? s.sms_cooldown_remaining_s : 0;
        var batCooldownLeft = s.battery_sms_cooldown_remaining_s != null ? s.battery_sms_cooldown_remaining_s : 0;
        var batThresh = s.battery_alert_pct != null ? s.battery_alert_pct : 20;
        var batPct = s.last_battery_pct;
        var batTone =
          batPct === null || batPct === undefined
            ? 'text-slate-400'
            : batPct <= batThresh
            ? 'text-rose-700 font-semibold'
            : batPct <= batThresh + 15
            ? 'text-amber-700 font-semibold'
            : 'text-emerald-700 font-semibold';

        var tempF = s.last_temp_f;
        var tempC = s.last_temp_c;
        var tempTone =
          tempF === null || tempF === undefined
            ? 'text-slate-400'
            : tempF <= 39 || tempF >= 92
            ? 'text-amber-700 font-semibold'
            : tempF >= 55 && tempF <= 85
            ? 'text-emerald-700 font-semibold'
            : 'text-slate-800 font-semibold';

        var rssiTs =
          s.last_rssi_ts || (s.last_rssi_dbm !== null && s.last_rssi_dbm !== undefined ? s.last_ts : null);
        var rssiAge =
          s.last_rssi_age_seconds !== undefined && s.last_rssi_age_seconds !== null
            ? s.last_rssi_age_seconds
            : rssiTs
            ? Math.max(0, Math.floor(appState.nowMs / 1000) - rssiTs)
            : null;
        var isChecking = appState.checkingRssiId === s.device_id;
        var rssiTone =
          s.last_rssi_dbm === null || s.last_rssi_dbm === undefined
            ? 'text-slate-400'
            : getRssiSignalMeta(s.last_rssi_dbm).textClass;

        var dryRate = s.analytics && s.analytics.drying_rate_pct_per_hr;
        var dryRateStr =
          dryRate !== null && dryRate !== undefined
            ? (dryRate > 0 ? '+' : '') + dryRate.toFixed(2) + '%/h'
            : '--';

        var isResettingCooldown = appState.resettingCooldownId === s.device_id;
        var dryCooldownClass = dryCooldownLeft > 0 ? 'text-amber-700 font-semibold' : 'text-emerald-700';
        var dryCooldownLabel = dryCooldownLeft > 0 ? formatCooldownRemaining(dryCooldownLeft) : 'Ready';
        var batCooldownClass = batCooldownLeft > 0 ? 'text-amber-700 font-semibold' : 'text-emerald-700';
        var batCooldownLabel = batCooldownLeft > 0 ? formatCooldownRemaining(batCooldownLeft) : 'Ready';
        var isNoSensor =
          s.last_level === 'no_sensor' ||
          s.sensor_mode === 'none' ||
          s.moisture_sensor_present === false;
        var stateLabel =
          s.state_label ||
          (isNoSensor ? 'No moisture sensor' : s.is_stale ? 'STALE' : s.last_level || 'WAIT');
        var stateCellTitle = s.diag_reason
          ? ' title="' + escapeHtml(s.diag_reason) + '"'
          : '';
        var stateCellHtml = isNoSensor
          ? '<span class="state-badge-nosensor"' + stateCellTitle + '>' + escapeHtml(stateLabel) + '</span>'
          : escapeHtml(stateLabel);

        var netIpHtml = s.ip_address
          ? escapeHtml(s.ip_address)
          : '<span class="text-slate-400">--</span>';
        var netHostStr = s.node_name
          ? s.node_name
          : s.ip_address
          ? s.device_id
          : 'Not reported';
        var fwStr = String(s.firmware_version || '').trim();
        var fwHtml = fwStr
          ? '<span class="fw-badge font-mono" title="Firmware reported by ' +
            escapeHtml(s.device_id) +
            '">' +
            escapeHtml(fwStr.charAt(0).toLowerCase() === 'v' ? fwStr : 'v' + fwStr) +
            '</span>'
          : '<span class="text-slate-400 font-mono" title="Update &amp; flash node firmware to report version">--</span>';

        return (
          '<tr class="' +
          (!s.active ? 'is-inactive' : '') +
          '">' +
          '  <td>' +
          '    <div class="font-medium text-slate-900">' +
          escapeHtml(s.friendly_name) +
          (s.keep_awake
            ? '<span class="badge-keep-awake" title="Retained deep_sleep=OFF maintenance hold active">Awake Hold</span>'
            : '') +
          (!s.active
            ? '<span class="badge-paused" title="Monitoring paused — watchdog &amp; SMS alerts silenced">Paused</span>'
            : '') +
          '</div>' +
          '    <div class="node-sub font-mono">' +
          escapeHtml(s.device_id + ' · ' + s.zone + ' · ' + s.chip) +
          '</div>' +
          '  </td>' +
          '  <td class="whitespace-nowrap">' +
          '    <div class="font-mono tabular-nums text-slate-800" style="font-size:12px;">' +
          netIpHtml +
          '</div>' +
          '    <div class="node-sub font-mono">' +
          escapeHtml(netHostStr) +
          '</div>' +
          '  </td>' +
          '  <td class="whitespace-nowrap">' +
          fwHtml +
          '  </td>' +
          '  <td class="text-right font-mono tabular-nums font-semibold text-slate-900">' +
          (!isNoSensor && s.last_moisture_pct !== null && s.last_moisture_pct !== undefined
            ? s.last_moisture_pct.toFixed(1) + '%'
            : '--') +
          '</td>' +
          '  <td class="text-right font-mono tabular-nums text-slate-700 whitespace-nowrap">' +
          (s.last_voltage !== null && s.last_voltage !== undefined
            ? s.last_voltage.toFixed(3) + ' V'
            : '--') +
          '</td>' +
          '  <td class="text-right font-mono tabular-nums" title="Low-battery alert threshold: &lt;= ' +
          escapeHtml(batThresh) +
          '%">' +
          '    <div class="' +
          batTone +
          '">' +
          (batPct !== null && batPct !== undefined ? batPct.toFixed(0) + '%' : '--') +
          '</div>' +
          (s.last_battery_v !== null && s.last_battery_v !== undefined
            ? '<div class="bat-volt-sub">' + s.last_battery_v.toFixed(2) + 'V</div>'
            : '') +
          '  </td>' +
          '  <td class="text-right font-mono tabular-nums whitespace-nowrap">' +
          '    <div class="' +
          tempTone +
          '">' +
          (tempF !== null && tempF !== undefined ? Number(tempF).toFixed(1) + '°F' : '--') +
          '</div>' +
          (tempC !== null && tempC !== undefined
            ? '<div class="temp-val-sub">' + Number(tempC).toFixed(1) + '°C</div>'
            : '') +
          '  </td>' +
          '  <td class="state-cell ' +
          levelTextClass(isNoSensor ? 'no_sensor' : s.last_level, s.is_stale) +
          '"' +
          (!isNoSensor ? stateCellTitle : '') +
          '>' +
          stateCellHtml +
          '</td>' +
          '  <td class="text-right font-mono tabular-nums text-slate-700">' +
          escapeHtml(dryRateStr) +
          '</td>' +
          '  <td class="whitespace-nowrap">' +
          '    <div class="rssi-row">' +
          '      <span class="font-mono tabular-nums ' +
          rssiTone +
          '">' +
          (s.last_rssi_dbm !== null && s.last_rssi_dbm !== undefined ? s.last_rssi_dbm + ' dBm' : '--') +
          '</span>' +
          '      <button type="button" data-check-rssi="' +
          escapeHtml(s.device_id) +
          '"' +
          (isChecking || !s.active ? ' disabled' : '') +
          ' title="Request current Wi-Fi RSSI (MQTT /rssi_request with HTTP :80 fallback)" class="btn-check-rssi">' +
          '<span style="display:inline-flex;' +
          (isChecking ? 'animation:spin 1s linear infinite;' : '') +
          '">' +
          ICON_REFRESH_SM +
          '</span>' +
          (isChecking ? 'Checking...' : 'Check') +
          '</button>' +
          renderRssiStrengthBadge(s.last_rssi_dbm) +
          '    </div>' +
          '    <div class="rssi-sub font-mono tabular-nums">' +
          (rssiTs
            ? escapeHtml(formatClock(rssiTs, tz, true) + ' · ' + formatRelativeAge(rssiAge))
            : 'No signal yet') +
          '</div>' +
          '  </td>' +
          '  <td class="text-right font-mono tabular-nums text-slate-600">' +
          escapeHtml(formatRelativeAge(s.age_seconds)) +
          '</td>' +
          '  <td class="whitespace-nowrap">' +
          '    <div style="display:flex;align-items:center;gap:6px;font-size:11px;">' +
          '      <span class="font-mono tabular-nums text-slate-600">Dry: ' +
          (s.last_dry_sms_ts ? escapeHtml(formatClock(s.last_dry_sms_ts, tz)) : 'Never') +
          '</span>' +
          '      <span class="font-mono tabular-nums ' +
          dryCooldownClass +
          '">' +
          escapeHtml(dryCooldownLabel) +
          '</span>' +
          (dryCooldownLeft > 0
            ? '<button type="button" data-fleet-reset="' +
              escapeHtml(s.device_id) +
              '" data-reset-type="dry"' +
              (isResettingCooldown ? ' disabled' : '') +
              ' class="btn-cooldown-reset">' +
              (isResettingCooldown ? '...' : 'Reset') +
              '</button>'
            : '') +
          '    </div>' +
          '    <div style="display:flex;align-items:center;gap:6px;margin-top:2px;font-size:11px;">' +
          '      <span class="font-mono tabular-nums text-slate-600">Bat: ' +
          (s.last_battery_sms_ts ? escapeHtml(formatClock(s.last_battery_sms_ts, tz)) : 'Never') +
          '</span>' +
          '      <span class="font-mono tabular-nums ' +
          batCooldownClass +
          '">' +
          escapeHtml(batCooldownLabel) +
          '</span>' +
          (batCooldownLeft > 0
            ? '<button type="button" data-fleet-reset="' +
              escapeHtml(s.device_id) +
              '" data-reset-type="battery"' +
              (isResettingCooldown ? ' disabled' : '') +
              ' class="btn-cooldown-reset">' +
              (isResettingCooldown ? '...' : 'Reset') +
              '</button>'
            : '') +
          '    </div>' +
          '  </td>' +
          '  <td class="text-right whitespace-nowrap">' +
          '    <button type="button" data-actions-menu="' +
          escapeHtml(s.device_id) +
          '" aria-haspopup="menu" aria-expanded="' +
          (appState.openActionsDeviceId === s.device_id ? 'true' : 'false') +
          '" class="actions-dropdown-btn' +
          (appState.openActionsDeviceId === s.device_id ? ' is-open' : '') +
          '"><span>Actions</span>' +
          ICON_CHEVRON_DOWN_SM +
          '</button>' +
          '  </td>' +
          '</tr>'
        );
      })
      .join('');

    container.innerHTML =
      '<div class="table-scroll" id="fleet-table-scroll">' +
      '  <table class="fleet-table">' +
      '    <thead>' +
      '      <tr>' +
      '        <th>Node / Zone</th>' +
      '        <th>IP / Node</th>' +
      '        <th>Firmware</th>' +
      '        <th class="text-right">Moisture</th>' +
      '        <th class="text-right">Voltage</th>' +
      '        <th class="text-right">Battery</th>' +
      '        <th class="text-right">Temp</th>' +
      '        <th>State</th>' +
      '        <th class="text-right">Dry Rate</th>' +
      '        <th>Wi-Fi RSSI</th>' +
      '        <th class="text-right">Seen</th>' +
      '        <th>SMS / Cooldown</th>' +
      '        <th class="text-right">Actions</th>' +
      '      </tr>' +
      '    </thead>' +
      '    <tbody>' +
      rowsHtml +
      '    </tbody>' +
      '  </table>' +
      '</div>';

    var scrollWrap = document.getElementById('fleet-table-scroll');
    if (scrollWrap) {
      scrollWrap.addEventListener('scroll', closeActionsMenu, { passive: true });
    }

    container.querySelectorAll('button[data-check-rssi]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        handleCheckSensorRssi(btn.getAttribute('data-check-rssi'));
      });
    });

    container.querySelectorAll('button[data-fleet-reset]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        handleResetSensorCooldown(
          btn.getAttribute('data-fleet-reset'),
          btn.getAttribute('data-reset-type') || 'all'
        );
      });
    });

    container.querySelectorAll('button[data-actions-menu]').forEach(function (btn) {
      btn.addEventListener('click', function (e) {
        e.stopPropagation();
        var devId = btn.getAttribute('data-actions-menu');
        if (appState.openActionsDeviceId === devId) {
          closeActionsMenu();
          return;
        }
        var row = list.find(function (r) {
          return r.device_id === devId;
        });
        if (row) {
          openActionsMenuForRow(row, btn);
        }
      });
    });
  }

  function closeTopActionMenu() {
    var btn = document.getElementById('btn-top-action');
    var menu = document.getElementById('top-action-menu');
    if (menu) menu.classList.add('hidden');
    if (btn) {
      btn.classList.remove('is-open');
      btn.setAttribute('aria-expanded', 'false');
    }
  }

  function toggleTopActionMenu() {
    var btn = document.getElementById('btn-top-action');
    var menu = document.getElementById('top-action-menu');
    if (!btn || !menu) return;
    var opening = menu.classList.contains('hidden');
    if (opening) {
      closeActionsMenu();
      menu.classList.remove('hidden');
      btn.classList.add('is-open');
      btn.setAttribute('aria-expanded', 'true');
    } else {
      closeTopActionMenu();
    }
  }

  function closeActionsMenu() {
    appState.openActionsDeviceId = null;
    var portal = document.getElementById('fleet-actions-portal');
    if (portal) {
      portal.classList.add('hidden');
      portal.innerHTML = '';
    }
    document.querySelectorAll('button[data-actions-menu].is-open').forEach(function (btn) {
      btn.classList.remove('is-open');
      btn.setAttribute('aria-expanded', 'false');
    });
  }

  function openActionsMenuForRow(row, anchorBtn) {
    closeTopActionMenu();
    var portal = document.getElementById('fleet-actions-portal');
    if (!portal || !anchorBtn) return;

    document.querySelectorAll('button[data-actions-menu].is-open').forEach(function (btn) {
      btn.classList.remove('is-open');
      btn.setAttribute('aria-expanded', 'false');
    });

    appState.openActionsDeviceId = row.device_id;
    anchorBtn.classList.add('is-open');
    anchorBtn.setAttribute('aria-expanded', 'true');

    portal.innerHTML =
      '<div class="actions-menu-group-label">Live Device</div>' +
      '<button type="button" data-portal-action="open-url" class="actions-menu-item" role="menuitem">' +
      ICON_GLOBE_SM +
      '<span>Open URL (Web UI)</span></button>' +
      '<button type="button" data-portal-action="system-log" class="actions-menu-item" role="menuitem">' +
      ICON_TERM_SM +
      '<span>System Log (ESP32)</span></button>' +
      '<button type="button" data-portal-action="read-now" class="actions-menu-item" role="menuitem">' +
      ICON_PULSE_SM +
      '<span>Force Reading</span></button>' +
      '<button type="button" data-portal-action="check-rssi" class="actions-menu-item" role="menuitem">' +
      ICON_WIFI_SM +
      '<span>Check Signal</span></button>' +
      '<button type="button" data-portal-action="restart" class="actions-menu-item is-warn" role="menuitem">' +
      ICON_RESTART_SM +
      '<span>Restart ESP32</span></button>' +
      '<div class="actions-menu-sep"></div>' +
      '<div class="actions-menu-group-label">Power &amp; Sleep</div>' +
      '<button type="button" data-portal-action="keep-awake" class="actions-menu-item' +
      (row.keep_awake ? ' is-active-hold' : '') +
      '" role="menuitem">' +
      ICON_SUN_SM +
      '<span>' +
      (row.keep_awake ? 'Keep Awake: ON (Disable)' : 'Keep Awake (Hold)') +
      '</span></button>' +
      '<button type="button" data-portal-action="sleep-now" class="actions-menu-item" role="menuitem">' +
      ICON_MOON_SM +
      '<span>Sleep Now</span></button>' +
      '<div class="actions-menu-sep"></div>' +
      '<div class="actions-menu-group-label">Monitor &amp; Config</div>' +
      '<button type="button" data-portal-action="app-log" class="actions-menu-item" role="menuitem">' +
      ICON_TERM_SM +
      '<span>App Log (Node)</span></button>' +
      '<button type="button" data-portal-action="calibrate" class="actions-menu-item" role="menuitem">' +
      ICON_SLIDERS_SM +
      '<span>Capture Calibration Point</span></button>' +
      '<button type="button" data-portal-action="toggle-active" class="actions-menu-item" role="menuitem">' +
      (row.active ? ICON_PAUSE_SM : ICON_PLAY_SM) +
      '<span>' +
      (row.active ? 'Pause Monitoring' : 'Resume Monitoring') +
      '</span></button>' +
      '<button type="button" data-portal-action="reset-cooldown" class="actions-menu-item" role="menuitem">' +
      ICON_BELL_OFF_SM +
      '<span>Reset Alert Cooldowns</span></button>' +
      '<button type="button" data-portal-action="view-yaml" class="actions-menu-item" role="menuitem">' +
      ICON_FILE_SM +
      '<span>View / Download YAML</span></button>' +
      '<div class="actions-menu-sep"></div>' +
      '<div class="actions-menu-group-label">Lifecycle</div>' +
      '<button type="button" data-portal-action="flash" class="actions-menu-item is-flash" role="menuitem">' +
      ICON_ZAP_SM +
      '<span>Flash Firmware</span></button>' +
      '<button type="button" data-portal-action="edit" class="actions-menu-item" role="menuitem">' +
      ICON_EDIT_SM +
      '<span>Edit Sensor</span></button>' +
      '<div class="actions-menu-sep"></div>' +
      '<button type="button" data-portal-action="delete" class="actions-menu-item is-danger" role="menuitem">' +
      ICON_TRASH_SM +
      '<span>Delete Sensor</span></button>';

    portal.style.visibility = 'hidden';
    portal.classList.remove('hidden');

    var btnRect = anchorBtn.getBoundingClientRect();
    var menuRect = portal.getBoundingClientRect();
    var left = Math.max(8, Math.min(global.innerWidth - menuRect.width - 8, btnRect.right - menuRect.width));
    var top = btnRect.bottom + 4;
    if (top + menuRect.height > global.innerHeight - 8) {
      top = Math.max(8, global.innerHeight - menuRect.height - 8);
    }
    portal.style.left = Math.round(left) + 'px';
    portal.style.top = Math.round(top) + 'px';
    portal.style.visibility = 'visible';

    portal.querySelector('[data-portal-action="open-url"]').addEventListener('click', function () {
      closeActionsMenu();
      handleOpenDeviceUrl(row);
    });
    portal.querySelector('[data-portal-action="system-log"]').addEventListener('click', function () {
      closeActionsMenu();
      modals.openSystemLogsModal(row);
    });
    portal.querySelector('[data-portal-action="read-now"]').addEventListener('click', function () {
      closeActionsMenu();
      handleForceReading(row);
    });
    portal.querySelector('[data-portal-action="check-rssi"]').addEventListener('click', function () {
      closeActionsMenu();
      handleCheckSensorRssi(row.device_id, true);
    });
    portal.querySelector('[data-portal-action="restart"]').addEventListener('click', function () {
      closeActionsMenu();
      handleRestartDevice(row);
    });
    portal.querySelector('[data-portal-action="keep-awake"]').addEventListener('click', function () {
      closeActionsMenu();
      handleToggleKeepAwake(row);
    });
    portal.querySelector('[data-portal-action="sleep-now"]').addEventListener('click', function () {
      closeActionsMenu();
      handleSleepNow(row);
    });
    portal.querySelector('[data-portal-action="app-log"]').addEventListener('click', function () {
      closeActionsMenu();
      modals.openAppLogsModal(row.device_id);
    });
    portal.querySelector('[data-portal-action="calibrate"]').addEventListener('click', function () {
      closeActionsMenu();
      modals.openCalibrateModal(row, function (sensorObj, onVoltCb) {
        handleForceReading(sensorObj, onVoltCb);
      });
    });
    portal.querySelector('[data-portal-action="toggle-active"]').addEventListener('click', function () {
      closeActionsMenu();
      handleToggleActive(row);
    });
    portal.querySelector('[data-portal-action="reset-cooldown"]').addEventListener('click', function () {
      closeActionsMenu();
      handleResetSensorCooldown(row.device_id, 'all');
    });
    portal.querySelector('[data-portal-action="view-yaml"]').addEventListener('click', function () {
      closeActionsMenu();
      modals.openYamlViewerModal(row, function (opts) {
        modals.openFlashModal(opts);
      });
    });
    portal.querySelector('[data-portal-action="flash"]').addEventListener('click', function () {
      closeActionsMenu();
      modals.openFlashModal({ sensor: row });
    });
    portal.querySelector('[data-portal-action="edit"]').addEventListener('click', function () {
      closeActionsMenu();
      modals.openSensorModal(row);
    });
    portal.querySelector('[data-portal-action="delete"]').addEventListener('click', function () {
      closeActionsMenu();
      handleDeleteSensor(row.device_id);
    });
  }

  function renderWorkersGrid() {
    var grid = document.getElementById('workers-grid');
    var workers = (appState.data && appState.data.workers) || {};
    grid.innerHTML = Object.keys(workers)
      .map(function (name) {
        var info = workers[name] || {};
        return (
          '<div class="worker-card">' +
          '  <div>' +
          '    <div class="font-mono font-semibold text-slate-800">' +
          escapeHtml(name) +
          '</div>' +
          (info.error ? '<div class="worker-error">' + escapeHtml(info.error) + '</div>' : '') +
          '  </div>' +
          '  <span class="font-mono font-semibold ' +
          (info.connected ? 'text-emerald-700' : 'text-amber-700') +
          '">' +
          (info.connected ? 'RUNNING' : 'IDLE / ERR') +
          '</span>' +
          '</div>'
        );
      })
      .join('');
  }

  function renderAll() {
    renderHeaderToolbarKpis();
    renderUnregisteredSection();
    renderMoistureChart();
    renderBatteryChart();
    renderWifiChart();
    renderTempChart();
    renderFleetTable();
    renderWorkersGrid();
  }

  function bindStaticControls() {
    var topActionBtn = document.getElementById('btn-top-action');
    if (topActionBtn) {
      topActionBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        toggleTopActionMenu();
      });
    }
    document.getElementById('btn-text-alerts').addEventListener('click', function () {
      closeTopActionMenu();
      modals.openSmsModal();
    });
    document.getElementById('btn-alert-log').addEventListener('click', function () {
      closeTopActionMenu();
      modals.openAlertLogsModal();
    });
    var appLogBtn = document.getElementById('btn-app-log');
    if (appLogBtn) {
      appLogBtn.addEventListener('click', function () {
        closeTopActionMenu();
        modals.openAppLogsModal('ALL');
      });
    }
    document.getElementById('btn-flash-firmware').addEventListener('click', function () {
      closeTopActionMenu();
      modals.openFlashModal();
    });
    var actionAddBtn = document.getElementById('btn-action-add-sensor');
    if (actionAddBtn) {
      actionAddBtn.addEventListener('click', function () {
        closeTopActionMenu();
        modals.openSensorModal();
      });
    }
    var actionParmsBtn = document.getElementById('btn-action-parms');
    if (actionParmsBtn) {
      actionParmsBtn.addEventListener('click', function () {
        closeTopActionMenu();
        modals.openParmsModal();
      });
    }
    var actionDocsBtn = document.getElementById('btn-action-docs');
    if (actionDocsBtn) {
      actionDocsBtn.addEventListener('click', function () {
        closeTopActionMenu();
        modals.openDocsModal();
      });
    }
    var actionRefreshBtn = document.getElementById('btn-action-refresh');
    if (actionRefreshBtn) {
      actionRefreshBtn.addEventListener('click', function () {
        closeTopActionMenu();
        fetchAll();
      });
    }
    document.getElementById('btn-apply-restart').addEventListener('click', handleRestartEngine);
    document.getElementById('btn-test-reading').addEventListener('click', function () {
      closeTopActionMenu();
      handleSimulateTick();
    });

    var mHoursSel = document.getElementById('m-hours-select');
    if (mHoursSel) {
      mHoursSel.value = String(appState.hours);
      mHoursSel.addEventListener('change', function (e) {
        appState.moistureZoom = null;
        appState.hours = Number(e.target.value) || 24;
        renderMoistureChart();
        fetchAll();
      });
    }

    var mMetricGrp = document.getElementById('m-metric-group');
    mMetricGrp.querySelectorAll('button[data-metric]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        mMetricGrp.querySelectorAll('button[data-metric]').forEach(function (b) {
          b.classList.remove('active');
        });
        btn.classList.add('active');
        appState.metric = btn.getAttribute('data-metric');
        renderMoistureChart();
      });
    });

    var bHoursSel = document.getElementById('b-hours-select');
    if (bHoursSel) {
      bHoursSel.value = String(appState.batteryHours);
      bHoursSel.addEventListener('change', function (e) {
        appState.batteryZoom = null;
        appState.batteryHours = Number(e.target.value) || 24;
        renderBatteryChart();
        fetchAll();
      });
    }

    var bMetricGrp = document.getElementById('b-metric-group');
    bMetricGrp.querySelectorAll('button[data-metric]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        bMetricGrp.querySelectorAll('button[data-metric]').forEach(function (b) {
          b.classList.remove('active');
        });
        btn.classList.add('active');
        appState.batteryMetric = btn.getAttribute('data-metric');
        renderBatteryChart();
      });
    });

    var wHoursSel = document.getElementById('w-hours-select');
    if (wHoursSel) {
      wHoursSel.value = String(appState.wifiHours);
      wHoursSel.addEventListener('change', function (e) {
        appState.wifiZoom = null;
        appState.wifiHours = Number(e.target.value) || 24;
        renderWifiChart();
        fetchAll();
      });
    }

    var tHoursSel = document.getElementById('t-hours-select');
    if (tHoursSel) {
      tHoursSel.value = String(appState.tempHours);
      tHoursSel.addEventListener('change', function (e) {
        appState.tempZoom = null;
        appState.tempHours = Number(e.target.value) || 24;
        renderTempChart();
        fetchAll();
      });
    }

    var tMetricGrp = document.getElementById('t-metric-group');
    if (tMetricGrp) {
      tMetricGrp.querySelectorAll('button[data-metric]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          tMetricGrp.querySelectorAll('button[data-metric]').forEach(function (b) {
            b.classList.remove('active');
          });
          btn.classList.add('active');
          appState.tempMetric = btn.getAttribute('data-metric');
          renderTempChart();
        });
      });
    }

    function bindYScaleToggle(btnId, stateKey, renderFn) {
      var btn = document.getElementById(btnId);
      if (!btn) return;
      btn.addEventListener('click', function () {
        appState[stateKey] = !appState[stateKey];
        btn.classList.toggle('active', !!appState[stateKey]);
        btn.setAttribute('aria-pressed', appState[stateKey] ? 'true' : 'false');
        renderFn();
      });
    }

    bindYScaleToggle('m-yscale-btn', 'moistureYAuto', renderMoistureChart);
    bindYScaleToggle('b-yscale-btn', 'batteryYAuto', renderBatteryChart);
    bindYScaleToggle('w-yscale-btn', 'wifiYAuto', renderWifiChart);
    bindYScaleToggle('t-yscale-btn', 'tempYAuto', renderTempChart);

    var launcherMap = {
      'launcher-battery': { modalId: 'battery-chart-modal-backdrop', onOpen: renderBatteryChart },
      'launcher-wifi': { modalId: 'wifi-chart-modal-backdrop', onOpen: renderWifiChart },
      'launcher-temp': { modalId: 'temp-chart-modal-backdrop', onOpen: renderTempChart },
      'launcher-workers': { modalId: 'workers-modal-backdrop', onOpen: renderWorkersGrid },
    };

    function openTelemetryModal(modalId, onOpenCb) {
      var el = document.getElementById(modalId);
      if (!el) return;
      el.classList.remove('hidden');
      if (typeof onOpenCb === 'function') {
        onOpenCb();
        if (typeof global.requestAnimationFrame === 'function') {
          global.requestAnimationFrame(onOpenCb);
        }
      }
    }

    function closeAllTelemetryModals() {
      Object.keys(launcherMap).forEach(function (btnId) {
        var el = document.getElementById(launcherMap[btnId].modalId);
        if (el) el.classList.add('hidden');
      });
    }

    Object.keys(launcherMap).forEach(function (btnId) {
      var btn = document.getElementById(btnId);
      var cfg = launcherMap[btnId];
      if (btn) {
        btn.addEventListener('click', function () {
          closeAllTelemetryModals();
          openTelemetryModal(cfg.modalId, cfg.onOpen);
        });
      }
      var backdropEl = document.getElementById(cfg.modalId);
      if (backdropEl) {
        backdropEl.addEventListener('click', function (e) {
          if (e.target === backdropEl) {
            backdropEl.classList.add('hidden');
          }
        });
      }
    });

    document.querySelectorAll('button[data-close-modal]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var id = btn.getAttribute('data-close-modal');
        var el = id ? document.getElementById(id) : null;
        if (el) el.classList.add('hidden');
      });
    });

    var zoneSel = document.getElementById('zone-filter-select');
    if (zoneSel) {
      zoneSel.addEventListener('change', function (e) {
        appState.zoneFilter = e.target.value || 'ALL';
        appState.lastZonesKey = '';
        renderFleetTable();
      });
    }

    document.getElementById('fleet-search-input').addEventListener('input', function (e) {
      appState.searchText = e.target.value;
      renderFleetTable();
    });

    document.addEventListener('click', function (e) {
      var topWrap = document.querySelector('.top-action-dropdown');
      if (topWrap && (!e.target || !topWrap.contains(e.target))) {
        closeTopActionMenu();
      }
      if (!appState.openActionsDeviceId) return;
      var portal = document.getElementById('fleet-actions-portal');
      if (portal && portal.contains(e.target)) return;
      if (e.target && e.target.closest && e.target.closest('button[data-actions-menu]')) return;
      closeActionsMenu();
    });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        closeTopActionMenu();
        closeAllTelemetryModals();
        if (appState.openActionsDeviceId) closeActionsMenu();
      }
    });

    global.addEventListener('resize', function () {
      closeTopActionMenu();
      if (appState.openActionsDeviceId) closeActionsMenu();
    });
  }

  function init() {
    bindStaticControls();
    renderClockAndMeta();
    global.setInterval(function () {
      appState.nowMs = Date.now();
      renderClockAndMeta();
    }, 1000);
    fetchAll();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})(window);
