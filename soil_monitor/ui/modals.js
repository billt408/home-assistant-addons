(function (global) {
  'use strict';

  function escapeHtml(raw) {
    return String(raw == null ? '' : raw)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatClock(ts, timeZone, withSeconds) {
    var opts = {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    };
    if (withSeconds) opts.second = '2-digit';
    try {
      if (timeZone) {
        return new Date(ts * 1000).toLocaleString(undefined, Object.assign({}, opts, { timeZone: timeZone }));
      }
      return new Date(ts * 1000).toLocaleString(undefined, opts);
    } catch (_err) {
      return new Date(ts * 1000).toLocaleString(undefined, opts);
    }
  }

  function formatLiveDateTime(ms, timeZone) {
    var opts = {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    };
    try {
      if (timeZone) {
        return new Date(ms).toLocaleString(undefined, Object.assign({}, opts, { timeZone: timeZone }));
      }
      return new Date(ms).toLocaleString(undefined, opts);
    } catch (_err) {
      return new Date(ms).toLocaleString(undefined, opts);
    }
  }

  function formatCooldownRemaining(seconds) {
    if (!seconds || seconds <= 0) return 'Ready';
    if (seconds < 60) return Math.ceil(seconds) + 's left';
    var totalMins = Math.ceil(seconds / 60);
    if (totalMins < 60) return totalMins + 'm left';
    var hrs = Math.floor(seconds / 3600);
    var mins = Math.floor((seconds % 3600) / 60);
    return mins > 0 ? hrs + 'h ' + mins + 'm left' : hrs + 'h left';
  }

  function splitSendWindow(win) {
    var parts = String(win || '09:00-19:00').split('-');
    var norm = function (v, fb) {
      return v && /^\d{2}:\d{2}$/.test(v.trim()) ? v.trim() : fb;
    };
    return [norm(parts[0], '09:00'), norm(parts[1], '19:00')];
  }

  var ICON_X =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 6 6 18"></path><path d="m6 6 12 12"></path></svg>';
  var ICON_FILE =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#0e7490" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"></path><path d="M14 2v4a2 2 0 0 0 2 2h4"></path><path d="M10 12.5 8 15l2 2.5"></path><path d="m14 12.5 2 2.5-2 2.5"></path></svg>';
  var ICON_BOOK =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#0e7490" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 7v14"></path><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"></path></svg>';
  var ICON_MSG =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#0e7490" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>';
  var ICON_SCROLL =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#0e7490" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 17V5a2 2 0 0 0-2-2H4"></path><path d="M8 21h12a2 2 0 0 0 2-2v-1a1 1 0 0 0-1-1H11a1 1 0 0 0-1 1v1a2 2 0 1 1-4 0V5a2 2 0 1 0-4 0v2a1 1 0 0 0 1 1h3"></path></svg>';
  var ICON_TRASH =
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"></path><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"></path><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"></path></svg>';
  var ICON_REFRESH =
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"></path><path d="M21 3v5h-5"></path><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"></path><path d="M8 16H3v5"></path></svg>';
  var ICON_ZAP =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#0e7490" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"></path></svg>';

  function createModalsController(deps) {
    var sensorBackdrop = document.getElementById('sensor-modal-backdrop');
    var parmsBackdrop = document.getElementById('parms-modal-backdrop');
    var docsBackdrop = document.getElementById('docs-modal-backdrop');
    var smsBackdrop = document.getElementById('sms-modal-backdrop');
    var logsBackdrop = document.getElementById('alert-logs-modal-backdrop');
    var appLogsBackdrop = document.getElementById('app-logs-modal-backdrop');
    var sysLogsBackdrop = document.getElementById('system-logs-modal-backdrop');
    var wakeWaitBackdrop = document.getElementById('wake-wait-modal-backdrop');
    var yamlViewerBackdrop = document.getElementById('yaml-viewer-modal-backdrop');
    var calibrateBackdrop = document.getElementById('calibrate-modal-backdrop');
    var deviceWebBackdrop = document.getElementById('device-web-modal-backdrop');
    var flashBackdrop = document.getElementById('flash-modal-backdrop');

    var sensorNotesCarry = '';
    var smsState = {
      open: false,
      busy: false,
      sendTestOnAdd: true,
      previewType: 'dry_soil',
      newPhoneInput: '',
      testOutput: null,
      draft: null,
    };

    var logsState = {
      open: false,
      loading: false,
      clearing: false,
      logs: [],
      totalCount: 0,
      retentionDays: 90,
      filter: 'all',
      deviceFilter: 'ALL',
      expandedId: null,
    };

    var flashState = {
      open: false,
      step: 1,
      busy: false,
      cleanBusy: false,
      confirmCleanScope: '',
      esphomeAvailable: false,
      esphomeVersion: '',
      platformioDir: '/data/.platformio',
      cache: null,
      cachedBins: [],
      usbPorts: [],
      presets: [],
      savedDevices: [],
      buildHost: 'local', // local | remote
      remoteConfig: {
        enabled: false,
        host: '',
        port: 22,
        username: '',
        auth_mode: 'password',
        password: '',
        ssh_private_key: '',
        cache_dir: '~/.cache/soilmonitor-esphome',
        clean_remote_secrets: true,
      },
      remoteBusy: false,
      remoteProbe: null,
      remoteNotice: '',
      confirmRemoteCleanScope: '',
      targetMode: 'usb', // usb | ota
      selectedUsbPort: '',
      otaTarget: '',
      targetSensorId: '',
      targetChip: '',
      filename: 'moisture4.yaml',
      selectedTemplateKey: '',
      deviceYaml: '',
      secretsYaml: '',
      secretsRedactedCount: 0,
      missingWifi: [],
      autoFillSecrets: true,
      autoHandleSleep: true,
      restoreSleepAfterOta: true,
      saveBusy: false,
      mergeBusy: false,
      mergeReport: null,
      showMergeDiff: false,
      pendingOtaContext: null,
      probeBusy: false,
      targetProbe: null,
      pendingRenameConfirm: null,
      otaAuth: {
        busy: false,
        target: '',
        status: '',
        ok: false,
        authRequired: true,
        showInput: false,
        savedToSecrets: false,
        secretKey: '',
        message: '',
        candidatePassword: '',
        showPassText: false,
      },
      errorMsg: '',
      activeJob: null,
      pollTimer: null,
    };

    // ------------------------------------------------------------------
    // 1. Add / Edit Sensor Modal
    // ------------------------------------------------------------------
    function closeSensorModal() {
      sensorBackdrop.classList.add('hidden');
      sensorBackdrop.innerHTML = '';
    }

    function openSensorModal(preset) {
      var p = preset || {};
      sensorNotesCarry = p.notes || '';
      var chipVal = p.chip || 'XIAO ESP32-S3';
      var sensorModeVal = p.sensor_mode || 'auto';
      var activeChecked = p.active === undefined ? true : !!p.active;

      sensorBackdrop.innerHTML =
        '<form id="sensor-modal-form" class="modal-panel modal-lg">' +
        '  <div class="modal-header">' +
        '    <h3 id="sensor-modal-title" class="modal-title">Configure Yard Sensor Node</h3>' +
        '    <button type="button" id="sensor-modal-close" class="modal-close-btn">' +
        ICON_X +
        '</button>' +
        '  </div>' +
        '  <div class="form-grid-2">' +
        '    <div>' +
        '      <label class="field-label">MQTT device_id</label>' +
        '      <input id="sf-device-id" required value="' +
        escapeHtml(p.device_id || '') +
        '" placeholder="moisture2" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Friendly Plant / Bed Name</label>' +
        '      <input id="sf-friendly-name" required value="' +
        escapeHtml(p.friendly_name || p.device_id || '') +
        '" placeholder="Raised Bed Tomato" class="field-input" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Yard Zone</label>' +
        '      <input id="sf-zone" value="' +
        escapeHtml(p.zone || 'Garden') +
        '" class="field-input" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Hardware Chip</label>' +
        '      <select id="sf-chip" class="field-select">' +
        '        <option value="XIAO ESP32-S3"' +
        (chipVal === 'XIAO ESP32-S3' ? ' selected' : '') +
        '>XIAO ESP32-S3</option>' +
        '        <option value="XIAO ESP32-C3"' +
        (chipVal === 'XIAO ESP32-C3' ? ' selected' : '') +
        '>XIAO ESP32-C3</option>' +
        '      </select>' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Device Node Name (optional)</label>' +
        '      <input id="sf-node-name" value="' +
        escapeHtml(p.node_name || '') +
        '" placeholder="' +
        escapeHtml(p.device_id || 'moisture2') +
        '" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">IP Address (optional, auto-captured)</label>' +
        '      <input id="sf-ip-address" value="' +
        escapeHtml(p.ip_address || '') +
        '" placeholder="192.168.1.142" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Dry Calibration (V)</label>' +
        '      <input id="sf-dry-v" type="number" step="0.01" value="' +
        escapeHtml(p.dry_v != null ? p.dry_v : 2.45) +
        '" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Wet Calibration (V)</label>' +
        '      <input id="sf-wet-v" type="number" step="0.01" value="' +
        escapeHtml(p.wet_v != null ? p.wet_v : 1.05) +
        '" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Dry Alert (%)</label>' +
        '      <input id="sf-dry-alert" type="number" step="1" value="' +
        escapeHtml(p.dry_alert_pct != null ? p.dry_alert_pct : 28) +
        '" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Battery Alert (%)</label>' +
        '      <input id="sf-battery-alert" type="number" min="1" max="95" step="1" value="' +
        escapeHtml(p.battery_alert_pct != null ? p.battery_alert_pct : 20) +
        '" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Deep Sleep (min)</label>' +
        '      <input id="sf-sleep-min" type="number" step="1" value="' +
        escapeHtml(p.sleep_minutes != null ? p.sleep_minutes : 30) +
        '" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">Reported Firmware Version (auto)</label>' +
        '      <input id="sf-firmware-version" value="' +
        escapeHtml(p.firmware_version || '') +
        '" placeholder="Unreported (auto-captured)" class="field-input font-mono" />' +
        '    </div>' +
        '    <div style="grid-column:1 / -1;">' +
        '      <label class="field-label">Moisture Sensor Hardware</label>' +
        '      <select id="sf-sensor-mode" class="field-select">' +
        '        <option value="auto"' +
        (sensorModeVal === 'auto' ? ' selected' : '') +
        '>Auto-detect (Diagnostic check — marks open/0V pin as "No moisture sensor")</option>' +
        '        <option value="installed"' +
        (sensorModeVal === 'installed' ? ' selected' : '') +
        '>Installed (Physical moisture probe wired to ADC pin)</option>' +
        '        <option value="none"' +
        (sensorModeVal === 'none' ? ' selected' : '') +
        '>Not Installed Yet (Always show "No moisture sensor" &amp; suppress chart noise)</option>' +
        '      </select>' +
        '    </div>' +
        '  </div>' +
        '  <div class="modal-footer">' +
        '    <label style="display:inline-flex;align-items:center;gap:8px;font-size:12px;color:#334155;cursor:pointer;">' +
        '      <input id="sf-active" type="checkbox"' +
        (activeChecked ? ' checked' : '') +
        ' />' +
        '      Sensor Active (Watchdog Enabled)' +
        '    </label>' +
        '    <div style="display:flex;align-items:center;gap:8px;">' +
        '      <button type="button" id="sensor-modal-cancel" class="btn-secondary">Cancel</button>' +
        '      <button type="submit" class="btn-primary">Save Node</button>' +
        '    </div>' +
        '  </div>' +
        '</form>';

      sensorBackdrop.classList.remove('hidden');

      document.getElementById('sensor-modal-close').addEventListener('click', closeSensorModal);
      document.getElementById('sensor-modal-cancel').addEventListener('click', closeSensorModal);
      document.getElementById('sensor-modal-form').addEventListener('submit', async function (e) {
        e.preventDefault();
        var body = {
          device_id: document.getElementById('sf-device-id').value.trim(),
          friendly_name: document.getElementById('sf-friendly-name').value.trim(),
          zone: document.getElementById('sf-zone').value.trim() || 'Garden',
          chip: document.getElementById('sf-chip').value,
          node_name: document.getElementById('sf-node-name').value.trim(),
          ip_address: document.getElementById('sf-ip-address').value.trim(),
          dry_v: parseFloat(document.getElementById('sf-dry-v').value),
          wet_v: parseFloat(document.getElementById('sf-wet-v').value),
          dry_alert_pct: parseFloat(document.getElementById('sf-dry-alert').value),
          battery_alert_pct: parseFloat(document.getElementById('sf-battery-alert').value),
          sleep_minutes: parseInt(document.getElementById('sf-sleep-min').value, 10),
          sensor_mode: document.getElementById('sf-sensor-mode').value,
          active: document.getElementById('sf-active').checked,
          notes: sensorNotesCarry,
        };
        var fwVal = document.getElementById('sf-firmware-version').value.trim();
        if (fwVal) {
          body.firmware_version = fwVal;
        } else if (p.firmware_version) {
          body.firmware_version = '';
        }
        try {
          var res = await fetch('api/sensors', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
          });
          var json = await res.json();
          if (!res.ok) throw new Error(json.message || 'Save failed');
          closeSensorModal();
          deps.notify('ok', 'Saved node ' + body.device_id);
          deps.fetchAll();
        } catch (err) {
          deps.notify('err', err && err.message ? err.message : 'Save error');
        }
      });
    }

    // ------------------------------------------------------------------
    // 2. Edit parms.ini Modal
    // ------------------------------------------------------------------
    function closeParmsModal() {
      parmsBackdrop.classList.add('hidden');
      parmsBackdrop.innerHTML = '';
    }

    async function openParmsModal() {
      try {
        var res = await fetch('api/parms');
        var json = await res.json();
        var redactedCount = Number(json.redacted_count || 0);
        var content = String(json.content || '');

        parmsBackdrop.innerHTML =
          '<div class="modal-panel modal-3xl">' +
          '  <div class="modal-header">' +
          '    <div>' +
          '      <h3 id="parms-modal-title" class="modal-title">' +
          ICON_FILE +
          ' Edit parms.ini</h3>' +
          '      <p class="modal-sub">' +
          redactedCount +
          ' secret field(s) masked with &lt;REDACTED&gt; and preserved automatically on save.</p>' +
          '    </div>' +
          '    <button type="button" id="parms-modal-close" class="modal-close-btn">' +
          ICON_X +
          '</button>' +
          '  </div>' +
          '  <div id="parms-error-box" class="alert-box-rose hidden"></div>' +
          '  <textarea id="parms-textarea" rows="16" spellcheck="false" class="dark-textarea"></textarea>' +
          '  <div class="modal-footer-end">' +
          '    <button type="button" id="parms-modal-cancel" class="btn-secondary">Cancel</button>' +
          '    <button type="button" id="parms-modal-save" class="btn-primary">Validate &amp; Save</button>' +
          '  </div>' +
          '</div>';

        var textarea = document.getElementById('parms-textarea');
        textarea.value = content;
        parmsBackdrop.classList.remove('hidden');

        document.getElementById('parms-modal-close').addEventListener('click', closeParmsModal);
        document.getElementById('parms-modal-cancel').addEventListener('click', closeParmsModal);
        document.getElementById('parms-modal-save').addEventListener('click', async function () {
          var errBox = document.getElementById('parms-error-box');
          errBox.classList.add('hidden');
          errBox.textContent = '';
          try {
            var saveRes = await fetch('api/parms', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ content: textarea.value }),
            });
            var saveJson = await saveRes.json();
            if (!saveRes.ok) {
              errBox.textContent = saveJson.message || 'Validation failed';
              errBox.classList.remove('hidden');
              return;
            }
            deps.notify(
              'ok',
              saveJson.restart_required ? 'Saved parms.ini (Restart required to apply)' : 'Saved parms.ini'
            );
            closeParmsModal();
            deps.fetchAll();
          } catch (err) {
            errBox.textContent = err && err.message ? err.message : 'Save failed';
            errBox.classList.remove('hidden');
          }
        });
      } catch (_err) {
        deps.notify('err', 'Could not load parms.ini');
      }
    }

    // ------------------------------------------------------------------
    // 3. Docs Modal
    // ------------------------------------------------------------------
    function closeDocsModal() {
      docsBackdrop.classList.add('hidden');
      docsBackdrop.innerHTML = '';
    }

    function formatMdInlineSafe(raw) {
      var s = escapeHtml(raw);
      s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
      s = s.replace(/`([^`]+)`/g, '<code class="docs-inline-code">$1</code>');
      s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, function (_m, label, href) {
        if (String(href).indexOf('http') === 0) {
          return '<a href="' + href + '" target="_blank" rel="noreferrer" class="docs-link">' + label + '</a>';
        }
        return '<span class="docs-link">' + label + '</span>';
      });
      return s;
    }

    function renderMarkdownSafe(mdText) {
      var lines = String(mdText || '').replace(/\r\n/g, '\n').split('\n');
      var html = [];
      var i = 0;

      while (i < lines.length) {
        var line = lines[i];
        var trimmed = line.trim();
        if (!trimmed) {
          i++;
          continue;
        }
        if (trimmed.indexOf('```') === 0) {
          var lang = trimmed.slice(3).trim() || 'text';
          var codeLines = [];
          i++;
          while (i < lines.length && lines[i].trim().indexOf('```') !== 0) {
            codeLines.push(lines[i]);
            i++;
          }
          if (i < lines.length) i++;
          html.push(
            '<div class="docs-code-wrap"><div class="docs-code-hdr">' +
              escapeHtml(lang.toUpperCase()) +
              '</div><pre class="dark-pre"><code>' +
              escapeHtml(codeLines.join('\n')) +
              '</code></pre></div>'
          );
          continue;
        }
        if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
          html.push('<hr class="docs-hr" />');
          i++;
          continue;
        }
        var hm = /^(#{1,4})\s+(.+)$/.exec(trimmed);
        if (hm) {
          var lvl = Math.min(4, hm[1].length);
          html.push('<h' + lvl + ' class="docs-h' + lvl + '">' + formatMdInlineSafe(hm[2]) + '</h' + lvl + '>');
          i++;
          continue;
        }
        if (trimmed.charAt(0) === '>') {
          var qLines = [];
          while (i < lines.length && lines[i].trim().charAt(0) === '>') {
            qLines.push(lines[i].trim().replace(/^>\s?/, ''));
            i++;
          }
          html.push('<blockquote class="docs-bq">' + qLines.map(formatMdInlineSafe).join('<br/>') + '</blockquote>');
          continue;
        }
        if (trimmed.indexOf('|') !== -1 && i + 1 < lines.length && /^\|?[\s:|-]+\|?$/.test(lines[i + 1].trim())) {
          var splitRow = function (r) {
            return r.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(function (c) { return c.trim(); });
          };
          var headers = splitRow(lines[i]);
          i += 2;
          var rows = [];
          while (i < lines.length && lines[i].trim().indexOf('|') !== -1 && lines[i].trim() !== '') {
            rows.push(splitRow(lines[i]));
            i++;
          }
          var tbl = '<div class="docs-table-wrap"><table class="docs-table"><thead><tr>' +
            headers.map(function (h) { return '<th>' + formatMdInlineSafe(h) + '</th>'; }).join('') +
            '</tr></thead><tbody>' +
            rows.map(function (row) {
              return '<tr>' + headers.map(function (_h, idx) { return '<td>' + formatMdInlineSafe(row[idx] || '') + '</td>'; }).join('') + '</tr>';
            }).join('') +
            '</tbody></table></div>';
          html.push(tbl);
          continue;
        }
        if (/^([-*+]|\d+\.)\s+/.test(trimmed)) {
          var ordered = /^\d+\.\s+/.test(trimmed);
          var items = [];
          while (i < lines.length) {
            var cur = lines[i].trim();
            if (ordered && /^\d+\.\s+/.test(cur)) {
              items.push(cur.replace(/^\d+\.\s+/, ''));
              i++;
            } else if (!ordered && /^[-*+]\s+/.test(cur)) {
              items.push(cur.replace(/^[-*+]\s+/, ''));
              i++;
            } else {
              break;
            }
          }
          var tag = ordered ? 'ol' : 'ul';
          html.push(
            '<' + tag + ' class="docs-list">' +
              items.map(function (it) { return '<li>' + formatMdInlineSafe(it) + '</li>'; }).join('') +
              '</' + tag + '>'
          );
          continue;
        }
        var pLines = [];
        while (i < lines.length) {
          var pcur = lines[i].trim();
          if (!pcur || pcur.indexOf('```') === 0 || pcur.charAt(0) === '#' || pcur.charAt(0) === '>' || /^([-*+]|\d+\.)\s+/.test(pcur) || /^(-{3,}|\*{3,})$/.test(pcur)) {
            break;
          }
          pLines.push(pcur);
          i++;
        }
        html.push('<p class="docs-p">' + formatMdInlineSafe(pLines.join(' ')) + '</p>');
      }
      return html.join('\n');
    }

    function buildAddonTopologySvg(flowFilter) {
      var op = function (layer) {
        return flowFilter === 'all' || flowFilter === layer ? '1' : '0.16';
      };
      return (
        '<svg viewBox="0 0 1160 610" class="topo-svg" role="img" aria-label="NUC, Pi 4B, NAS, and ESP32 Network Topology">' +
        '<defs>' +
        '  <pattern id="addon-topo-grid" width="24" height="24" patternUnits="userSpaceOnUse">' +
        '    <path d="M 24 0 L 0 0 0 24" fill="none" stroke="#e2e8f0" stroke-width="0.7"></path>' +
        '  </pattern>' +
        '  <marker id="ar-cyan" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#0e7490"></path></marker>' +
        '  <marker id="ar-em" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#047857"></path></marker>' +
        '  <marker id="ar-am" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#b45309"></path></marker>' +
        '</defs>' +
        '<rect x="0" y="0" width="1160" height="610" fill="url(#addon-topo-grid)"></rect>' +
        '<g opacity="' + op('build') + '">' +
        '  <path d="M 356 125 L 420 125" fill="none" stroke="#0e7490" stroke-width="2.4" marker-start="url(#ar-cyan)" marker-end="url(#ar-cyan)"></path>' +
        '  <rect x="362" y="98" width="52" height="18" rx="4" fill="#ecfeff" stroke="#a5f3fc"></rect>' +
        '  <text x="388" y="111" text-anchor="middle" font-size="9.5" font-weight="700" fill="#155e75" font-family="monospace">SSH :22</text>' +
        '  <path d="M 356 205 L 420 205" fill="none" stroke="#0e7490" stroke-width="2" stroke-dasharray="5 3" marker-end="url(#ar-cyan)"></path>' +
        '  <rect x="360" y="213" width="56" height="18" rx="4" fill="#ecfeff" stroke="#a5f3fc"></rect>' +
        '  <text x="388" y="226" text-anchor="middle" font-size="9" font-weight="700" fill="#155e75" font-family="monospace">SFTP .bin</text>' +
        '  <path d="M 356 410 L 420 410" fill="none" stroke="#475569" stroke-width="1.8" stroke-dasharray="4 3"></path>' +
        '  <rect x="360" y="386" width="56" height="18" rx="4" fill="#f1f5f9" stroke="#cbd5e1"></rect>' +
        '  <text x="388" y="398" text-anchor="middle" font-size="9" font-weight="700" fill="#334155" font-family="monospace">SMB :445</text>' +
        '</g>' +
        '<g opacity="' + op('mqtt') + '">' +
        '  <path d="M 756 120 L 830 96" fill="none" stroke="#047857" stroke-width="2.2" marker-start="url(#ar-em)" marker-end="url(#ar-em)"></path>' +
        '  <path d="M 756 205 L 830 228" fill="none" stroke="#047857" stroke-width="2.2" marker-start="url(#ar-em)" marker-end="url(#ar-em)"></path>' +
        '  <path d="M 756 270 L 830 356" fill="none" stroke="#047857" stroke-width="2.2" marker-start="url(#ar-em)" marker-end="url(#ar-em)"></path>' +
        '  <path d="M 756 320 L 830 486" fill="none" stroke="#047857" stroke-width="1.8" stroke-dasharray="5 3"></path>' +
        '  <rect x="762" y="138" width="64" height="30" rx="4" fill="#ecfdf5" stroke="#a7f3d0"></rect>' +
        '  <text x="794" y="150" text-anchor="middle" font-size="9" font-weight="700" fill="#065f46" font-family="monospace">MQTT 1883</text>' +
        '  <text x="794" y="162" text-anchor="middle" font-size="8.5" fill="#047857" font-family="monospace">API 6053</text>' +
        '</g>' +
        '<g opacity="' + op('flash') + '">' +
        '  <path d="M 756 462 C 792 462, 792 505, 830 505" fill="none" stroke="#b45309" stroke-width="2.3" marker-end="url(#ar-am)"></path>' +
        '  <path d="M 756 442 C 792 442, 792 128, 830 128" fill="none" stroke="#b45309" stroke-width="1.7" stroke-dasharray="6 3" marker-end="url(#ar-am)"></path>' +
        '  <rect x="760" y="408" width="66" height="30" rx="4" fill="#fffbeb" stroke="#fde68a"></rect>' +
        '  <text x="793" y="420" text-anchor="middle" font-size="9" font-weight="700" fill="#92400e" font-family="monospace">USB ACM*</text>' +
        '  <text x="793" y="432" text-anchor="middle" font-size="8.5" fill="#b45309" font-family="monospace">OTA :3232</text>' +
        '</g>' +
        /* NUC */
        '<rect x="26" y="30" width="330" height="252" rx="10" fill="#ffffff" stroke="#0f172a" stroke-width="1.6"></rect>' +
        '<rect x="26" y="30" width="330" height="44" rx="10" fill="#0f172a"></rect><rect x="26" y="60" width="330" height="14" fill="#0f172a"></rect>' +
        '<text x="42" y="51" font-size="13" font-weight="700" fill="#ffffff">Workstation / Build Host (NUC)</text>' +
        '<text x="42" y="66" font-size="9.5" fill="#94a3b8" font-family="monospace">&lt;nuc-host&gt;.local · &lt;NUC_LAN_IP&gt; · RHEL 9.x x86_64</text>' +
        '<rect x="40" y="86" width="302" height="54" rx="6" fill="#f8fafc" stroke="#cbd5e1"></rect>' +
        '<text x="52" y="104" font-size="11" font-weight="600" fill="#0f172a">Remote ESPHome Build Cache</text>' +
        '<text x="52" y="120" font-size="9.5" fill="#475569" font-family="monospace">~/.cache/soilmonitor-esphome (venv + PIO)</text>' +
        '<text x="52" y="133" font-size="9.5" fill="#0e7490" font-family="monospace">Multi-core compile -&gt; .bin return via SFTP</text>' +
        '<rect x="40" y="150" width="302" height="58" rx="6" fill="#f8fafc" stroke="#cbd5e1"></rect>' +
        '<text x="52" y="168" font-size="11" font-weight="600" fill="#0f172a">Bash Automation &amp; Containers</text>' +
        '<text x="52" y="184" font-size="9.5" fill="#475569" font-family="monospace">sh/getlatest.sh [--haupdate] [--full]</text>' +
        '<text x="52" y="197" font-size="9.5" fill="#475569" font-family="monospace">sh/build_and_package.sh [rhel|windows|both]</text>' +
        '<rect x="40" y="218" width="302" height="50" rx="6" fill="#f8fafc" stroke="#cbd5e1"></rect>' +
        '<text x="52" y="236" font-size="11" font-weight="600" fill="#0f172a">Optional Tools &amp; Discovery</text>' +
        '<text x="52" y="253" font-size="9.5" fill="#475569" font-family="monospace">ESPHome :6052 · MQTT Explorer · avahi 5353/udp</text>' +
        /* NAS */
        '<rect x="26" y="356" width="330" height="106" rx="10" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"></rect>' +
        '<rect x="26" y="356" width="330" height="38" rx="10" fill="#334155"></rect><rect x="26" y="382" width="330" height="12" fill="#334155"></rect>' +
        '<text x="42" y="376" font-size="12" font-weight="700" fill="#ffffff">Optional NAS Archive</text>' +
        '<text x="42" y="390" font-size="9.5" fill="#cbd5e1" font-family="monospace">&lt;nas-host&gt;.local · &lt;NAS_LAN_IP&gt; · SMB :445</text>' +
        '<text x="42" y="418" font-size="10.5" font-weight="600" fill="#0f172a">Factory Firmware &amp; Backup Archive</text>' +
        '<text x="42" y="438" font-size="9.5" fill="#475569" font-family="monospace">//&lt;NAS_LAN_IP&gt;/&lt;share&gt; (mounted on demand)</text>' +
        /* Pi 4B */
        '<rect x="420" y="30" width="336" height="482" rx="10" fill="#ffffff" stroke="#0e7490" stroke-width="2"></rect>' +
        '<rect x="420" y="30" width="336" height="44" rx="10" fill="#0e7490"></rect><rect x="420" y="60" width="336" height="14" fill="#0e7490"></rect>' +
        '<text x="436" y="51" font-size="13" font-weight="700" fill="#ffffff">Raspberry Pi 4B — HA Edge Hub</text>' +
        '<text x="436" y="66" font-size="9.5" fill="#cffafe" font-family="monospace">homeassistant.local · &lt;PI4B_LAN_IP&gt; · aarch64</text>' +
        '<rect x="434" y="86" width="308" height="60" rx="6" fill="#f8fafc" stroke="#cbd5e1"></rect>' +
        '<text x="446" y="105" font-size="11" font-weight="600" fill="#0f172a">Home Assistant Core + Supervisor</text>' +
        '<text x="446" y="121" font-size="9.5" fill="#475569" font-family="monospace">UI/Ingress :8123 · ESPHome API :6053</text>' +
        '<text x="446" y="135" font-size="9.5" fill="#475569" font-family="monospace">ha backups new / ha apps update</text>' +
        '<rect x="434" y="156" width="308" height="56" rx="6" fill="#ecfdf5" stroke="#a7f3d0"></rect>' +
        '<text x="446" y="175" font-size="11" font-weight="600" fill="#064e3b">Mosquitto MQTT Broker (core-mosquitto)</text>' +
        '<text x="446" y="191" font-size="9.5" fill="#065f46" font-family="monospace">TCP :1883 · &lt;topic_prefix&gt;/+/moisture|battery|signal</text>' +
        '<text x="446" y="203" font-size="9" fill="#047857" font-family="monospace">Commands: deep_sleep · sleep_now · rssi_request</text>' +
        '<rect x="434" y="222" width="308" height="196" rx="6" fill="#ecfeff" stroke="#67e8f9"></rect>' +
        '<text x="446" y="241" font-size="11.5" font-weight="700" fill="#164e63">Sensor Monitor Add-on (:7124 / Ingress)</text>' +
        '<text x="446" y="256" font-size="9.5" fill="#0e7490" font-family="monospace">run.sh (bashio + exit 75) -&gt; main.py (aiohttp)</text>' +
        '<rect x="446" y="266" width="138" height="48" rx="5" fill="#ffffff" stroke="#a5f3fc"></rect>' +
        '<text x="454" y="282" font-size="10" font-weight="600" fill="#0f172a">MQTT_INGESTOR</text>' +
        '<text x="454" y="296" font-size="9" fill="#475569" font-family="monospace">no_sensor filter</text>' +
        '<rect x="592" y="266" width="138" height="48" rx="5" fill="#ffffff" stroke="#a5f3fc"></rect>' +
        '<text x="600" y="282" font-size="10" font-weight="600" fill="#0f172a">STORAGE_WORKER</text>' +
        '<text x="600" y="296" font-size="9" fill="#475569" font-family="monospace">SQLite WAL + parms</text>' +
        '<rect x="446" y="322" width="138" height="42" rx="5" fill="#ffffff" stroke="#a5f3fc"></rect>' +
        '<text x="454" y="338" font-size="10" font-weight="600" fill="#0f172a">ANALYTICS_POOL</text>' +
        '<text x="454" y="352" font-size="9" fill="#475569" font-family="monospace">Slopes &amp; irrigation</text>' +
        '<rect x="592" y="322" width="138" height="42" rx="5" fill="#ffffff" stroke="#a5f3fc"></rect>' +
        '<text x="600" y="338" font-size="10" font-weight="600" fill="#0f172a">SMS_ALERTER</text>' +
        '<text x="600" y="352" font-size="9" fill="#475569" font-family="monospace">Twilio/SMTP/Hook</text>' +
        '<rect x="446" y="372" width="284" height="36" rx="5" fill="#ffffff" stroke="#a5f3fc"></rect>' +
        '<text x="454" y="388" font-size="10" font-weight="600" fill="#0f172a">ESPHOME_FLASHER (/opt/esphome-venv)</text>' +
        '<text x="454" y="401" font-size="9" fill="#0e7490" font-family="monospace">Local (-j1) or SSH Offload -&gt; /data/esphome/bins</text>' +
        '<rect x="434" y="428" width="308" height="70" rx="6" fill="#fffbeb" stroke="#fde68a"></rect>' +
        '<text x="446" y="447" font-size="11" font-weight="600" fill="#92400e">Pi 4B USB-C Serial Host (uart: true)</text>' +
        '<text x="446" y="464" font-size="9.5" fill="#78350f" font-family="monospace">/dev/ttyACM* · /dev/ttyUSB* (921600 baud)</text>' +
        '<text x="446" y="480" font-size="9.5" fill="#92400e" font-family="monospace">Direct USB flash + Wi-Fi OTA (:3232)</text>' +
        /* ESP32 Fleet */
        '<rect x="830" y="30" width="304" height="114" rx="10" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"></rect>' +
        '<rect x="830" y="30" width="304" height="34" rx="10" fill="#047857"></rect><rect x="830" y="50" width="304" height="14" fill="#047857"></rect>' +
        '<text x="844" y="50" font-size="11.5" font-weight="700" fill="#ffffff">Deep-Sleep Soil Node (XIAO S3)</text>' +
        '<text x="844" y="79" font-size="9.5" fill="#475569" font-family="monospace">&lt;soil-node-s3&gt;.local · 2.4GHz Wi-Fi</text>' +
        '<text x="844" y="96" font-size="10" fill="#0f172a">Soil v1.2 (GPIO1) + opt. LiPo divider (A1)</text>' +
        '<text x="844" y="114" font-size="9.5" fill="#047857" font-family="monospace">MQTT :1883 · API :6053 · OTA :3232</text>' +
        '<rect x="830" y="160" width="304" height="114" rx="10" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"></rect>' +
        '<rect x="830" y="160" width="304" height="34" rx="10" fill="#0f766e"></rect><rect x="830" y="180" width="304" height="14" fill="#0f766e"></rect>' +
        '<text x="844" y="180" font-size="11.5" font-weight="700" fill="#ffffff">Deep-Sleep Soil Node (XIAO C3)</text>' +
        '<text x="844" y="209" font-size="9.5" fill="#475569" font-family="monospace">&lt;soil-node-c3&gt;.local · RISC-V 160 MHz</text>' +
        '<text x="844" y="226" font-size="10" fill="#0f172a">Soil v1.2 (GPIO2) + open-pin no_sensor check</text>' +
        '<text x="844" y="244" font-size="9.5" fill="#0f766e" font-family="monospace">MQTT :1883 · API :6053 · OTA :3232</text>' +
        '<rect x="830" y="290" width="304" height="122" rx="10" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"></rect>' +
        '<rect x="830" y="290" width="304" height="34" rx="10" fill="#0369a1"></rect><rect x="830" y="310" width="304" height="14" fill="#0369a1"></rect>' +
        '<text x="844" y="310" font-size="11.5" font-weight="700" fill="#ffffff">Multi-Sensor Node (S3 + Grove)</text>' +
        '<text x="844" y="339" font-size="9.5" fill="#475569" font-family="monospace">&lt;multi-sensor-node&gt;.local · Always-On</text>' +
        '<text x="844" y="356" font-size="10" fill="#0f172a">AHT20 (I2C 0x38) + Soil ADC + PIR (GPIO3)</text>' +
        '<text x="844" y="374" font-size="9.5" fill="#0369a1" font-family="monospace">MQTT /moisture &amp; /motion · API :6053</text>' +
        '<rect x="830" y="428" width="304" height="114" rx="10" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"></rect>' +
        '<rect x="830" y="428" width="304" height="34" rx="10" fill="#475569"></rect><rect x="830" y="448" width="304" height="14" fill="#475569"></rect>' +
        '<text x="844" y="448" font-size="11.5" font-weight="700" fill="#ffffff">esphome-camera (XIAO S3 Sense)</text>' +
        '<text x="844" y="477" font-size="9.5" fill="#475569" font-family="monospace">esphome-camera.local · 8MB Octal PSRAM</text>' +
        '<text x="844" y="494" font-size="10" fill="#0f172a">OV2640 (G40/39) + OLED 0x3C (G5/6) + PIR (G9)</text>' +
        '<text x="844" y="512" font-size="9.5" fill="#334155" font-family="monospace">:8080/:8081 · API :6053 · OTA :3232 · Web :80</text>' +
        /* Legend */
        '<rect x="26" y="534" width="730" height="54" rx="8" fill="#ffffff" stroke="#cbd5e1"></rect>' +
        '<line x1="42" y1="561" x2="72" y2="561" stroke="#047857" stroke-width="2.5"></line>' +
        '<text x="80" y="565" font-size="10" fill="#334155">MQTT (:1883) &amp; HA API (:6053)</text>' +
        '<line x1="255" y1="561" x2="285" y2="561" stroke="#0e7490" stroke-width="2.5"></line>' +
        '<text x="293" y="565" font-size="10" fill="#334155">SSH/SFTP (:22) Build &amp; Git</text>' +
        '<line x1="485" y1="561" x2="515" y2="561" stroke="#b45309" stroke-width="2.5"></line>' +
        '<text x="523" y="565" font-size="10" fill="#334155">USB (/dev/ttyACM*) &amp; OTA (:3232)</text>' +
        '</svg>'
      );
    }

    async function openDocsModal() {
      try {
        var res = await fetch('api/docs');
        var json = await res.json();
        var docsList = (json.docs || []).slice();
        var activeTab = docsList.length > 0 ? docsList[0].id : 'topology';
        var topoState = { scale: 1, ox: 0, oy: 0, filter: 'all', dragging: false, sx: 0, sy: 0, baseX: 0, baseY: 0 };

        function renderDocsBody() {
          var tabsHtml = docsList
            .map(function (d) {
              var label = d.id === 'README.md' ? 'Table of Contents (README.md)' : d.id === 'DOCS.md' ? 'Full Reference (DOCS.md)' : d.id;
              return (
                '<button type="button" class="docs-tab-btn' +
                (activeTab === d.id ? ' active' : '') +
                '" data-doc-tab="' +
                escapeHtml(d.id) +
                '">' +
                escapeHtml(label) +
                '</button>'
              );
            })
            .join('');
          tabsHtml +=
            '<button type="button" class="docs-tab-btn' +
            (activeTab === 'topology' ? ' active' : '') +
            '" data-doc-tab="topology">Network Topology (Pan &amp; Zoom)</button>';

          var bodyHtml = '';
          if (activeTab === 'topology') {
            bodyHtml =
              '<div class="topo-toolbar">' +
              '  <span class="text-slate-600">Drag diagram to pan · Scroll wheel or buttons to zoom</span>' +
              '  <div class="topo-controls">' +
              '    <button type="button" class="btn-secondary" data-topo-filter="all">All</button>' +
              '    <button type="button" class="btn-secondary" data-topo-filter="mqtt">MQTT</button>' +
              '    <button type="button" class="btn-secondary" data-topo-filter="build">SSH Build</button>' +
              '    <button type="button" class="btn-secondary" data-topo-filter="flash">USB/OTA</button>' +
              '    <button type="button" class="btn-secondary" id="topo-zoom-out">-</button>' +
              '    <span id="topo-zoom-pct" class="font-mono" style="min-width:44px;text-align:center;">100%</span>' +
              '    <button type="button" class="btn-secondary" id="topo-zoom-in">+</button>' +
              '    <button type="button" class="btn-secondary" id="topo-zoom-reset">Reset</button>' +
              '  </div>' +
              '</div>' +
              '<div id="topo-viewport" class="topo-viewport">' +
              '  <div id="topo-transform" class="topo-transform">' +
              buildAddonTopologySvg(topoState.filter) +
              '  </div>' +
              '</div>';
          } else {
            var found = docsList.find(function (d) { return d.id === activeTab; }) || docsList[0];
            bodyHtml =
              '<div class="docs-md-body">' +
              (found ? renderMarkdownSafe(found.content) : '<p class="docs-p">No documentation files found.</p>') +
              '</div>';
          }

          docsBackdrop.innerHTML =
            '<div class="modal-panel modal-5xl">' +
            '  <div class="modal-header">' +
            '    <h3 id="docs-modal-title" class="modal-title">' +
            ICON_BOOK +
            ' Sensor Monitor Documentation</h3>' +
            '    <button type="button" id="docs-modal-close" class="modal-close-btn">' +
            ICON_X +
            '</button>' +
            '  </div>' +
            '  <div class="docs-tab-strip">' +
            tabsHtml +
            '</div>' +
            bodyHtml +
            '  <div class="modal-footer-end" style="border-top:none;padding-top:0;">' +
            '    <button type="button" id="docs-modal-ok" class="btn-primary">Close</button>' +
            '  </div>' +
            '</div>';

          document.getElementById('docs-modal-close').addEventListener('click', closeDocsModal);
          document.getElementById('docs-modal-ok').addEventListener('click', closeDocsModal);
          Array.prototype.forEach.call(docsBackdrop.querySelectorAll('[data-doc-tab]'), function (btn) {
            btn.addEventListener('click', function () {
              activeTab = btn.getAttribute('data-doc-tab') || 'README.md';
              renderDocsBody();
            });
          });

          if (activeTab === 'topology') {
            var vp = document.getElementById('topo-viewport');
            var tf = document.getElementById('topo-transform');
            var pctEl = document.getElementById('topo-zoom-pct');
            function applyTopoTransform() {
              if (tf) tf.style.transform = 'translate(' + topoState.ox + 'px,' + topoState.oy + 'px) scale(' + topoState.scale + ')';
              if (pctEl) pctEl.textContent = Math.round(topoState.scale * 100) + '%';
            }
            function zoomBy(factor) {
              topoState.scale = Math.min(2.75, Math.max(0.55, Number((topoState.scale * factor).toFixed(2))));
              applyTopoTransform();
            }
            if (vp) {
              vp.addEventListener('wheel', function (ev) {
                ev.preventDefault();
                zoomBy(ev.deltaY < 0 ? 1.12 : 0.89);
              }, { passive: false });
              vp.addEventListener('pointerdown', function (ev) {
                vp.setPointerCapture(ev.pointerId);
                topoState.dragging = true;
                topoState.sx = ev.clientX;
                topoState.sy = ev.clientY;
                topoState.baseX = topoState.ox;
                topoState.baseY = topoState.oy;
                vp.classList.add('grabbing');
              });
              vp.addEventListener('pointermove', function (ev) {
                if (!topoState.dragging) return;
                topoState.ox = topoState.baseX + (ev.clientX - topoState.sx);
                topoState.oy = topoState.baseY + (ev.clientY - topoState.sy);
                applyTopoTransform();
              });
              vp.addEventListener('pointerup', function () {
                topoState.dragging = false;
                vp.classList.remove('grabbing');
              });
            }
            document.getElementById('topo-zoom-in').addEventListener('click', function () { zoomBy(1.18); });
            document.getElementById('topo-zoom-out').addEventListener('click', function () { zoomBy(0.84); });
            document.getElementById('topo-zoom-reset').addEventListener('click', function () {
              topoState.scale = 1;
              topoState.ox = 0;
              topoState.oy = 0;
              applyTopoTransform();
            });
            Array.prototype.forEach.call(docsBackdrop.querySelectorAll('[data-topo-filter]'), function (fbtn) {
              fbtn.addEventListener('click', function () {
                topoState.filter = fbtn.getAttribute('data-topo-filter') || 'all';
                if (tf) tf.innerHTML = buildAddonTopologySvg(topoState.filter);
              });
            });
            applyTopoTransform();
          }
        }

        renderDocsBody();
        docsBackdrop.classList.remove('hidden');
      } catch (_err) {
        deps.notify('err', 'Could not fetch docs');
      }
    }

    // ------------------------------------------------------------------
    // 4. Dry-Soil SMS Alerts Modal
    // ------------------------------------------------------------------
    function closeSmsModal() {
      smsState.open = false;
      smsBackdrop.classList.add('hidden');
      smsBackdrop.innerHTML = '';
    }

    function syncSmsInputsToDraft() {
      if (!smsState.draft || !smsState.open) return;
      var d = smsState.draft;
      var el = function (id) {
        return document.getElementById(id);
      };
      if (el('sms-enabled')) d.enabled = el('sms-enabled').checked;
      if (el('sms-battery-enabled')) d.battery_alert_enabled = el('sms-battery-enabled').checked;
      if (el('sms-new-phone')) smsState.newPhoneInput = el('sms-new-phone').value;
      if (el('sms-test-on-add')) smsState.sendTestOnAdd = el('sms-test-on-add').checked;
      if (el('sms-twilio-sid')) d.twilio_account_sid = el('sms-twilio-sid').value;
      if (el('sms-twilio-token')) d.twilio_auth_token = el('sms-twilio-token').value;
      if (el('sms-twilio-from')) d.twilio_from_number = el('sms-twilio-from').value;
      if (el('sms-smtp-host')) d.smtp_host = el('sms-smtp-host').value;
      if (el('sms-smtp-port')) d.smtp_port = parseInt(el('sms-smtp-port').value, 10) || 587;
      if (el('sms-smtp-user')) d.smtp_username = el('sms-smtp-user').value;
      if (el('sms-smtp-pass')) d.smtp_password = el('sms-smtp-pass').value;
      if (el('sms-webhook-url')) d.webhook_url = el('sms-webhook-url').value;
      if (el('sms-webhook-token')) d.webhook_token = el('sms-webhook-token').value;
      if (el('sms-cooldown-hrs')) d.cooldown_hours = parseFloat(el('sms-cooldown-hrs').value) || 12;
      if (el('sms-hysteresis')) {
        var hh = parseFloat(el('sms-hysteresis').value);
        d.hysteresis_pct = Number.isFinite(hh) ? hh : 5;
      }
      if (el('sms-bat-cooldown-hrs')) {
        d.battery_cooldown_hours = parseFloat(el('sms-bat-cooldown-hrs').value) || 12;
      }
      if (el('sms-bat-hysteresis')) {
        var bh = parseFloat(el('sms-bat-hysteresis').value);
        d.battery_hysteresis_pct = Number.isFinite(bh) ? bh : 5;
      }
      if (el('sms-retention-days')) {
        d.alert_log_retention_days = Math.max(
          1,
          Math.min(3650, parseInt(el('sms-retention-days').value, 10) || 90)
        );
      }
      if (el('sms-win-start') && el('sms-win-end')) {
        d.send_window = (el('sms-win-start').value || '09:00') + '-' + (el('sms-win-end').value || '19:00');
      }
      if (el('sms-win-tz')) d.send_window_timezone = el('sms-win-tz').value;
    }

    async function saveSmsAlerts(draftOverride) {
      syncSmsInputsToDraft();
      var payload = draftOverride || smsState.draft;
      smsState.busy = true;
      smsState.testOutput = null;
      renderSmsModal();
      try {
        var res = await fetch('api/sms-alerts', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Save failed');
        deps.notify(
          'ok',
          'Saved SMS alerts (' + payload.recipients.length + ' recipient' + (payload.recipients.length === 1 ? '' : 's') + ')'
        );
        deps.fetchAll();
        return true;
      } catch (err) {
        var msg = err && err.message ? err.message : 'Could not save SMS settings';
        deps.notify('err', msg);
        smsState.testOutput = 'ERROR: ' + msg;
        return false;
      } finally {
        smsState.busy = false;
        renderSmsModal();
      }
    }

    async function sendTestSms(targetRecipients, draftOverride, alertType) {
      var saved = await saveSmsAlerts(draftOverride);
      if (!saved) return;
      var typeToSend = alertType || smsState.previewType || 'dry_soil';
      smsState.busy = true;
      smsState.testOutput = null;
      renderSmsModal();
      try {
        var reqBody = { alert_type: typeToSend };
        if (targetRecipients && targetRecipients.length) {
          reqBody.recipients = targetRecipients;
        }
        var res = await fetch('api/sms-alerts/test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(reqBody),
        });
        var json = await res.json();
        if (!res.ok) {
          smsState.testOutput =
            'ERROR: ' + (json.message || (json.errors || []).join('; ') || 'Send failed');
          return;
        }
        smsState.testOutput =
          'Sent ' +
          (typeToSend === 'low_battery' ? 'low-battery' : 'dry-soil') +
          ' test alert to ' +
          (json.sent || []).join(', ');
        deps.fetchAll();
      } catch (err) {
        smsState.testOutput = 'ERROR: ' + (err && err.message ? err.message : 'Send failed');
      } finally {
        smsState.busy = false;
        renderSmsModal();
      }
    }

    function appendCarrierGateway(domain) {
      syncSmsInputsToDraft();
      var raw = smsState.newPhoneInput.trim();
      if (!raw) {
        if (smsState.draft.smtp_username.indexOf('@') !== -1) {
          smsState.newPhoneInput = smsState.draft.smtp_username.trim();
          var phoneEl = document.getElementById('sms-new-phone');
          if (phoneEl) phoneEl.value = smsState.newPhoneInput;
        }
        return;
      }
      var localPart = raw.indexOf('@') !== -1 ? raw.split('@')[0] : raw;
      var digits = localPart.replace(/\D/g, '');
      if (digits.length === 11 && digits.charAt(0) === '1') {
        digits = digits.slice(1);
      }
      if (digits.length === 10) {
        smsState.newPhoneInput = digits + '@' + domain;
      } else if (/^[^\s@]+$/.test(localPart)) {
        smsState.newPhoneInput = localPart + '@' + domain;
      }
      var inp = document.getElementById('sms-new-phone');
      if (inp) inp.value = smsState.newPhoneInput;
      var addBtn = document.getElementById('sms-add-btn');
      if (addBtn) addBtn.disabled = smsState.busy || !smsState.newPhoneInput.trim();
    }

    async function addPhoneNumber() {
      syncSmsInputsToDraft();
      var clean = smsState.newPhoneInput.trim();
      if (!clean) return;
      if (smsState.draft.provider === 'email_sms' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clean)) {
        smsState.testOutput =
          'ERROR: Email-to-SMS requires a carrier email address (like 4085551234@vtext.com) or an email address — click a carrier button below to convert a 10-digit number.';
        renderSmsModal();
        return;
      }
      if (smsState.draft.recipients.indexOf(clean) === -1) {
        smsState.draft.recipients.push(clean);
      }
      smsState.newPhoneInput = '';
      if (smsState.sendTestOnAdd) {
        await sendTestSms([clean], smsState.draft);
      } else {
        renderSmsModal();
      }
    }

    function renderSmsCooldownsHtml() {
      var st = deps.getState();
      var sensors = (st && st.sensors) || [];
      var resettingId = deps.getResettingCooldownId();
      var tz = st ? st.timezone : undefined;
      if (sensors.length === 0) {
        return '<div style="padding:10px;color:#64748b;">No sensors registered yet.</div>';
      }
      return sensors
        .map(function (s) {
          var dryLeft = s.sms_cooldown_remaining_s != null ? s.sms_cooldown_remaining_s : 0;
          var batLeft = s.battery_sms_cooldown_remaining_s != null ? s.battery_sms_cooldown_remaining_s : 0;
          var dryThresh = s.dry_alert_pct != null ? s.dry_alert_pct : 28;
          var batThresh = s.battery_alert_pct != null ? s.battery_alert_pct : 20;
          var isResetting = resettingId === s.device_id;
          var dryStatusText = dryLeft > 0 ? formatCooldownRemaining(dryLeft) : 'Ready';
          var dryStatusClass = dryLeft > 0 ? 'text-amber-700 font-semibold' : 'text-emerald-700';
          var batStatusText = batLeft > 0 ? formatCooldownRemaining(batLeft) : 'Ready';
          var batStatusClass = batLeft > 0 ? 'text-amber-700 font-semibold' : 'text-emerald-700';
          return (
            '<div style="padding:8px 12px;display:flex;flex-direction:column;gap:5px;background:#ffffff;">' +
            '  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
            '    <div style="font-weight:500;color:#0f172a;">' +
            escapeHtml(s.friendly_name) +
            ' <span class="font-mono" style="font-size:11px;color:#64748b;">(' +
            escapeHtml(s.device_id) +
            ')</span></div>' +
            '    <span class="font-mono" style="font-size:10px;color:#64748b;">Dry &le; ' +
            escapeHtml(dryThresh) +
            '% · Bat &le; ' +
            escapeHtml(batThresh) +
            '%</span>' +
            '  </div>' +
            '  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
            '    <div class="font-mono" style="font-size:11px;color:#64748b;">Dry: ' +
            (s.last_dry_sms_ts ? escapeHtml(formatClock(s.last_dry_sms_ts, tz)) : 'Never') +
            ' · <span class="' +
            dryStatusClass +
            '">' +
            escapeHtml(dryStatusText) +
            '</span></div>' +
            '    <button type="button" data-reset-cooldown="' +
            escapeHtml(s.device_id) +
            '" data-reset-type="dry"' +
            (dryLeft <= 0 || isResetting ? ' disabled' : '') +
            ' class="btn-cooldown-reset" style="padding:3px 9px;font-size:11px;">' +
            (isResetting ? '...' : 'Reset Dry') +
            '</button>' +
            '  </div>' +
            '  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
            '    <div class="font-mono" style="font-size:11px;color:#64748b;">Bat: ' +
            (s.last_battery_sms_ts ? escapeHtml(formatClock(s.last_battery_sms_ts, tz)) : 'Never') +
            ' · <span class="' +
            batStatusClass +
            '">' +
            escapeHtml(batStatusText) +
            '</span></div>' +
            '    <button type="button" data-reset-cooldown="' +
            escapeHtml(s.device_id) +
            '" data-reset-type="battery"' +
            (batLeft <= 0 || isResetting ? ' disabled' : '') +
            ' class="btn-cooldown-reset" style="padding:3px 9px;font-size:11px;">' +
            (isResetting ? '...' : 'Reset Bat') +
            '</button>' +
            '  </div>' +
            '</div>'
          );
        })
        .join('');
    }

    function renderSmsModal() {
      if (!smsState.open || !smsState.draft) return;
      var d = smsState.draft;
      var st = deps.getState();
      var tz = st ? st.timezone : undefined;
      var siteName = (st && st.site_name) || 'Sensor Monitor';
      var winParts = splitSendWindow(d.send_window);

      var carrierButtonsHtml = '';
      if (d.provider === 'email_sms') {
        var gateways = [
          { domain: 'vtext.com', label: 'Verizon' },
          { domain: 'txt.att.net', label: 'AT&T' },
          { domain: 'tmomail.net', label: 'T-Mobile' },
          { domain: 'msg.fi.google.com', label: 'Google Fi' },
        ];
        carrierButtonsHtml =
          '<div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-size:11px;color:#475569;">' +
          '<span>Carrier gateway:</span>' +
          gateways
            .map(function (c) {
              return (
                '<button type="button" data-carrier-domain="' +
                c.domain +
                '" class="font-mono" style="padding:2px 8px;border-radius:4px;border:1px solid #e2e8f0;background:#f8fafc;color:#334155;cursor:pointer;">@' +
                c.domain +
                ' (' +
                c.label +
                ')</button>'
              );
            })
            .join('') +
          (d.smtp_username.indexOf('@') !== -1
            ? '<button type="button" id="sms-use-smtp-user" class="font-mono" style="padding:2px 8px;border-radius:4px;border:1px solid #a5f3fc;background:#ecfeff;color:#155e75;cursor:pointer;">Use ' +
              escapeHtml(d.smtp_username.trim()) +
              '</button>'
            : '') +
          '</div>';
      }

      var recipientsHtml =
        d.recipients.length === 0
          ? '<div style="padding:10px;border-radius:4px;border:1px dashed #e2e8f0;color:#64748b;">No phone numbers added yet. Enter a number above and click ' +
            (smsState.sendTestOnAdd ? 'Add &amp; Send Test' : 'Add Number') +
            '.</div>'
          : '<div class="divide-rows" style="border:1px solid #e2e8f0;border-radius:6px;overflow:hidden;">' +
            d.recipients
              .map(function (num) {
                return (
                  '<div style="padding:8px 12px;display:flex;align-items:center;justify-content:space-between;gap:8px;background:#ffffff;">' +
                  '  <span class="font-mono text-slate-900">' +
                  escapeHtml(num) +
                  '</span>' +
                  '  <div style="display:flex;align-items:center;gap:12px;">' +
                  '    <button type="button" data-test-recipient="' +
                  escapeHtml(num) +
                  '"' +
                  (smsState.busy ? ' disabled' : '') +
                  ' class="btn-link-cyan">Send Test</button>' +
                  '    <button type="button" data-remove-recipient="' +
                  escapeHtml(num) +
                  '" class="btn-link-rose">' +
                  ICON_TRASH +
                  ' Remove</button>' +
                  '  </div>' +
                  '</div>'
                );
              })
              .join('') +
            '</div>';

      var providerFieldsHtml = '';
      if (d.provider === 'twilio') {
        providerFieldsHtml =
          '<div class="form-grid-3 subcard-slate">' +
          '  <div><label class="field-label">Account SID</label><input id="sms-twilio-sid" value="' +
          escapeHtml(d.twilio_account_sid) +
          '" placeholder="ACxxxxxxxx..." class="field-input font-mono" /></div>' +
          '  <div><label class="field-label">Auth Token</label><input id="sms-twilio-token" type="password" value="' +
          escapeHtml(d.twilio_auth_token) +
          '" placeholder="&lt;REDACTED&gt;" class="field-input font-mono" /></div>' +
          '  <div><label class="field-label">From Number</label><input id="sms-twilio-from" value="' +
          escapeHtml(d.twilio_from_number) +
          '" placeholder="+14085550000" class="field-input font-mono" /></div>' +
          '</div>';
      } else if (d.provider === 'email_sms') {
        providerFieldsHtml =
          '<div class="form-grid-2 subcard-slate">' +
          '  <div><label class="field-label">SMTP Host</label><input id="sms-smtp-host" value="' +
          escapeHtml(d.smtp_host) +
          '" placeholder="smtp.gmail.com" class="field-input font-mono" /></div>' +
          '  <div><label class="field-label">SMTP Port</label><input id="sms-smtp-port" type="number" value="' +
          escapeHtml(d.smtp_port) +
          '" class="field-input font-mono" /></div>' +
          '  <div><label class="field-label">SMTP Username / Email</label><input id="sms-smtp-user" value="' +
          escapeHtml(d.smtp_username) +
          '" placeholder="you@gmail.com" class="field-input font-mono" /></div>' +
          '  <div><label class="field-label">App Password ' +
          (d.smtp_password === '<REDACTED>'
            ? '<span style="font-weight:400;color:#64748b;">(saved — overwrite to replace)</span>'
            : '') +
          '</label><input id="sms-smtp-pass" type="password" value="' +
          escapeHtml(d.smtp_password) +
          '" placeholder="16-char Google App Password" class="field-input font-mono" /></div>' +
          '  <div style="grid-column:1 / -1;font-size:11px;color:#64748b;">Tries port 587 (STARTTLS) with automatic port 465 (SSL) &amp; IPv4 fallback · Gmail requires 2-Step Verification + a 16-char App Password (myaccount.google.com/apppasswords).</div>' +
          '</div>';
      } else {
        providerFieldsHtml =
          '<div class="form-grid-2 subcard-slate">' +
          '  <div><label class="field-label">Webhook HTTPS URL</label><input id="sms-webhook-url" value="' +
          escapeHtml(d.webhook_url) +
          '" placeholder="https://textbelt.com/text or HA webhook" class="field-input font-mono" /></div>' +
          '  <div><label class="field-label">Optional Bearer Token</label><input id="sms-webhook-token" type="password" value="' +
          escapeHtml(d.webhook_token) +
          '" placeholder="&lt;REDACTED&gt;" class="field-input font-mono" /></div>' +
          '</div>';
      }

      var sendWindowBadge = '';
      if (st && st.sms_alerts && st.sms_alerts.in_send_window !== undefined) {
        sendWindowBadge =
          '<span class="font-mono" style="font-size:11px;font-weight:600;color:' +
          (st.sms_alerts.in_send_window ? '#047857' : '#b45309') +
          ';">' +
          (st.sms_alerts.in_send_window ? 'Allowed Now' : 'Quiet Hours (paused until window opens)') +
          '</span>';
      }

      var isBatteryPreview = smsState.previewType === 'low_battery';
      var previewBody = isBatteryPreview
        ? '[' +
          siteName +
          '] LOW BATTERY ALERT\n' +
          'Location: Raised Beds - Front Tomato Bed (moisture1)\n' +
          'Date/Time: 2026-12-19 09:55:10 PST\n' +
          'Battery: 16.0% (Threshold <= 20.0%)\n' +
          'Cell Voltage: 3.44 V\n' +
          'Chip: XIAO ESP32-S3 | RSSI: -58 dBm'
        : '[' +
          siteName +
          '] DRY SOIL ALERT\n' +
          'Location: Raised Beds - Front Tomato Bed (moisture1)\n' +
          'Date/Time: 2026-12-19 09:55:10 PST\n' +
          'Moisture: 24.3% (Threshold <= 28.0%)\n' +
          'Voltage: 2.110 V (Dry=2.45V / Wet=1.05V)\n' +
          'State: DRY | Chip: XIAO ESP32-S3 | RSSI: -58 dBm';

      var lastAlertText =
        st && st.sms_alerts && st.sms_alerts.last_alert_ts
          ? formatClock(st.sms_alerts.last_alert_ts, tz)
          : 'Never';

      var testOutputHtml = smsState.testOutput
        ? '<div class="' +
          (smsState.testOutput.indexOf('ERROR:') === 0 ? 'alert-box-rose' : 'alert-box-emerald') +
          '">' +
          escapeHtml(smsState.testOutput) +
          '</div>'
        : '';

      smsBackdrop.innerHTML =
        '<form id="sms-modal-form" class="modal-panel modal-2xl">' +
        '  <div class="modal-header">' +
        '    <div>' +
        '      <h3 id="sms-modal-title" class="modal-title">' +
        ICON_MSG +
        ' Text Alerts — Dry Soil &amp; Low Battery ([sms_alerts])</h3>' +
        '      <p class="modal-sub">Saves recipients and alert rules cleanly into /data/parms.ini [sms_alerts] and takes effect immediately.</p>' +
        '    </div>' +
        '    <button type="button" id="sms-modal-close" class="modal-close-btn">' +
        ICON_X +
        '</button>' +
        '  </div>' +
        '  <div style="display:flex;flex-direction:column;gap:8px;">' +
        '    <label style="display:flex;align-items:center;justify-content:space-between;padding:10px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;font-size:12px;cursor:pointer;">' +
        '      <div>' +
        '        <div class="font-semibold text-slate-900">Enable Text Message Alerts (Master)</div>' +
        '        <div class="text-slate-500">Sends alerts when any active node drops to or below its Dry Alert (%) threshold.</div>' +
        '      </div>' +
        '      <input id="sms-enabled" type="checkbox"' +
        (d.enabled ? ' checked' : '') +
        ' style="width:16px;height:16px;" />' +
        '    </label>' +
        '    <label style="display:flex;align-items:center;justify-content:space-between;padding:10px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;font-size:12px;cursor:pointer;">' +
        '      <div>' +
        '        <div class="font-semibold text-slate-900">Enable Low-Battery Alerts</div>' +
        '        <div class="text-slate-500">Sends an alert when battery % drops to or below Battery Alert (%) (also monitors nodes without moisture probes).</div>' +
        '      </div>' +
        '      <input id="sms-battery-enabled" type="checkbox"' +
        (d.battery_alert_enabled !== false ? ' checked' : '') +
        ' style="width:16px;height:16px;" />' +
        '    </label>' +
        '  </div>' +
        '  <div style="display:flex;flex-direction:column;gap:8px;font-size:12px;">' +
        '    <label class="font-semibold text-slate-800">Recipient Phone Numbers (' +
        d.recipients.length +
        ')</label>' +
        '    <div style="display:flex;gap:8px;">' +
        '      <input id="sms-new-phone" value="' +
        escapeHtml(smsState.newPhoneInput) +
        '" placeholder="' +
        (d.provider === 'email_sms' ? '4085551234@vtext.com or you@gmail.com' : '+14085551234') +
        '" class="field-input font-mono" style="flex:1;" />' +
        '      <button type="button" id="sms-add-btn"' +
        (smsState.busy || !smsState.newPhoneInput.trim() ? ' disabled' : '') +
        ' class="btn-cyan">' +
        (smsState.sendTestOnAdd ? 'Add &amp; Send Test' : 'Add Number') +
        '</button>' +
        '    </div>' +
        carrierButtonsHtml +
        '    <label style="display:inline-flex;align-items:center;gap:8px;color:#475569;cursor:pointer;user-select:none;">' +
        '      <input id="sms-test-on-add" type="checkbox"' +
        (smsState.sendTestOnAdd ? ' checked' : '') +
        ' />' +
        '      <span>Automatically save and send a test text to the new number when added</span>' +
        '    </label>' +
        recipientsHtml +
        '  </div>' +
        '  <div style="display:flex;flex-direction:column;gap:12px;font-size:12px;">' +
        '    <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">' +
        '      <span class="font-semibold text-slate-800">SMS Delivery Provider</span>' +
        '      <div class="segmented-bar">' +
        '        <button type="button" data-sms-provider="twilio" class="seg-btn' +
        (d.provider === 'twilio' ? ' active' : '') +
        '">Twilio SMS API</button>' +
        '        <button type="button" data-sms-provider="email_sms" class="seg-btn' +
        (d.provider === 'email_sms' ? ' active' : '') +
        '">Email-to-SMS (SMTP)</button>' +
        '        <button type="button" data-sms-provider="webhook" class="seg-btn' +
        (d.provider === 'webhook' ? ' active' : '') +
        '">Webhook</button>' +
        '      </div>' +
        '    </div>' +
        providerFieldsHtml +
        '    <div class="form-grid-3">' +
        '      <div><label class="field-label">Dry Cooldown (hours)</label><input id="sms-cooldown-hrs" type="number" step="0.5" min="0.25" value="' +
        escapeHtml(d.cooldown_hours) +
        '" class="field-input font-mono" /></div>' +
        '      <div><label class="field-label">Dry Hysteresis (%)</label><input id="sms-hysteresis" type="number" step="1" min="0" value="' +
        escapeHtml(d.hysteresis_pct) +
        '" class="field-input font-mono" /></div>' +
        '      <div><label class="field-label">Alert Log Retention (days)</label><input id="sms-retention-days" type="number" min="1" max="3650" step="1" value="' +
        escapeHtml(d.alert_log_retention_days) +
        '" class="field-input font-mono" /></div>' +
        '    </div>' +
        '    <div class="form-grid-2">' +
        '      <div><label class="field-label">Battery Cooldown (hours)</label><input id="sms-bat-cooldown-hrs" type="number" step="0.5" min="0.25" value="' +
        escapeHtml(d.battery_cooldown_hours != null ? d.battery_cooldown_hours : 12) +
        '" class="field-input font-mono" /></div>' +
        '      <div><label class="field-label">Battery Hysteresis (%)</label><input id="sms-bat-hysteresis" type="number" step="1" min="0" value="' +
        escapeHtml(d.battery_hysteresis_pct != null ? d.battery_hysteresis_pct : 5) +
        '" class="field-input font-mono" /></div>' +
        '    </div>' +
        '    <div class="subcard-slate" style="display:flex;flex-direction:column;gap:8px;">' +
        '      <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">' +
        '        <span class="font-semibold text-slate-800">Allowed Send Window (Quiet Hours)</span>' +
        sendWindowBadge +
        '      </div>' +
        '      <div class="form-grid-3">' +
        '        <div><label class="field-label">Start Time</label><input id="sms-win-start" type="time" value="' +
        escapeHtml(winParts[0]) +
        '" class="field-input font-mono" /></div>' +
        '        <div><label class="field-label">End Time</label><input id="sms-win-end" type="time" value="' +
        escapeHtml(winParts[1]) +
        '" class="field-input font-mono" /></div>' +
        '        <div><label class="field-label">Timezone</label><select id="sms-win-tz" class="field-select">' +
        '          <option value="America/Los_Angeles"' +
        (d.send_window_timezone === 'America/Los_Angeles' ? ' selected' : '') +
        '>Pacific (PST/PDT)</option>' +
        '          <option value="America/Denver"' +
        (d.send_window_timezone === 'America/Denver' ? ' selected' : '') +
        '>Mountain (MST/MDT)</option>' +
        '          <option value="America/Chicago"' +
        (d.send_window_timezone === 'America/Chicago' ? ' selected' : '') +
        '>Central (CST/CDT)</option>' +
        '          <option value="America/New_York"' +
        (d.send_window_timezone === 'America/New_York' ? ' selected' : '') +
        '>Eastern (EST/EDT)</option>' +
        '          <option value="UTC"' +
        (d.send_window_timezone === 'UTC' ? ' selected' : '') +
        '>UTC</option>' +
        '        </select></div>' +
        '      </div>' +
        '      <div style="font-size:11px;color:#64748b;">Automatic dry-soil &amp; low-battery texts/emails only send inside this window (default 9:00 AM – 7:00 PM PST). Alerts triggered during quiet hours hold without burning cooldown and send once the window opens. Manual Test buttons always send anytime.</div>' +
        '    </div>' +
        '  </div>' +
        '  <div style="display:flex;flex-direction:column;gap:8px;font-size:12px;">' +
        '    <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">' +
        '      <span class="font-semibold text-slate-800">Sensor Alert Cooldowns (Dry &amp; Battery)</span>' +
        '      <span class="font-mono" style="font-size:11px;color:#64748b;">Last SMS Sent: <strong class="text-slate-700">' +
        escapeHtml(lastAlertText) +
        '</strong></span>' +
        '    </div>' +
        '    <div id="sms-cooldown-list" class="scroll-box-40 divide-rows">' +
        renderSmsCooldownsHtml() +
        '    </div>' +
        '  </div>' +
        '  <div style="display:flex;flex-direction:column;gap:6px;font-size:12px;">' +
        '    <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">' +
        '      <span class="font-semibold text-slate-800">Text Message Payload Preview</span>' +
        '      <div class="segmented-bar">' +
        '        <button type="button" data-sms-preview="dry_soil" class="seg-btn' +
        (!isBatteryPreview ? ' active' : '') +
        '">Dry Soil Alert</button>' +
        '        <button type="button" data-sms-preview="low_battery" class="seg-btn' +
        (isBatteryPreview ? ' active' : '') +
        '">Low Battery Alert</button>' +
        '      </div>' +
        '    </div>' +
        '    <pre class="dark-pre font-mono">' +
        escapeHtml(previewBody) +
        '</pre>' +
        '  </div>' +
        testOutputHtml +
        '  <div class="modal-footer">' +
        '    <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;">' +
        '      <button type="button" id="sms-test-dry-btn"' +
        (smsState.busy || d.recipients.length === 0 ? ' disabled' : '') +
        ' class="btn-cyan-soft">Save &amp; Test Dry</button>' +
        '      <button type="button" id="sms-test-bat-btn"' +
        (smsState.busy || d.recipients.length === 0 ? ' disabled' : '') +
        ' class="btn-cyan-soft">Save &amp; Test Battery</button>' +
        '      <button type="button" id="sms-view-logs-btn" class="btn-secondary">View Alert Log</button>' +
        '    </div>' +
        '    <div style="display:flex;align-items:center;gap:8px;">' +
        '      <button type="button" id="sms-modal-cancel" class="btn-secondary">Close</button>' +
        '      <button type="submit"' +
        (smsState.busy ? ' disabled' : '') +
        ' class="btn-primary">Save SMS Settings</button>' +
        '    </div>' +
        '  </div>' +
        '</form>';

      smsBackdrop.classList.remove('hidden');
      bindSmsEvents();
    }

    function bindSmsEvents() {
      document.getElementById('sms-modal-close').addEventListener('click', closeSmsModal);
      document.getElementById('sms-modal-cancel').addEventListener('click', closeSmsModal);
      document.getElementById('sms-modal-form').addEventListener('submit', function (e) {
        e.preventDefault();
        saveSmsAlerts();
      });

      var phoneInp = document.getElementById('sms-new-phone');
      var addBtn = document.getElementById('sms-add-btn');
      phoneInp.addEventListener('input', function () {
        smsState.newPhoneInput = phoneInp.value;
        addBtn.disabled = smsState.busy || !smsState.newPhoneInput.trim();
      });
      phoneInp.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') {
          e.preventDefault();
          addPhoneNumber();
        }
      });
      addBtn.addEventListener('click', addPhoneNumber);

      document.getElementById('sms-test-on-add').addEventListener('change', function (e) {
        syncSmsInputsToDraft();
        smsState.sendTestOnAdd = e.target.checked;
        renderSmsModal();
      });

      smsBackdrop.querySelectorAll('button[data-carrier-domain]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          appendCarrierGateway(btn.getAttribute('data-carrier-domain'));
        });
      });

      var useSmtpBtn = document.getElementById('sms-use-smtp-user');
      if (useSmtpBtn) {
        useSmtpBtn.addEventListener('click', function () {
          syncSmsInputsToDraft();
          smsState.newPhoneInput = smsState.draft.smtp_username.trim();
          var inp = document.getElementById('sms-new-phone');
          if (inp) inp.value = smsState.newPhoneInput;
          document.getElementById('sms-add-btn').disabled = smsState.busy || !smsState.newPhoneInput.trim();
        });
      }

      smsBackdrop.querySelectorAll('button[data-test-recipient]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          sendTestSms([btn.getAttribute('data-test-recipient')]);
        });
      });

      smsBackdrop.querySelectorAll('button[data-remove-recipient]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncSmsInputsToDraft();
          var target = btn.getAttribute('data-remove-recipient');
          smsState.draft.recipients = smsState.draft.recipients.filter(function (x) {
            return x !== target;
          });
          renderSmsModal();
        });
      });

      smsBackdrop.querySelectorAll('button[data-sms-provider]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncSmsInputsToDraft();
          smsState.draft.provider = btn.getAttribute('data-sms-provider');
          renderSmsModal();
        });
      });

      smsBackdrop.querySelectorAll('button[data-sms-preview]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncSmsInputsToDraft();
          smsState.previewType = btn.getAttribute('data-sms-preview') || 'dry_soil';
          renderSmsModal();
        });
      });

      bindCooldownResetButtons(document.getElementById('sms-cooldown-list'));

      document.getElementById('sms-test-dry-btn').addEventListener('click', function () {
        sendTestSms(null, null, 'dry_soil');
      });
      document.getElementById('sms-test-bat-btn').addEventListener('click', function () {
        sendTestSms(null, null, 'low_battery');
      });
      document.getElementById('sms-view-logs-btn').addEventListener('click', function () {
        closeSmsModal();
        openAlertLogsModal();
      });
    }

    function bindCooldownResetButtons(container) {
      if (!container) return;
      container.querySelectorAll('button[data-reset-cooldown]').forEach(function (btn) {
        btn.addEventListener('click', async function () {
          var devId = btn.getAttribute('data-reset-cooldown');
          var resetType = btn.getAttribute('data-reset-type') || 'all';
          await deps.resetSensorCooldown(devId, resetType);
          updateSmsCooldownsIfOpen();
        });
      });
    }

    function updateSmsCooldownsIfOpen() {
      if (!smsState.open) return;
      var box = document.getElementById('sms-cooldown-list');
      if (box) {
        box.innerHTML = renderSmsCooldownsHtml();
        bindCooldownResetButtons(box);
      }
    }

    async function openSmsModal() {
      smsState.testOutput = null;
      try {
        var res = await fetch('api/sms-alerts');
        if (!res.ok) throw new Error('HTTP ' + res.status);
        var json = await res.json();
        smsState.draft = {
          enabled: !!json.enabled,
          provider: json.provider || 'twilio',
          recipients: Array.isArray(json.recipients) ? json.recipients.slice() : [],
          cooldown_hours: Number(json.cooldown_hours != null ? json.cooldown_hours : 12),
          hysteresis_pct: Number(json.hysteresis_pct != null ? json.hysteresis_pct : 5),
          battery_alert_enabled:
            json.battery_alert_enabled !== undefined ? !!json.battery_alert_enabled : true,
          battery_cooldown_hours: Number(
            json.battery_cooldown_hours != null ? json.battery_cooldown_hours : 12
          ),
          battery_hysteresis_pct: Number(
            json.battery_hysteresis_pct != null ? json.battery_hysteresis_pct : 5
          ),
          send_window: json.send_window || '09:00-19:00',
          send_window_timezone: json.send_window_timezone || 'America/Los_Angeles',
          alert_log_retention_days: Number(
            json.alert_log_retention_days != null ? json.alert_log_retention_days : 90
          ),
          twilio_account_sid: json.twilio_account_sid || '',
          twilio_auth_token: json.twilio_auth_token || '',
          twilio_from_number: json.twilio_from_number || '',
          smtp_host: json.smtp_host || 'smtp.gmail.com',
          smtp_port: Number(json.smtp_port != null ? json.smtp_port : 587),
          smtp_username: json.smtp_username || '',
          smtp_password: json.smtp_password || '',
          webhook_url: json.webhook_url || '',
          webhook_token: json.webhook_token || '',
        };
        smsState.open = true;
        renderSmsModal();
      } catch (_err) {
        deps.notify('err', 'Could not load SMS alert settings');
      }
    }

    // ------------------------------------------------------------------
    // 5. Sent Alert Log Viewer Modal
    // ------------------------------------------------------------------
    function closeAlertLogsModal() {
      logsState.open = false;
      logsBackdrop.classList.add('hidden');
      logsBackdrop.innerHTML = '';
    }

    async function fetchAlertLogs(deviceId) {
      logsState.loading = true;
      renderAlertLogsModal();
      try {
        var qs = new URLSearchParams({ limit: '250' });
        var targetDev = deviceId != null ? deviceId : logsState.deviceFilter;
        if (targetDev && targetDev !== 'ALL') {
          qs.set('device_id', targetDev);
        }
        var res = await fetch('api/sms-alerts/logs?' + qs.toString());
        if (!res.ok) throw new Error('HTTP ' + res.status);
        var json = await res.json();
        logsState.logs = Array.isArray(json.logs) ? json.logs : [];
        logsState.totalCount = Number(json.total_count != null ? json.total_count : 0);
        logsState.retentionDays = Number(json.retention_days != null ? json.retention_days : 90);
      } catch (_err) {
        deps.notify('err', 'Could not load sent alert log entries');
      } finally {
        logsState.loading = false;
        renderAlertLogsModal();
      }
    }

    async function handleClearAlertLogs() {
      if (logsState.clearing) return;
      logsState.clearing = true;
      renderAlertLogsModal();
      try {
        var res = await fetch('api/sms-alerts/logs', { method: 'DELETE' });
        var json = {};
        try {
          json = await res.json();
        } catch (_e) {
          json = {};
        }
        if (!res.ok || json.status === 'error') {
          throw new Error(json.message || 'HTTP ' + res.status);
        }
        logsState.logs = [];
        logsState.totalCount = 0;
        logsState.expandedId = null;
        var deleted = Number(json.deleted != null ? json.deleted : 0);
        deps.notify(
          'ok',
          deleted > 0
            ? 'Cleared ' + deleted + ' alert log entr' + (deleted === 1 ? 'y' : 'ies') + '.'
            : 'Alert log cleared.'
        );
        if (deps.fetchAll) {
          await deps.fetchAll();
        }
      } catch (err) {
        deps.notify(
          'err',
          'Could not clear alert log: ' + (err && err.message ? err.message : err)
        );
      } finally {
        logsState.clearing = false;
        renderAlertLogsModal();
      }
    }

    function renderAlertLogsModal() {
      if (!logsState.open) return;
      var st = deps.getState();
      var tz = st ? st.timezone : undefined;
      var sensors = (st && st.sensors) || [];
      var totalStoredLogs =
        logsState.deviceFilter === 'ALL'
          ? logsState.totalCount
          : Math.max(logsState.totalCount, (st && st.db_stats && st.db_stats.alert_logs_count) || 0);

      var visibleLogs = logsState.logs.filter(function (entry) {
        if (logsState.filter === 'sent') return entry.status === 'ok' || entry.status === 'partial';
        if (logsState.filter === 'errors')
          return entry.status === 'error' || (entry.errors && entry.errors.length > 0);
        return true;
      });

      var bodyHtml = '';
      if (logsState.loading && visibleLogs.length === 0) {
        bodyHtml = '<div class="table-loading">Loading alert log entries...</div>';
      } else if (visibleLogs.length === 0) {
        bodyHtml =
          '<div class="table-empty">' +
          '  <p class="empty-title">No alert log entries match this filter</p>' +
          '  <p class="empty-sub">Automatic dry-soil, low-battery, and manual test alerts are recorded here automatically.</p>' +
          '</div>';
      } else {
        bodyHtml =
          '<table class="fleet-table">' +
          '  <thead style="position:sticky;top:0;">' +
          '    <tr>' +
          '      <th>Date / Time</th>' +
          '      <th>Sensor</th>' +
          '      <th>Type</th>' +
          '      <th class="text-right">Metric</th>' +
          '      <th>Provider &amp; Recipients</th>' +
          '      <th>Status</th>' +
          '      <th class="text-right">Message</th>' +
          '    </tr>' +
          '  </thead>' +
          '  <tbody>' +
          visibleLogs
            .map(function (entry) {
              var isExpanded = logsState.expandedId === entry.id;
              var isBat = entry.alert_type === 'low_battery';
              var typeLabel = entry.is_test
                ? isBat
                  ? 'Test · Low Battery'
                  : 'Test · Dry Soil'
                : isBat
                ? 'Low Battery'
                : 'Dry Alert';
              var metricHtml = isBat
                ? '<div>Bat ' +
                  (entry.battery_pct !== null && entry.battery_pct !== undefined
                    ? entry.battery_pct.toFixed(1) + '%'
                    : '--') +
                  '</div>' +
                  '<div class="bat-volt-sub">' +
                  (entry.battery_v !== null && entry.battery_v !== undefined
                    ? entry.battery_v.toFixed(2) + 'V'
                    : '') +
                  '</div>'
                : '<div>' +
                  (entry.moisture_pct !== null && entry.moisture_pct !== undefined
                    ? entry.moisture_pct.toFixed(1) + '%'
                    : '--') +
                  '</div>' +
                  '<div class="bat-volt-sub">' +
                  (entry.voltage !== null && entry.voltage !== undefined
                    ? entry.voltage.toFixed(3) + 'V'
                    : '') +
                  '</div>';
              var statusClass =
                entry.status === 'ok'
                  ? 'text-emerald-700 font-semibold'
                  : entry.status === 'partial'
                  ? 'text-amber-700 font-semibold'
                  : 'text-rose-700 font-semibold';
              var statusLabel =
                entry.status === 'ok' ? 'SENT' : entry.status === 'partial' ? 'PARTIAL' : 'FAILED';
              var recips = (entry.sent && entry.sent.length ? entry.sent : entry.recipients) || [];
              var rowHtml =
                '<tr style="vertical-align:top;">' +
                '  <td class="font-mono tabular-nums text-slate-700 whitespace-nowrap">' +
                escapeHtml(formatLiveDateTime(entry.ts * 1000, tz)) +
                '</td>' +
                '  <td>' +
                '    <div class="font-medium text-slate-900">' +
                escapeHtml(entry.friendly_name || entry.device_id) +
                '</div>' +
                '    <div class="node-sub font-mono">' +
                escapeHtml(entry.device_id) +
                (entry.zone ? ' · ' + escapeHtml(entry.zone) : '') +
                '</div>' +
                '  </td>' +
                '  <td class="text-slate-700 whitespace-nowrap">' +
                escapeHtml(typeLabel) +
                '</td>' +
                '  <td class="text-right font-mono tabular-nums text-slate-800 whitespace-nowrap">' +
                metricHtml +
                '  </td>' +
                '  <td>' +
                '    <div class="font-mono text-slate-800">' +
                escapeHtml(entry.provider) +
                ' · ' +
                (entry.sent ? entry.sent.length : 0) +
                '/' +
                (entry.recipients ? entry.recipients.length : 0) +
                ' sent</div>' +
                '    <div class="node-sub font-mono" style="max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' +
                (escapeHtml(recips.join(', ')) || '--') +
                '</div>' +
                '  </td>' +
                '  <td class="state-cell whitespace-nowrap ' +
                statusClass +
                '">' +
                statusLabel +
                '</td>' +
                '  <td class="text-right whitespace-nowrap">' +
                '    <button type="button" data-toggle-log="' +
                entry.id +
                '" class="btn-link-cyan">' +
                (isExpanded ? 'Hide' : 'Details') +
                '</button>' +
                '  </td>' +
                '</tr>';

              if (isExpanded) {
                rowHtml +=
                  '<tr style="background:rgba(248,250,252,0.7);">' +
                  '  <td colspan="7" style="padding:12px 16px;">' +
                  (entry.errors && entry.errors.length > 0
                    ? '<div class="alert-box-rose" style="margin-bottom:8px;">Errors: ' +
                      escapeHtml(entry.errors.join(' | ')) +
                      '</div>'
                    : '') +
                  '    <pre class="dark-pre font-mono">' +
                  escapeHtml(entry.message_body || '(no message body captured)') +
                  '</pre>' +
                  '  </td>' +
                  '</tr>';
              }
              return rowHtml;
            })
            .join('') +
          '  </tbody>' +
          '</table>';
      }

      logsBackdrop.innerHTML =
        '<div class="modal-panel modal-5xl">' +
        '  <div class="modal-header">' +
        '    <div>' +
        '      <h3 id="alert-logs-modal-title" class="modal-title">' +
        ICON_SCROLL +
        ' Sent Alert Log</h3>' +
        '      <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px;color:#64748b;margin-top:2px;" class="tabular-nums">' +
        '        <span>' +
        logsState.totalCount +
        ' stored entr' +
        (logsState.totalCount === 1 ? 'y' : 'ies') +
        '</span>' +
        '        <span aria-hidden="true">·</span>' +
        '        <span>Retained ' +
        logsState.retentionDays +
        ' day' +
        (logsState.retentionDays === 1 ? '' : 's') +
        '</span>' +
        '        <span aria-hidden="true">·</span>' +
        '        <button type="button" id="logs-change-retention" class="btn-link-cyan">Change retention</button>' +
        '      </div>' +
        '    </div>' +
        '    <button type="button" id="logs-modal-close" class="modal-close-btn">' +
        ICON_X +
        '</button>' +
        '  </div>' +
        '  <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;font-size:12px;">' +
        '    <div class="segmented-bar">' +
        '      <button type="button" data-log-tab="all" class="seg-btn' +
        (logsState.filter === 'all' ? ' active' : '') +
        '">All</button>' +
        '      <button type="button" data-log-tab="sent" class="seg-btn' +
        (logsState.filter === 'sent' ? ' active' : '') +
        '">Sent</button>' +
        '      <button type="button" data-log-tab="errors" class="seg-btn' +
        (logsState.filter === 'errors' ? ' active' : '') +
        '">Errors</button>' +
        '    </div>' +
        '    <div style="display:flex;align-items:center;gap:8px;">' +
        '      <select id="logs-device-filter" class="field-select" style="width:auto;">' +
        '        <option value="ALL"' +
        (logsState.deviceFilter === 'ALL' ? ' selected' : '') +
        '>All Sensors</option>' +
        sensors
          .map(function (s) {
            return (
              '<option value="' +
              escapeHtml(s.device_id) +
              '"' +
              (logsState.deviceFilter === s.device_id ? ' selected' : '') +
              '>' +
              escapeHtml(s.friendly_name) +
              ' (' +
              escapeHtml(s.device_id) +
              ')</option>'
            );
          })
          .join('') +
        '      </select>' +
        '      <button type="button" id="logs-refresh-btn"' +
        (logsState.loading || logsState.clearing ? ' disabled' : '') +
        ' class="btn-secondary">' +
        ICON_REFRESH +
        ' Refresh</button>' +
        '      <button type="button" id="logs-clear-btn"' +
        (logsState.loading || logsState.clearing || totalStoredLogs === 0 ? ' disabled' : '') +
        ' class="btn-rose-soft" title="Delete all alert log entries immediately">' +
        ICON_TRASH +
        (logsState.clearing ? ' Clearing...' : ' Clear log') +
        '</button>' +
        '    </div>' +
        '  </div>' +
        '  <div class="scroll-box-logs">' +
        bodyHtml +
        '  </div>' +
        '  <div class="modal-footer-end" style="border-top:none;padding-top:4px;">' +
        '    <button type="button" id="logs-modal-ok" class="btn-primary">Close</button>' +
        '  </div>' +
        '</div>';

      logsBackdrop.classList.remove('hidden');

      document.getElementById('logs-modal-close').addEventListener('click', closeAlertLogsModal);
      document.getElementById('logs-modal-ok').addEventListener('click', closeAlertLogsModal);
      document.getElementById('logs-change-retention').addEventListener('click', function () {
        closeAlertLogsModal();
        openSmsModal();
      });

      logsBackdrop.querySelectorAll('button[data-log-tab]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          logsState.filter = btn.getAttribute('data-log-tab');
          renderAlertLogsModal();
        });
      });

      document.getElementById('logs-device-filter').addEventListener('change', function (e) {
        logsState.deviceFilter = e.target.value;
        fetchAlertLogs(logsState.deviceFilter);
      });

      document.getElementById('logs-refresh-btn').addEventListener('click', function () {
        fetchAlertLogs();
      });

      document.getElementById('logs-clear-btn').addEventListener('click', function () {
        handleClearAlertLogs();
      });

      logsBackdrop.querySelectorAll('button[data-toggle-log]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          var id = Number(btn.getAttribute('data-toggle-log'));
          logsState.expandedId = logsState.expandedId === id ? null : id;
          renderAlertLogsModal();
        });
      });
    }

    async function openAlertLogsModal() {
      logsState.open = true;
      renderAlertLogsModal();
      await fetchAlertLogs();
    }

    // ------------------------------------------------------------------
    // 6. ESPHome YAML Compiler & USB / OTA Flasher Modal
    // ------------------------------------------------------------------
    function stopFlashPoll() {
      if (flashState.pollTimer) {
        global.clearTimeout(flashState.pollTimer);
        flashState.pollTimer = null;
      }
    }

    function closeFlashModal() {
      stopFlashPoll();
      flashState.open = false;
      flashBackdrop.classList.add('hidden');
      flashBackdrop.innerHTML = '';
    }

    function syncFlashInputsToState() {
      if (!flashState.open) return;
      var el = function (id) {
        return document.getElementById(id);
      };
      if (el('flash-usb-select')) flashState.selectedUsbPort = el('flash-usb-select').value;
      if (el('flash-ota-input')) flashState.otaTarget = el('flash-ota-input').value;
      if (el('flash-filename-input')) flashState.filename = el('flash-filename-input').value;
      if (el('flash-device-yaml')) flashState.deviceYaml = el('flash-device-yaml').value;
      if (el('flash-secrets-yaml')) flashState.secretsYaml = el('flash-secrets-yaml').value;
      if (el('flash-auto-secrets')) flashState.autoFillSecrets = el('flash-auto-secrets').checked;
      if (el('flash-remote-host')) flashState.remoteConfig.host = el('flash-remote-host').value;
      if (el('flash-remote-port')) {
        flashState.remoteConfig.port = parseInt(el('flash-remote-port').value, 10) || 22;
      }
      if (el('flash-remote-user')) flashState.remoteConfig.username = el('flash-remote-user').value;
      if (el('flash-remote-password')) flashState.remoteConfig.password = el('flash-remote-password').value;
      if (el('flash-remote-ssh-key')) flashState.remoteConfig.ssh_private_key = el('flash-remote-ssh-key').value;
      if (el('flash-remote-cache-dir')) {
        flashState.remoteConfig.cache_dir = el('flash-remote-cache-dir').value;
      }
      if (el('flash-remote-clean-secrets')) {
        flashState.remoteConfig.clean_remote_secrets = el('flash-remote-clean-secrets').checked;
      }
    }

    function applyFlashStateSnapshot(json, keepEdits) {
      flashState.esphomeAvailable = !!json.esphome_available;
      flashState.esphomeVersion = json.esphome_version || '';
      flashState.platformioDir = json.platformio_dir || '/data/.platformio';
      flashState.cache = json.cache || null;
      flashState.cachedBins = Array.isArray(json.cached_bins) ? json.cached_bins : [];
      flashState.usbPorts = Array.isArray(json.usb_ports) ? json.usb_ports : [];
      flashState.presets = Array.isArray(json.presets) ? json.presets : [];
      flashState.savedDevices = Array.isArray(json.devices) ? json.devices : [];

      if (json.remote_build && (!keepEdits || !flashState.remoteConfig.host)) {
        flashState.remoteConfig = {
          enabled: !!json.remote_build.enabled,
          host: String(json.remote_build.host || ''),
          port: Number(json.remote_build.port || 22),
          username: String(json.remote_build.username || ''),
          auth_mode: json.remote_build.auth_mode === 'ssh_key' ? 'ssh_key' : 'password',
          password: String(json.remote_build.password || ''),
          ssh_private_key: String(json.remote_build.ssh_private_key || ''),
          cache_dir: String(json.remote_build.cache_dir || '~/.cache/soilmonitor-esphome'),
          clean_remote_secrets:
            json.remote_build.clean_remote_secrets === undefined
              ? true
              : !!json.remote_build.clean_remote_secrets,
        };
        if (!keepEdits && json.remote_build.enabled && json.remote_build.host) {
          flashState.buildHost = 'remote';
        }
      }

      if (flashState.usbPorts.length > 0) {
        var stillPresent = flashState.usbPorts.some(function (p) {
          return p.port === flashState.selectedUsbPort;
        });
        if (!flashState.selectedUsbPort || !stillPresent) {
          flashState.selectedUsbPort = flashState.usbPorts[0].port;
        }
      } else if (!flashState.usbPorts.length) {
        flashState.selectedUsbPort = '';
      }

      if (json.secrets) {
        flashState.secretsRedactedCount = Number(json.secrets.redacted_count || 0);
        flashState.missingWifi = Array.isArray(json.secrets.missing_wifi)
          ? json.secrets.missing_wifi
          : [];
        if (!keepEdits || !flashState.secretsYaml) {
          flashState.secretsYaml = String(json.secrets.content || '');
        }
      }

      if (!keepEdits || !flashState.deviceYaml) {
        if (flashState.savedDevices.length > 0) {
          flashState.filename = flashState.savedDevices[0].filename;
          flashState.deviceYaml = flashState.savedDevices[0].content;
          flashState.selectedTemplateKey = 'saved:' + flashState.savedDevices[0].filename;
        } else if (flashState.presets.length > 0) {
          flashState.filename = flashState.presets[0].filename;
          flashState.deviceYaml = flashState.presets[0].content;
          flashState.selectedTemplateKey = 'preset:' + flashState.presets[0].id;
        }
      }

      if (json.active_job) {
        flashState.activeJob = json.active_job;
        if (json.active_job.build_host === 'remote') {
          flashState.buildHost = 'remote';
        }
      }
    }

    function updateFlashJobConsoleOnly() {
      var job = flashState.activeJob;
      var statusEl = document.getElementById('flash-job-status-line');
      var preEl = document.getElementById('flash-log-pre');
      var cancelBtn = document.getElementById('flash-cancel-job-btn');
      var buildBtn = document.getElementById('flash-build-flash-btn');
      var step3BuildDdBtn = document.getElementById('flash-step3-build-dd-btn');
      var compileLocalBtn = document.getElementById('flash-compile-local-btn');
      var compileRemoteBtn = document.getElementById('flash-compile-remote-btn');
      var uploadBtn = document.getElementById('flash-upload-only-btn');
      var running = !!(job && job.status === 'running');

      if (statusEl) {
        statusEl.innerHTML = renderFlashJobStatusInner(job);
      }
      if (preEl) {
        var lines = job && Array.isArray(job.logs) ? job.logs : [];
        preEl.textContent = lines.length
          ? lines.join('\n')
          : 'Ready. Review your target settings above, then choose an action from Build actions.';
        preEl.scrollTop = preEl.scrollHeight;
      }
      if (cancelBtn) cancelBtn.disabled = !running;
      var closeModalBtn = document.getElementById('flash-close-btn');
      if (closeModalBtn) {
        closeModalBtn.textContent = job && job.status === 'ok' ? 'Close' : 'Cancel';
      }
      var actionDisabled = running || flashState.busy || flashState.saveBusy || flashState.mergeBusy || flashState.cleanBusy || flashState.probeBusy || !flashState.esphomeAvailable;
      if (buildBtn) buildBtn.disabled = actionDisabled;
      if (step3BuildDdBtn) step3BuildDdBtn.disabled = actionDisabled;
      if (compileLocalBtn) compileLocalBtn.disabled = actionDisabled;
      if (compileRemoteBtn) compileRemoteBtn.disabled = actionDisabled;
      if (uploadBtn) uploadBtn.disabled = actionDisabled;
      var saveYamlBtn = document.getElementById('flash-save-yaml-btn');
      if (saveYamlBtn) saveYamlBtn.disabled = running || flashState.busy || flashState.saveBusy || flashState.mergeBusy;
      var mergeBtn = document.getElementById('flash-merge-template-btn');
      if (mergeBtn) mergeBtn.disabled = running || flashState.busy || flashState.saveBusy || flashState.mergeBusy;
      var envWrap = document.getElementById('flash-env-banner-wrap');
      if (envWrap) {
        envWrap.innerHTML = buildFlashEnvBannerHtml();
        bindFlashCacheButtons();
      }
    }

    function renderFlashJobStatusInner(job) {
      if (!job) {
        return '<span class="font-mono text-slate-500">Idle · No compile/flash job started in this session.</span>';
      }
      var tone =
        job.status === 'ok'
          ? 'text-emerald-700 font-semibold'
          : job.status === 'running'
          ? 'text-cyan-700 font-semibold'
          : job.status === 'cancelled'
          ? 'text-amber-700 font-semibold'
          : 'text-rose-700 font-semibold';
      var seeded =
        job.seeded_secrets && job.seeded_secrets.length
          ? ' · Auto-seeded: ' + escapeHtml(job.seeded_secrets.join(', '))
          : '';
      var errTail = job.error ? ' · ' + escapeHtml(job.error) : '';
      return (
        '<span class="font-mono">' +
        'Job <strong class="text-slate-900">' +
        escapeHtml(job.job_id) +
        '</strong> · <span class="' +
        tone +
        '">' +
        escapeHtml(String(job.status || '').toUpperCase()) +
        ' (' +
        escapeHtml(job.phase || '') +
        ')</span> · ' +
        escapeHtml(job.filename) +
        ' &rarr; ' +
        escapeHtml(job.target_device) +
        ' · ' +
        escapeHtml(job.elapsed_s != null ? job.elapsed_s + 's' : '0s') +
        seeded +
        errTail +
        '</span>'
      );
    }

    function scheduleFlashJobPoll(jobId) {
      stopFlashPoll();
      if (!flashState.open || !jobId) return;
      flashState.pollTimer = global.setTimeout(async function () {
        if (!flashState.open) return;
        try {
          var res = await fetch('api/esphome/jobs/' + encodeURIComponent(jobId));
          if (res.ok) {
            var json = await res.json();
            if (json.job) {
              flashState.activeJob = json.job;
              updateFlashJobConsoleOnly();
              if (json.job.status === 'running') {
                scheduleFlashJobPoll(jobId);
                return;
              }
              refreshRemoteCardOnly();
              refreshFlashSecretsAndDevices();
              if (
                json.job.build_host === 'remote' ||
                (flashState.buildHost === 'remote' && json.job.mode !== 'upload_only')
              ) {
                probeRemoteHostSilently();
              }

              if (json.job.status === 'ok') {
                var otaCtx = flashState.pendingOtaContext;
                if (otaCtx && otaCtx.awaitingWake && json.job.mode === 'compile_only') {
                  otaCtx.awaitingWake = false;
                  await continueOtaFlashAfterCompile(otaCtx);
                  return;
                }
                if (otaCtx && (json.job.mode === 'upload_only' || json.job.mode === 'compile_and_flash')) {
                  flashState.pendingOtaContext = null;
                  if (otaCtx.autoEnabledKeepAwake && otaCtx.restoreSleepAfter && otaCtx.sensor) {
                    try {
                      await fetch(
                        'api/sensors/' + encodeURIComponent(otaCtx.sensor.device_id) + '/keep-awake',
                        {
                          method: 'POST',
                          headers: { 'Content-Type': 'application/json' },
                          body: JSON.stringify({ keep_awake: false }),
                        }
                      );
                      deps.notify(
                        'ok',
                        'OTA flash finished for ' + json.job.filename + ' · Deep Sleep restored (ON) for ' + otaCtx.sensor.device_id
                      );
                      if (deps.fetchAll) deps.fetchAll();
                    } catch (_kaErr) {
                      deps.notify('ok', 'ESPHome ' + json.job.mode + ' finished for ' + json.job.filename);
                    }
                  } else {
                    deps.notify('ok', 'ESPHome ' + json.job.mode + ' finished for ' + json.job.filename);
                    if (deps.fetchAll) deps.fetchAll();
                  }
                } else {
                  deps.notify('ok', 'ESPHome ' + json.job.mode + ' finished for ' + json.job.filename);
                }
              } else if (json.job.status === 'error') {
                flashState.pendingOtaContext = null;
                deps.notify('err', json.job.error || 'ESPHome job failed');
              } else if (json.job.status === 'cancelled') {
                flashState.pendingOtaContext = null;
              }
            }
          }
        } catch (_err) {
          if (flashState.open && flashState.activeJob && flashState.activeJob.status === 'running') {
            scheduleFlashJobPoll(jobId);
          }
        }
      }, 1000);
    }

    async function probeRemoteHostSilently() {
      if (!flashState.open) return;
      var rc = flashState.remoteConfig || {};
      var hasCred =
        rc.auth_mode === 'ssh_key'
          ? !!String(rc.ssh_private_key || '').trim()
          : !!String(rc.password || '');
      if (!String(rc.host || '').trim() || !String(rc.username || '').trim() || !hasCred) {
        return;
      }
      if (flashState.remoteBusy) return;
      flashState.remoteBusy = true;
      refreshRemoteCardOnly();
      try {
        var res = await fetch('api/esphome/remote-test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(buildRemoteHostPayload()),
        });
        var json = await res.json();
        if (res.ok && json.remote) {
          flashState.remoteProbe = json.remote;
        }
      } catch (_err) {
        // Silent background cache probe on job finish / modal open
      } finally {
        flashState.remoteBusy = false;
        if (flashState.open) {
          refreshRemoteCardOnly();
        }
      }
    }

    async function refreshFlashSecretsAndDevices() {
      try {
        var res = await fetch('api/esphome/state');
        if (!res.ok) return;
        var json = await res.json();
        flashState.savedDevices = Array.isArray(json.devices) ? json.devices : [];
        if (Array.isArray(json.cached_bins)) {
          flashState.cachedBins = json.cached_bins;
          var binWrap = document.getElementById('flash-cached-bin-wrap');
          if (binWrap) {
            var nextBinHtml = buildFlashBinBadgeHtml();
            binWrap.innerHTML = nextBinHtml;
            binWrap.classList.toggle('hidden', !nextBinHtml);
          }
        }
        if (json.cache) {
          flashState.cache = json.cache;
          var envWrap = document.getElementById('flash-env-banner-wrap');
          if (envWrap) {
            envWrap.innerHTML = buildFlashEnvBannerHtml();
            bindFlashCacheButtons();
          }
        }
        if (json.secrets) {
          flashState.secretsRedactedCount = Number(json.secrets.redacted_count || 0);
          flashState.missingWifi = Array.isArray(json.secrets.missing_wifi)
            ? json.secrets.missing_wifi
            : [];
          flashState.secretsYaml = String(json.secrets.content || '');
          var secArea = document.getElementById('flash-secrets-yaml');
          if (secArea && document.activeElement !== secArea) {
            secArea.value = flashState.secretsYaml;
          }
        }
      } catch (_err) {
        // Non-fatal refresh error
      }
    }

    function buildRemoteHostPayload() {
      var rc = flashState.remoteConfig;
      return {
        enabled: flashState.buildHost === 'remote',
        host: String(rc.host || '').trim(),
        port: Number(rc.port || 22),
        username: String(rc.username || '').trim(),
        auth_mode: rc.auth_mode === 'ssh_key' ? 'ssh_key' : 'password',
        password: String(rc.password || ''),
        ssh_private_key: String(rc.ssh_private_key || ''),
        cache_dir: String(rc.cache_dir || '~/.cache/soilmonitor-esphome').trim() || '~/.cache/soilmonitor-esphome',
        clean_remote_secrets: !!rc.clean_remote_secrets,
      };
    }

    async function saveRemoteBuildConfig() {
      syncFlashInputsToState();
      flashState.remoteBusy = true;
      flashState.errorMsg = '';
      flashState.remoteNotice = '';
      renderFlashModal();
      try {
        var res = await fetch('api/esphome/remote-config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(buildRemoteHostPayload()),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Could not save remote build settings');
        if (json.remote_build) {
          flashState.remoteConfig = Object.assign({}, flashState.remoteConfig, json.remote_build);
        }
        flashState.remoteNotice = 'Saved [remote_build] settings cleanly to /data/parms.ini (<REDACTED> masked).';
        deps.notify('ok', 'Saved remote build settings to /data/parms.ini');
      } catch (err) {
        flashState.errorMsg = err && err.message ? err.message : 'Save remote settings failed';
      } finally {
        flashState.remoteBusy = false;
        renderFlashModal();
      }
    }

    async function testRemoteBuildHost() {
      syncFlashInputsToState();
      flashState.remoteBusy = true;
      flashState.errorMsg = '';
      flashState.remoteNotice = '';
      renderFlashModal();
      try {
        var res = await fetch('api/esphome/remote-test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(buildRemoteHostPayload()),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Remote SSH connection check failed');
        flashState.remoteProbe = json.remote || null;
        var r = json.remote || {};
        flashState.remoteNotice =
          'Connected to ' +
          (r.username || '') +
          '@' +
          (r.host || '') +
          ':' +
          (r.port || 22) +
          ' (' +
          (r.os || 'Linux') +
          ', ' +
          (r.cpu_cores || 1) +
          ' cores' +
          (r.ram_mb ? ', ' + r.ram_mb + ' MB RAM' : '') +
          ').';
        deps.notify('ok', 'Remote build host SSH check succeeded');
      } catch (err) {
        flashState.remoteProbe = null;
        flashState.errorMsg = err && err.message ? err.message : 'Remote SSH check failed';
      } finally {
        flashState.remoteBusy = false;
        renderFlashModal();
      }
    }

    async function executeRemoteCacheClean(scope) {
      syncFlashInputsToState();
      flashState.remoteBusy = true;
      flashState.errorMsg = '';
      flashState.remoteNotice = '';
      renderFlashModal();
      try {
        var res = await fetch('api/esphome/cache/clean', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            target: 'remote',
            scope: scope,
            remote_config: buildRemoteHostPayload(),
          }),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Remote cache cleanup failed');
        if (json.remote) {
          flashState.remoteProbe = json.remote;
        }
        flashState.confirmRemoteCleanScope = '';
        flashState.remoteNotice =
          'Cleaned remote ' + scope + ' cache (freed ' + (json.freed_human || '0 B') + ').';
        deps.notify('ok', flashState.remoteNotice);
      } catch (err) {
        flashState.errorMsg = err && err.message ? err.message : 'Remote cache cleanup failed';
        deps.notify('err', flashState.errorMsg);
      } finally {
        flashState.remoteBusy = false;
        renderFlashModal();
      }
    }

    async function executeFlashCacheClean(scope) {
      flashState.cleanBusy = true;
      flashState.errorMsg = '';
      var envWrap = document.getElementById('flash-env-banner-wrap');
      if (envWrap) {
        envWrap.innerHTML = buildFlashEnvBannerHtml();
        bindFlashCacheButtons();
      }
      try {
        var res = await fetch('api/esphome/cache/clean', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ scope: scope }),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Cache cleanup failed');
        if (json.cache) {
          flashState.cache = json.cache;
        }
        if (scope === 'build' || scope === 'all') {
          flashState.cachedBins = [];
        }
        flashState.confirmCleanScope = '';
        var label =
          scope === 'all'
            ? 'build & toolchain caches'
            : scope === 'toolchains'
            ? 'PlatformIO toolchain cache'
            : 'ESPHome build cache';
        deps.notify('ok', 'Cleaned ' + label + ' (freed ' + (json.freed_human || '0 B') + '). YAML & secrets preserved.');
      } catch (err) {
        flashState.errorMsg = err && err.message ? err.message : 'Cache cleanup failed';
        deps.notify('err', flashState.errorMsg);
      } finally {
        flashState.cleanBusy = false;
        syncFlashInputsToState();
        renderFlashModal();
      }
    }

    async function rescanUsbPorts() {
      syncFlashInputsToState();
      try {
        var res = await fetch('api/esphome/usb-ports');
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Scan failed');
        flashState.usbPorts = Array.isArray(json.usb_ports) ? json.usb_ports : [];
        flashState.targetProbe = null;
        flashState.pendingRenameConfirm = null;
        if (flashState.usbPorts.length > 0) {
          var exists = flashState.usbPorts.some(function (p) {
            return p.port === flashState.selectedUsbPort;
          });
          if (!exists) flashState.selectedUsbPort = flashState.usbPorts[0].port;
          deps.notify('ok', 'Detected ' + flashState.usbPorts.length + ' USB serial port(s)');
        } else {
          flashState.selectedUsbPort = '';
          deps.notify('err', 'No /dev/ttyACM* or /dev/ttyUSB* ports detected');
        }
        renderFlashModal();
      } catch (err) {
        deps.notify('err', err && err.message ? err.message : 'USB scan failed');
      }
    }

    function resolveFlashTargetSensor() {
      var st = deps.getState ? deps.getState() : null;
      var sensors = (st && Array.isArray(st.sensors) ? st.sensors : []) || [];
      if (!sensors.length) return null;

      if (flashState.targetSensorId) {
        var direct = sensors.find(function (s) {
          return s.device_id === flashState.targetSensorId;
        });
        if (direct) return direct;
      }

      var yamlNode = extractYamlNodeName(flashState.deviceYaml).toLowerCase();
      var stem = filenameStem(flashState.filename).toLowerCase();
      var otaHost = String(flashState.otaTarget || '').trim().toLowerCase().replace(/\.local$/, '');

      return (
        sensors.find(function (s) {
          var idL = String(s.device_id || '').toLowerCase();
          var nnL = String(s.node_name || '').toLowerCase();
          var ipL = String(s.ip_address || '').toLowerCase();
          return (
            (yamlNode && (idL === yamlNode || nnL === yamlNode || idL.replace(/_/g, '-') === yamlNode)) ||
            (stem && (idL === stem || nnL === stem || idL.replace(/_/g, '-') === stem)) ||
            (otaHost && (ipL === otaHost || idL === otaHost || nnL === otaHost))
          );
        }) || null
      );
    }

    function extractYamlFwVersion(yamlText) {
      var m = String(yamlText || '').match(/^[ \t]*firmware_version[ \t]*:[ \t]*["']?([^"'\r\n#]+)["']?/m);
      return m && m[1] ? m[1].trim() : '';
    }

    function parseSemver3(verStr) {
      var m = String(verStr || '').trim().match(/^(\d+)\.(\d+)\.(\d+)/);
      if (!m) return null;
      return [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10)];
    }

    function matchPresetForCurrentYaml() {
      var presets = flashState.presets || [];
      if (!presets.length) return null;
      var sel = String(flashState.selectedTemplateKey || '');
      if (sel.indexOf('preset:') === 0) {
        var pid = sel.slice(7);
        var exp = presets.find(function (p) { return p.id === pid; });
        if (exp) return exp;
      }
      var yamlL = String(flashState.deviceYaml || '').toLowerCase();
      var stem = filenameStem(flashState.filename).toLowerCase();
      var node = extractYamlNodeName(flashState.deviceYaml).toLowerCase();
      var sensor = resolveFlashTargetSensor();
      var chipL = String((sensor && sensor.chip) || flashState.targetChip || '').toLowerCase();

      if (stem === 'device1' || stem === 'device-1' || node === 'device1' || node === 'device-1') {
        return presets.find(function (p) { return p.id === 'device1_s3'; }) || presets[0];
      }
      if (stem === 'esphome-camera' || stem === 'esphome_camera' || node === 'esphome-camera' || node === 'esphome_camera') {
        return presets.find(function (p) { return p.id === 'esphome_camera'; }) || presets[0];
      }
      if (yamlL.indexOf('aht10:') !== -1 || (yamlL.indexOf('pir') !== -1 && yamlL.indexOf('esp32_camera:') === -1)) {
        return presets.find(function (p) { return p.id === 'device1_s3'; }) || presets[0];
      }
      if (yamlL.indexOf('esp32_camera:') !== -1 && yamlL.indexOf('soil_voltage') === -1) {
        return presets.find(function (p) { return p.id === 'esphome_camera'; }) || presets[0];
      }
      if (chipL.indexOf('c3') !== -1 || yamlL.indexOf('esp32c3') !== -1 || stem.indexOf('c3') === 0) {
        return presets.find(function (p) { return p.id === 'moisture_c3'; }) || presets[0];
      }
      return presets.find(function (p) { return p.id === 'moisture_s3'; }) || presets[0];
    }

    function isPureCameraYamlText(yamlText) {
      var yl = String(yamlText || '').toLowerCase();
      if (yl.indexOf('esp32_camera:') === -1) return false;
      var soilMarkers = [
        'soil_voltage',
        'soil_moisture',
        'soil_monitor',
        'dry_voltage',
        'wet_voltage',
        'aht10:',
        'sleep_checker',
        '/moisture',
      ];
      if (soilMarkers.some(function (m) { return yl.indexOf(m) !== -1; })) return false;
      if (/^[ \t]*(?:device_name|name)\s*:\s*["']?device1["']?\s*(?:#.*)?$/m.test(yl)) return false;
      var stem = filenameStem(flashState.filename).toLowerCase();
      var node = extractYamlNodeName(yamlText).toLowerCase();
      var sel = String(flashState.selectedTemplateKey || '');
      if (
        sel === 'preset:esphome_camera' ||
        stem === 'esphome-camera' ||
        stem === 'esphome_camera' ||
        node === 'esphome-camera' ||
        node === 'esphome_camera'
      ) {
        return false;
      }
      return true;
    }

    function hasEsphomeI2cConflict(yamlText) {
      var text = String(yamlText || '').replace(/\r\n/g, '\n');
      return (
        /^i2c\s*:/m.test(text) &&
        /^esp32_camera\s*:/m.test(text) &&
        /^[ \t]+i2c_pins\s*:/m.test(text)
      );
    }

    function computeFlashMergeMeta() {
      var curYaml = String(flashState.deviceYaml || '');
      var pureCamera = isPureCameraYamlText(curYaml);
      var hasI2cConflict = hasEsphomeI2cConflict(curYaml);
      var curFw = extractYamlFwVersion(curYaml);
      var preset = pureCamera ? null : matchPresetForCurrentYaml();
      var tplFw = preset ? extractYamlFwVersion(preset.content) : '';
      var curSem = parseSemver3(curFw);
      var tplSem = parseSemver3(tplFw);
      var behindSemver = false;
      if (!pureCamera) {
        if (!curFw && tplFw) {
          behindSemver = true;
        } else if (curSem && tplSem) {
          if (curSem[0] !== tplSem[0]) behindSemver = curSem[0] < tplSem[0];
          else if (curSem[1] !== tplSem[1]) behindSemver = curSem[1] < tplSem[1];
          else behindSemver = curSem[2] < tplSem[2];
        }
      }
      var missingHandlers = [];
      if (preset) {
        if (preset.content.indexOf('/read_now') !== -1 && curYaml.indexOf('/read_now') === -1) missingHandlers.push('read_now');
        if (preset.content.indexOf('/restart') !== -1 && curYaml.indexOf('/restart') === -1) missingHandlers.push('restart');
        if (preset.content.indexOf('platform: restart') !== -1 && curYaml.indexOf('platform: restart') === -1) missingHandlers.push('restart button');
        if (preset.content.indexOf('sleep_checker') !== -1 && curYaml.indexOf('sleep_checker') === -1) missingHandlers.push('sleep_checker');
        if (preset.content.indexOf('_wifi_ssid') !== -1 && /^[ \t]+ssid:\s*!secret\s+wifi_ssid\b/m.test(curYaml)) missingHandlers.push('per-device wifi secrets');
        if (preset.content.indexOf('update_camera_parameters') !== -1 && curYaml.indexOf('update_camera_parameters') === -1) missingHandlers.push('live camera controls');
        if (preset.content.indexOf('wifi_rssi_dbm') !== -1 && curYaml.indexOf('wifi_rssi_dbm') === -1) missingHandlers.push('Wi-Fi signal telemetry');
        if (preset.content.indexOf('/rssi_request') !== -1 && curYaml.indexOf('/rssi_request') === -1) missingHandlers.push('RSSI Check handler');
      }
      if (hasI2cConflict) {
        missingHandlers.push('i2c_id compatibility');
      }
      var savedMatch = (flashState.savedDevices || []).find(function (d) {
        return d.filename === flashState.filename;
      });
      var isDirty = savedMatch
        ? savedMatch.content.replace(/\r\n/g, '\n').trim() !== curYaml.replace(/\r\n/g, '\n').trim()
        : !!curYaml.trim();
      return {
        pureCamera: pureCamera,
        hasI2cConflict: hasI2cConflict,
        preset: preset,
        curFw: curFw,
        tplFw: tplFw,
        behindSemver: behindSemver,
        missingHandlers: missingHandlers,
        updateAvailable: behindSemver || missingHandlers.length > 0,
        savedMatch: savedMatch,
        isDirty: isDirty,
      };
    }

    function buildFlashMergeBannerHtml() {
      var meta = computeFlashMergeMeta();
      var presetLabel = meta.pureCamera ? 'Camera Node (Preserved)' : (meta.preset ? meta.preset.label : 'Latest Packaged Template');
      var tplFw = meta.tplFw || (meta.pureCamera ? (meta.curFw || 'camera') : 'latest');
      var running = !!(flashState.activeJob && flashState.activeJob.status === 'running');
      var disabledAttr = (running || flashState.busy || flashState.saveBusy || flashState.mergeBusy) ? ' disabled' : '';

      var statusText = '';
      var boxClass = 'merge-banner-neutral';
      if (flashState.mergeReport && !flashState.mergeReport.changed) {
        statusText = 'Already up to date with <strong>' + escapeHtml(flashState.mergeReport.preset_label) + '</strong> (<span class="font-mono">' + escapeHtml(flashState.mergeReport.template_fw_version) + '</span>).';
      } else if (flashState.mergeReport && flashState.mergeReport.changed) {
        boxClass = 'merge-banner-ok';
        statusText =
          'Merged <strong>' + escapeHtml(flashState.mergeReport.template_fw_version) + '</strong> (' + escapeHtml(flashState.mergeReport.preset_label) + '). Preserved: ' +
          escapeHtml((flashState.mergeReport.preserved_items || []).join(' · ') || 'node settings') +
          (meta.isDirty ? ' · <em>Unsaved in editor (Save YAML or Build &amp; Flash saves automatically)</em>' : '');
      } else if (meta.updateAvailable) {
        boxClass = 'merge-banner-amber';
        var reasonDesc = meta.hasI2cConflict && !meta.behindSemver
          ? '<span class="font-mono">esp32_camera.i2c_pins</span> conflicts with top-level <span class="font-mono">i2c:</span> — converts safely to <span class="font-mono">i2c_id</span>'
          : meta.behindSemver
          ? 'Editor YAML is <span class="font-mono">' + escapeHtml(meta.curFw || 'unversioned') + '</span> · Packaged template is <span class="font-mono">' + escapeHtml(tplFw) + '</span>'
          : 'Missing packaged handlers: <span class="font-mono">' + escapeHtml(meta.missingHandlers.join(', ')) + '</span>';
        statusText = reasonDesc + ' (' + escapeHtml(presetLabel) + '). Merge preserves your node substitutions, voltages, and <span class="font-mono">!secret</span> keys.';
      } else {
        statusText =
          'Template parity: <span class="font-mono">' + escapeHtml(meta.curFw || tplFw) + '</span>' +
          (meta.savedMatch
            ? (meta.isDirty ? ' · Unsaved changes in editor (saved automatically on Compile/Flash)' : ' · Saved at <span class="font-mono">/data/esphome/' + escapeHtml(meta.savedMatch.filename) + '</span>')
            : ' · Not saved on disk yet (Save YAML or Compile/Flash saves to disk)');
      }

      var diffHtml = '';
      if (flashState.mergeReport && flashState.showMergeDiff && Array.isArray(flashState.mergeReport.diff_lines) && flashState.mergeReport.diff_lines.length) {
        diffHtml =
          '<pre class="flash-diff-pre">' +
          flashState.mergeReport.diff_lines
            .map(function (ln) {
              var cls = ln.indexOf('+') === 0 && ln.indexOf('+++') !== 0
                ? 'diff-add'
                : ln.indexOf('-') === 0 && ln.indexOf('---') !== 0
                ? 'diff-del'
                : ln.indexOf('@@') === 0
                ? 'diff-hunk'
                : 'diff-ctx';
              return '<span class="' + cls + '">' + escapeHtml(ln) + '</span>';
            })
            .join('\n') +
          '</pre>';
      }

      var mergeBtnHtml = meta.updateAvailable
        ? '<button type="button" id="flash-merge-template-btn" class="btn-amber" style="padding:3px 9px;font-size:11px;"' +
          disabledAttr +
          '>' +
          (flashState.mergeBusy ? 'Merging...' : 'Merge Latest Template') +
          '</button>'
        : '';
      var diffBtnHtml =
        flashState.mergeReport && flashState.mergeReport.changed
          ? '<button type="button" id="flash-toggle-diff-btn" class="btn-secondary" style="padding:3px 9px;font-size:11px;">' +
            (flashState.showMergeDiff ? 'Hide Diff' : 'View Diff') +
            '</button>'
          : '';
      var actionsHtml =
        mergeBtnHtml || diffBtnHtml
          ? '    <div class="merge-banner-actions">' + mergeBtnHtml + diffBtnHtml + '</div>'
          : '';

      return (
        '<div class="' + boxClass + '">' +
        '  <div class="merge-banner-row">' +
        '    <div class="merge-banner-text">' + statusText + '</div>' +
        actionsHtml +
        '  </div>' +
        diffHtml +
        '</div>'
      );
    }

    function updateFlashMergeBannerOnly() {
      var wrap = document.getElementById('flash-merge-banner-wrap');
      if (!wrap) return;
      wrap.innerHTML = buildFlashMergeBannerHtml();
      var mBtn = document.getElementById('flash-merge-template-btn');
      if (mBtn) mBtn.addEventListener('click', mergeFlashYamlWithTemplate);
      var dBtn = document.getElementById('flash-toggle-diff-btn');
      if (dBtn) {
        dBtn.addEventListener('click', function () {
          flashState.showMergeDiff = !flashState.showMergeDiff;
          updateFlashMergeBannerOnly();
        });
      }
    }

    async function saveDeviceYamlFromFlashModal() {
      syncFlashInputsToState();
      flashState.saveBusy = true;
      flashState.errorMsg = '';
      renderFlashModal();
      try {
        var res = await fetch('api/esphome/save', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            filename: flashState.filename.trim() || 'moisture4.yaml',
            device_yaml: flashState.deviceYaml,
            secrets_yaml: flashState.secretsYaml,
            auto_fill_secrets: flashState.autoFillSecrets,
            bump_fw: true,
          }),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Failed to save Device YAML');
        if (json.filename) flashState.filename = json.filename;
        if (json.device_yaml) flashState.deviceYaml = json.device_yaml;
        if (Array.isArray(json.devices)) flashState.savedDevices = json.devices;
        if (json.secrets) {
          flashState.secretsYaml = String(json.secrets.content || '');
          flashState.secretsRedactedCount = Number(json.secrets.redacted_count || 0);
          flashState.missingWifi = Array.isArray(json.secrets.missing_wifi) ? json.secrets.missing_wifi : [];
        }
        flashState.selectedTemplateKey = 'saved:' + flashState.filename;
        flashState.showMergeDiff = false;
        deps.notify('ok', 'Saved /data/esphome/' + flashState.filename + (json.firmware_version ? ' (' + json.firmware_version + ')' : ''));
      } catch (err) {
        flashState.errorMsg = err && err.message ? err.message : 'Save Device YAML failed';
      } finally {
        flashState.saveBusy = false;
        renderFlashModal();
      }
    }

    async function mergeFlashYamlWithTemplate() {
      syncFlashInputsToState();
      var meta = computeFlashMergeMeta();
      var targetSensor = resolveFlashTargetSensor();
      flashState.mergeBusy = true;
      flashState.errorMsg = '';
      updateFlashMergeBannerOnly();
      try {
        var res = await fetch('api/esphome/merge', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            filename: flashState.filename.trim() || 'moisture4.yaml',
            device_yaml: flashState.deviceYaml,
            preset_id: meta.preset ? meta.preset.id : '',
            chip: (targetSensor && targetSensor.chip) || flashState.targetChip || '',
            device_id: (targetSensor && targetSensor.device_id) || flashState.targetSensorId || '',
          }),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Merge failed');
        flashState.mergeReport = json;
        flashState.showMergeDiff = !!json.changed;
        if (json.merged_yaml) {
          flashState.deviceYaml = json.merged_yaml;
          var area = document.getElementById('flash-device-yaml');
          if (area) area.value = flashState.deviceYaml;
        }
        if (json.changed) {
          deps.notify('ok', 'Merged ' + (json.template_fw_version || 'latest template') + ' while keeping your node settings');
        } else {
          deps.notify('ok', 'YAML is already up to date with ' + (json.preset_label || 'latest template'));
        }
      } catch (err) {
        flashState.errorMsg = err && err.message ? err.message : 'Merge failed';
      } finally {
        flashState.mergeBusy = false;
        renderFlashModal();
      }
    }

    async function saveSecretsFromFlashModal() {
      syncFlashInputsToState();
      flashState.busy = true;
      flashState.errorMsg = '';
      renderFlashModal();
      try {
        var res = await fetch('api/esphome/secrets', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ content: flashState.secretsYaml }),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Failed to save secrets.yaml');
        if (json.secrets) {
          flashState.secretsYaml = String(json.secrets.content || '');
          flashState.secretsRedactedCount = Number(json.secrets.redacted_count || 0);
          flashState.missingWifi = Array.isArray(json.secrets.missing_wifi)
            ? json.secrets.missing_wifi
            : [];
        }
        flashState.otaAuth.target = '';
        flashState.otaAuth.status = '';
        flashState.otaAuth.message = '';
        deps.notify('ok', 'Saved /data/esphome/secrets.yaml');
      } catch (err) {
        flashState.errorMsg = err && err.message ? err.message : 'Save secrets.yaml failed';
      } finally {
        flashState.busy = false;
        renderFlashModal();
      }
    }

    async function executeFlashJobDirect(mode, target, overrideBuildHost) {
      var effectiveBuildHost = overrideBuildHost || flashState.buildHost || 'local';
      flashState.busy = true;
      flashState.errorMsg = '';
      renderFlashModal();
      try {
        var res = await fetch('api/esphome/jobs', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            mode: mode,
            filename: flashState.filename.trim() || 'moisture4.yaml',
            device_yaml: flashState.deviceYaml,
            secrets_yaml: flashState.secretsYaml,
            target_device: target,
            auto_fill_secrets: flashState.autoFillSecrets,
            build_host: effectiveBuildHost,
            remote_config:
              effectiveBuildHost === 'remote' && mode !== 'upload_only'
                ? buildRemoteHostPayload()
                : undefined,
          }),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Could not start ESPHome job');
        if (json.job && json.job.device_yaml) {
          flashState.deviceYaml = json.job.device_yaml;
        }
        flashState.activeJob = json.job;
        flashState.busy = false;
        renderFlashModal();
        if (json.job && json.job.job_id) {
          scheduleFlashJobPoll(json.job.job_id);
        }
      } catch (err) {
        flashState.pendingOtaContext = null;
        flashState.busy = false;
        flashState.errorMsg = err && err.message ? err.message : 'Could not start ESPHome job';
        renderFlashModal();
      }
    }

    async function continueOtaFlashAfterCompile(otaCtx) {
      var sensor = otaCtx && otaCtx.sensor;
      var target = otaCtx && otaCtx.target;
      if (!sensor || !target) {
        flashState.pendingOtaContext = null;
        return;
      }
      try {
        var pRes = await fetch('api/sensors/' + encodeURIComponent(sensor.device_id) + '/probe');
        var pJson = await pRes.json();
        if (pRes.ok && pJson.online) {
          deps.notify('ok', sensor.device_id + ' is awake — starting Wi-Fi OTA upload...');
          await executeFlashJobDirect('upload_only', target);
          return;
        }
        openWakeWaitModal({
          sensor: sensor,
          actionLabel: 'Wi-Fi OTA Upload (' + flashState.filename + ')',
          sleepMinutes: (pJson && pJson.sleep_minutes) || sensor.sleep_minutes,
          lastContactTs: (pJson && pJson.last_contact_ts) || sensor.last_ts || sensor.last_rssi_ts,
          estWakeTs: pJson && pJson.estimated_next_wake_ts,
          sinceTs: Math.floor(Date.now() / 1000) - 2,
          keepAwakeNotice:
            'Firmware is saved & compiled. Retained Keep Awake (deep_sleep=OFF) is queued; OTA upload starts automatically the instant ' +
            sensor.device_id +
            ' checks in.',
          extraActionLabel: 'Try Flash Now Anyway',
          onExtraAction: function () {
            executeFlashJobDirect('upload_only', target);
          },
          onResume: function () {
            executeFlashJobDirect('upload_only', target);
          },
          onCancel: function () {
            flashState.pendingOtaContext = null;
            deps.notify('ok', 'Compiled firmware & YAML saved. Wi-Fi OTA wait cancelled.');
          },
        });
      } catch (_err) {
        await executeFlashJobDirect('upload_only', target);
      }
    }

    function getFlashTargetNodeExpectedName() {
      return extractYamlNodeName(flashState.deviceYaml) || filenameStem(flashState.filename) || 'moisture4';
    }

    function getSelectedUsbLabel() {
      var port = String(flashState.selectedUsbPort || '').trim();
      if (!port) return '';
      var match = (flashState.usbPorts || []).find(function (p) {
        return p.port === port;
      });
      return match && match.label ? String(match.label) : port;
    }

    function getFlashPrimaryActionLabel() {
      var buildPart = flashState.buildHost === 'remote' ? 'Remote build' : 'Local build';
      var uploadPart = flashState.targetMode === 'ota' ? 'Local OTA upload' : 'Local USB upload';
      return buildPart + ' & ' + uploadPart;
    }

    function getFlashUploadOnlyActionLabel() {
      return flashState.targetMode === 'ota' ? 'Local OTA Upload Only' : 'Local USB Upload Only';
    }

    function buildFlashProbeStatusHtml(running) {
      var pending = flashState.pendingRenameConfirm;
      var expectedNow = getFlashTargetNodeExpectedName();
      if (pending) {
        var whereText =
          pending.targetType === 'usb'
            ? 'USB device on <span class="font-mono">' + escapeHtml(pending.target) + '</span>'
            : 'OTA device at <span class="font-mono">' + escapeHtml(pending.target) + '</span>';
        var hwMeta = [];
        if (pending.chip) hwMeta.push(escapeHtml(pending.chip));
        if (pending.mac) hwMeta.push(escapeHtml(pending.mac));
        if (pending.via) hwMeta.push('via ' + escapeHtml(pending.via));
        return (
          '<div style="padding:10px 12px;border-radius:6px;border:1px solid #f59e0b;background:#fffbeb;color:#78350f;display:flex;flex-direction:column;gap:8px;font-size:12px;">' +
          '  <div style="font-weight:600;color:#92400e;">Connected Device Name Differs from Target YAML</div>' +
          '  <div>' +
          '    The connected ' +
          whereText +
          ' currently reports name <strong class="font-mono">' +
          escapeHtml(pending.detectedName) +
          '</strong>' +
          (hwMeta.length ? ' <span class="font-mono" style="font-size:11px;color:#92400e;">(' + hwMeta.join(' · ') + ')</span>' : '') +
          ', whereas your YAML targets <strong class="font-mono">' +
          escapeHtml(pending.expectedName || expectedNow) +
          '</strong>. Continuing will flash this board and rename it.' +
          '  </div>' +
          '  <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;">' +
          '    <button type="button" id="flash-confirm-rename-btn" class="btn-amber" style="padding:5px 12px;font-size:12px;white-space:nowrap;"' +
          (running || flashState.busy || flashState.probeBusy ? ' disabled' : '') +
          '>Proceed &amp; Change Name (' +
          escapeHtml(pending.detectedName) +
          ' &rarr; ' +
          escapeHtml(pending.expectedName || expectedNow) +
          ')</button>' +
          '    <button type="button" id="flash-cancel-rename-btn" class="btn-secondary" style="padding:5px 10px;font-size:12px;white-space:nowrap;">Cancel</button>' +
          '  </div>' +
          '</div>'
        );
      }
      if (flashState.probeBusy) {
        var curTgt = flashState.targetMode === 'ota' ? flashState.otaTarget.trim() : flashState.selectedUsbPort.trim();
        return (
          '<div style="font-size:11px;color:#0e7490;font-family:var(--font-mono);">' +
          'Reading connected device name from ' +
          escapeHtml(curTgt || 'target') +
          '...' +
          '</div>'
        );
      }
      var p = flashState.targetProbe;
      if (!p) return '';
      var activeTarget = flashState.targetMode === 'ota' ? String(flashState.otaTarget || '').trim() : String(flashState.selectedUsbPort || '').trim();
      if (p.target_device && activeTarget && p.target_device !== activeTarget) return '';
      var metaParts = [];
      if (p.chip) metaParts.push(escapeHtml(p.chip));
      if (p.mac) metaParts.push(escapeHtml(p.mac));
      if (p.via) metaParts.push(escapeHtml(p.via));
      var metaSuffix = metaParts.length ? ' <span style="opacity:0.8;">(' + metaParts.join(' · ') + ')</span>' : '';

      if (p.name_mismatch && p.detected_name) {
        return (
          '<div style="padding:7px 10px;border-radius:6px;border:1px solid #fcd34d;background:#fffbeb;color:#92400e;font-size:11.5px;">' +
          '<strong>Name differs:</strong> Connected board reports <span class="font-mono font-semibold">' +
          escapeHtml(p.detected_name) +
          '</span>; YAML targets <span class="font-mono font-semibold">' +
          escapeHtml(p.expected_name || expectedNow) +
          '</span>' +
          metaSuffix +
          '. Clicking Flash/Upload will ask to confirm renaming.' +
          '</div>'
        );
      }
      if (p.readable && p.detected_name) {
        return (
          '<div style="padding:6px 10px;border-radius:6px;border:1px solid #6ee7b7;background:#ecfdf5;color:#065f46;font-size:11.5px;">' +
          'Connected device verified: <strong class="font-mono">' +
          escapeHtml(p.detected_name) +
          '</strong>' +
          metaSuffix +
          '</div>'
        );
      }
      return (
        '<div style="font-size:11px;color:#64748b;">' +
        escapeHtml(p.reason || 'Could not read current device name from target.') +
        '</div>'
      );
    }

    function bindFlashProbeActionButtons() {
      var confirmBtn = document.getElementById('flash-confirm-rename-btn');
      if (confirmBtn) {
        confirmBtn.addEventListener('click', function () {
          var pending = flashState.pendingRenameConfirm;
          if (!pending) return;
          flashState.pendingRenameConfirm = null;
          startFlashJob(pending.mode, pending.overrideBuildHost, true);
        });
      }
      var cancelRenameBtn = document.getElementById('flash-cancel-rename-btn');
      if (cancelRenameBtn) {
        cancelRenameBtn.addEventListener('click', function () {
          flashState.pendingRenameConfirm = null;
          updateFlashProbeStatusOnly();
        });
      }
    }

    function updateFlashProbeStatusOnly() {
      var wrap = document.getElementById('flash-probe-status-wrap');
      if (!wrap) return;
      var running = !!(flashState.activeJob && flashState.activeJob.status === 'running');
      wrap.innerHTML = buildFlashProbeStatusHtml(running);
      bindFlashProbeActionButtons();
    }

    async function probeCurrentFlashTarget(silent) {
      syncFlashInputsToState();
      var target =
        flashState.targetMode === 'ota'
          ? String(flashState.otaTarget || '').trim()
          : String(flashState.selectedUsbPort || '').trim();
      var expected = getFlashTargetNodeExpectedName();
      if (!target) {
        if (!silent) {
          deps.notify(
            'err',
            flashState.targetMode === 'ota'
              ? 'Enter an OTA hostname or IP first.'
              : 'Select a USB serial port first.'
          );
        }
        return null;
      }
      flashState.probeBusy = true;
      flashState.pendingRenameConfirm = null;
      updateFlashJobConsoleOnly();
      updateFlashProbeStatusOnly();
      try {
        var res = await fetch('api/esphome/probe-target', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            target_device: target,
            expected_name: expected,
          }),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Device probe failed');
        flashState.targetProbe = json;
        if (!silent) {
          if (json.readable && json.detected_name) {
            deps.notify('ok', 'Connected device name: ' + json.detected_name);
          } else {
            deps.notify('err', json.reason || 'Could not read current device name');
          }
        }
        return json;
      } catch (err) {
        if (!silent) {
          deps.notify('err', err && err.message ? err.message : 'Device probe failed');
        }
        return null;
      } finally {
        flashState.probeBusy = false;
        if (flashState.open) {
          updateFlashJobConsoleOnly();
          updateFlashProbeStatusOnly();
        }
      }
    }

    async function startFlashJob(mode, overrideBuildHost, skipRenameCheck) {
      syncFlashInputsToState();
      flashState.errorMsg = '';
      flashState.pendingOtaContext = null;
      flashState.pendingRenameConfirm = null;
      var effectiveBuildHost = overrideBuildHost || flashState.buildHost || 'local';
      if (effectiveBuildHost === 'remote' && mode !== 'upload_only') {
        var rcCheck = flashState.remoteConfig || {};
        if (!String(rcCheck.host || '').trim() || !String(rcCheck.username || '').trim()) {
          flashState.step = 2;
          flashState.buildHost = 'remote';
          flashState.errorMsg = 'Enter your Remote SSH Host and Username in Step 2 before running a remote compile.';
          renderFlashModal();
          return;
        }
      }
      var target = '';
      if (mode !== 'compile_only') {
        target =
          flashState.targetMode === 'ota'
            ? flashState.otaTarget.trim()
            : flashState.selectedUsbPort.trim();
        if (!target) {
          flashState.errorMsg =
            flashState.targetMode === 'ota'
              ? 'Enter an OTA hostname or IP (e.g. moisture4.local or 192.168.1.85).'
              : 'No USB serial port selected. Plug the ESP32 into Pi 4B USB and click Rescan USB, or switch to Local Wi-Fi OTA.';
          renderFlashModal();
          return;
        }
        if (!skipRenameCheck) {
          var probeRes = await probeCurrentFlashTarget(true);
          if (probeRes && probeRes.name_mismatch) {
            flashState.pendingRenameConfirm = {
              mode: mode,
              overrideBuildHost: effectiveBuildHost,
              target: target,
              detectedName: String(probeRes.detected_name || ''),
              expectedName: String(probeRes.expected_name || getFlashTargetNodeExpectedName()),
              via: String(probeRes.via || ''),
              mac: String(probeRes.mac || ''),
              chip: String(probeRes.chip || ''),
              targetType: String(probeRes.target_type || flashState.targetMode),
            };
            renderFlashModal();
            return;
          }
        }
      }

      if (mode !== 'compile_only' && flashState.targetMode === 'ota' && flashState.autoHandleSleep) {
        var sensor = resolveFlashTargetSensor();
        if (sensor) {
          var hasDeepSleepYaml = /^deep_sleep\s*:/m.test(String(flashState.deviceYaml || '')) || Number(sensor.sleep_minutes || 0) > 0;
          try {
            var pRes = await fetch('api/sensors/' + encodeURIComponent(sensor.device_id) + '/probe');
            var pJson = await pRes.json();
            if (pRes.ok && !pJson.online) {
              var autoEnabled = !sensor.keep_awake;
              if (autoEnabled) {
                try {
                  await fetch('api/sensors/' + encodeURIComponent(sensor.device_id) + '/keep-awake', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ keep_awake: true }),
                  });
                } catch (_e) {
                  autoEnabled = false;
                }
              }
              var otaCtx = {
                sensor: sensor,
                target: target,
                autoEnabledKeepAwake: autoEnabled,
                restoreSleepAfter: !!flashState.restoreSleepAfterOta,
                awaitingWake: mode === 'compile_and_flash',
              };
              flashState.pendingOtaContext = otaCtx;

              if (mode === 'compile_and_flash') {
                deps.notify(
                  'ok',
                  sensor.device_id +
                    ' is sleeping — queued Keep Awake (deep_sleep=OFF) and pre-compiling firmware first.'
                );
                await executeFlashJobDirect('compile_only', '', effectiveBuildHost);
                return;
              }

              // upload_only while sleeping
              openWakeWaitModal({
                sensor: sensor,
                actionLabel: 'Wi-Fi OTA Upload (' + flashState.filename + ')',
                sleepMinutes: pJson.sleep_minutes || sensor.sleep_minutes,
                lastContactTs: pJson.last_contact_ts || sensor.last_ts || sensor.last_rssi_ts,
                estWakeTs: pJson.estimated_next_wake_ts,
                sinceTs: Math.floor(Date.now() / 1000) - 2,
                keepAwakeNotice:
                  'Retained Keep Awake (deep_sleep=OFF) is queued; OTA upload starts automatically when ' +
                  sensor.device_id +
                  ' checks in.',
                extraActionLabel: 'Try Flash Now Anyway',
                onExtraAction: function () {
                  executeFlashJobDirect('upload_only', target);
                },
                onResume: function () {
                  executeFlashJobDirect('upload_only', target);
                },
                onCancel: function () {
                  flashState.pendingOtaContext = null;
                },
              });
              return;
            }

            // Online right now, but battery sleep node might go back to sleep mid-compile!
            if (mode === 'compile_and_flash' && hasDeepSleepYaml && !sensor.keep_awake) {
              var holdOk = false;
              try {
                await fetch('api/sensors/' + encodeURIComponent(sensor.device_id) + '/keep-awake', {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({ keep_awake: true }),
                });
                holdOk = true;
              } catch (_e2) {}
              if (holdOk) {
                flashState.pendingOtaContext = {
                  sensor: sensor,
                  target: target,
                  autoEnabledKeepAwake: true,
                  restoreSleepAfter: !!flashState.restoreSleepAfterOta,
                  awaitingWake: false,
                };
              }
            }
          } catch (_probeErr) {
            // Fall back to direct job execution if probe fails
          }
        }
      }

      await executeFlashJobDirect(mode, target, effectiveBuildHost);
    }

    async function cancelActiveFlashJob() {
      var job = flashState.activeJob;
      if (!job || job.status !== 'running') return;
      flashState.pendingOtaContext = null;
      try {
        var res = await fetch('api/esphome/jobs/' + encodeURIComponent(job.job_id) + '/cancel', {
          method: 'POST',
        });
        var json = await res.json();
        if (res.ok && json.job) {
          flashState.activeJob = json.job;
          stopFlashPoll();
          updateFlashJobConsoleOnly();
          refreshRemoteCardOnly();
        }
      } catch (_err) {
        deps.notify('err', 'Cancel request failed');
      }
    }

    function extractYamlNodeName(yamlText) {
      var text = String(yamlText || '');
      var m = text.match(/^[ \t]*device_name[ \t]*:[ \t]*["']?([A-Za-z0-9._-]+)["']?/m);
      if (m && m[1]) return m[1];
      var em = text.match(/^esphome:\s*(?:\r?\n[ \t]+[^\r\n]*)*?\r?\n[ \t]+name:[ \t]*["']?([A-Za-z0-9._-]+)["']?/m);
      if (em && em[1] && em[1].indexOf('${') === -1) return em[1];
      return '';
    }

    function filenameStem(fname) {
      return String(fname || '')
        .trim()
        .replace(/\.ya?ml$/i, '');
    }

    function buildFlashNodeMismatchHtml(fname, yamlText) {
      var stem = filenameStem(fname);
      var yamlNode = extractYamlNodeName(yamlText);
      if (!stem || !yamlNode || stem === yamlNode) {
        return '';
      }
      return (
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:5px 8px;border-radius:4px;border:1px solid #fde68a;background:#fffbeb;color:#92400e;font-size:11px;">' +
        '<span>YAML defines node <strong class="font-mono">' +
        escapeHtml(yamlNode) +
        '</strong> (not <strong class="font-mono">' +
        escapeHtml(stem) +
        '</strong>).</span>' +
        '<button type="button" id="flash-sync-nodename-btn" class="btn-secondary" style="padding:2px 8px;font-size:11px;">Sync YAML to ' +
        escapeHtml(stem) +
        '</button>' +
        '</div>'
      );
    }

    function syncYamlNodeName(yamlText, newStem) {
      var clean = String(newStem || '').trim().replace(/[^A-Za-z0-9_-]/g, '-');
      if (!clean) return yamlText;
      var oldNode = extractYamlNodeName(yamlText);
      var updated = String(yamlText || '');
      if (oldNode) {
        var oldSafe = oldNode.replace(/-/g, '_');
        var newSafe = clean.replace(/-/g, '_');
        updated = updated.replace(
          /^([ \t]*device_name[ \t]*:[ \t]*["']?)([A-Za-z0-9._-]+)(["']?)/m,
          '$1' + clean + '$3'
        );
        updated = updated.replace(
          new RegExp('(!secret\\s+)' + oldSafe.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(_api_key|_ota_password|_wifi_ssid|_wifi_password)', 'g'),
          '$1' + newSafe + '$2'
        );
        updated = updated.replace(
          new RegExp('(!secret\\s+)' + oldNode.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(_api_key|_ota_password|_wifi_ssid|_wifi_password)', 'g'),
          '$1' + newSafe + '$2'
        );
      }
      updated = updated.replace(
        /^(esphome:\s*(?:\r?\n[ \t]+[^\r\n]*)*?\r?\n[ \t]+name:[ \t]*["']?)([A-Za-z0-9._-]+)(["']?)/m,
        function (full, p1, cur, p3) {
          return cur.indexOf('${') >= 0 ? full : p1 + clean + p3;
        }
      );
      return updated;
    }

    function bumpYamlFwRevision(yamlText) {
      var text = String(yamlText || '');
      var m = text.match(/^[ \t]*firmware_version[ \t]*:[ \t]*["']?([^"'\r\n#]+)["']?/m);
      if (m && m[1]) {
        var cur = m[1].trim();
        var revMatch = cur.match(/^(.*)-r(\d+)$/);
        var nextVer = revMatch ? revMatch[1] + '-r' + (parseInt(revMatch[2], 10) + 1) : cur + '-r2';
        return text.replace(
          /^([ \t]*firmware_version[ \t]*:[ \t]*["']?)([^"'\r\n#]+)(["']?)/m,
          '$1' + nextVer + '$3'
        );
      }
      var st = deps.getState ? deps.getState() : null;
      var baseVer = (st && st.app_version ? String(st.app_version) : '0.1.115') + '-r1';
      if (/^substitutions:[ \t]*$/m.test(text)) {
        return text.replace(/^substitutions:[ \t]*$/m, 'substitutions:\n  firmware_version: "' + baseVer + '"');
      }
      return text;
    }

    function applyFlashSensorTarget(opts) {
      var sensor = opts && opts.sensor ? opts.sensor : null;
      if (!sensor) return;
      flashState.targetSensorId = sensor.device_id || '';
      flashState.targetChip = sensor.chip || '';
      flashState.mergeReport = null;
      flashState.showMergeDiff = false;

      if (opts && opts.content) {
        flashState.filename = opts.filename || ((sensor.device_id || 'node') + '.yaml');
        flashState.deviceYaml = String(opts.content);
        var matchByFn = (flashState.savedDevices || []).find(function (d) {
          return d.filename === flashState.filename;
        });
        flashState.selectedTemplateKey = matchByFn ? 'saved:' + matchByFn.filename : '';
      } else {
        var candidates = [];
        [sensor.node_name, sensor.device_id].forEach(function (v) {
          var clean = String(v || '').trim();
          if (!clean) return;
          candidates.push(clean.toLowerCase());
          candidates.push(clean.toLowerCase().replace(/[^a-z0-9_-]/g, '-'));
          candidates.push(clean.toLowerCase().replace(/-/g, '_'));
        });
        var savedMatch = flashState.savedDevices.find(function (d) {
          var stem = filenameStem(d.filename).toLowerCase();
          var yNode = extractYamlNodeName(d.content).toLowerCase();
          return candidates.indexOf(stem) !== -1 || (yNode && candidates.indexOf(yNode) !== -1);
        });
        if (savedMatch) {
          flashState.filename = savedMatch.filename;
          flashState.deviceYaml = savedMatch.content;
          flashState.selectedTemplateKey = 'saved:' + savedMatch.filename;
        } else {
          var chipStr = String(sensor.chip || '').toLowerCase();
          var devLower = String(sensor.device_id || '').toLowerCase();
          var presetMatch =
            flashState.presets.find(function (p) {
              return (devLower === 'device1' || devLower === 'device-1') && p.id === 'device1_s3';
            }) ||
            flashState.presets.find(function (p) {
              return (devLower === 'esphome-camera' || devLower === 'esphome_camera') && p.id === 'esphome_camera';
            }) ||
            flashState.presets.find(function (p) {
              return chipStr.indexOf('c3') !== -1 && p.id.indexOf('c3') !== -1;
            }) ||
            flashState.presets[0];
          if (presetMatch) {
            var targetStem = String(sensor.node_name || sensor.device_id || filenameStem(presetMatch.filename))
              .trim()
              .replace(/[^A-Za-z0-9_-]/g, '-');
            flashState.filename = targetStem + '.yaml';
            flashState.deviceYaml = syncYamlNodeName(presetMatch.content, targetStem);
            flashState.selectedTemplateKey = 'preset:' + presetMatch.id;
          }
        }
      }
      var targetHost = String(sensor.ip_address || '').trim() ||
        (String(sensor.node_name || sensor.device_id || '').trim()
          ? String(sensor.node_name || sensor.device_id).trim() + '.local'
          : '');
      if (targetHost) {
        flashState.otaTarget = targetHost;
        if (sensor.ip_address || sensor.last_ts) {
          flashState.targetMode = 'ota';
        }
      }
    }

    function updateFlashMismatchBannerOnly() {
      var wrap = document.getElementById('flash-node-mismatch-wrap');
      if (wrap) {
        var fnEl = document.getElementById('flash-filename-input');
        var ymEl = document.getElementById('flash-device-yaml');
        var fn = fnEl ? fnEl.value : flashState.filename;
        var ym = ymEl ? ymEl.value : flashState.deviceYaml;
        wrap.innerHTML = buildFlashNodeMismatchHtml(fn, ym);
        var syncBtn = document.getElementById('flash-sync-nodename-btn');
        if (syncBtn) {
          syncBtn.addEventListener('click', function () {
            syncFlashInputsToState();
            var targetStem = filenameStem(flashState.filename);
            if (!targetStem) return;
            flashState.deviceYaml = bumpYamlFwRevision(syncYamlNodeName(flashState.deviceYaml, targetStem));
            var ymArea = document.getElementById('flash-device-yaml');
            if (ymArea) ymArea.value = flashState.deviceYaml;
            updateFlashMismatchBannerOnly();
            deps.notify('ok', 'Synced YAML device_name & firmware_version revision for "' + targetStem + '"');
          });
        }
      }
      updateFlashMergeBannerOnly();
    }

    function buildFlashEnvBannerHtml() {
      if (flashState.buildHost === 'remote') return '';
      if (!flashState.esphomeAvailable) {
        return '<div class="alert-box-rose">esphome CLI not found in runtime. Rebuild add-on image with Debian Bookworm + esphome package.</div>';
      }
      var job = flashState.activeJob;
      var running = !!(job && job.status === 'running');
      var cache = flashState.cache || {};
      var buildBytes = Number(cache.build_cache_bytes || 0);
      var pioBytes = Number(cache.platformio_bytes || 0);
      var buildHuman = cache.build_cache_human || '0 B';
      var pioHuman = cache.platformio_human || '0 B';
      var nodeSummary =
        Array.isArray(cache.build_nodes) && cache.build_nodes.length
          ? ' (' +
            cache.build_nodes
              .slice(0, 4)
              .map(function (n) {
                return escapeHtml(n.name) + ': ' + escapeHtml(n.human);
              })
              .join(', ') +
            (cache.build_nodes.length > 4 ? ', +' + (cache.build_nodes.length - 4) + ' more' : '') +
            ')'
          : '';
      var disableAll = running || flashState.busy || flashState.cleanBusy;
      var nothingToClean = buildBytes === 0 && pioBytes === 0;
      var confirmScope = flashState.confirmCleanScope;
      var confirmHtml = '';
      if (confirmScope) {
        var scopeDesc =
          confirmScope === 'all'
            ? 'Remove ALL local compiled build files (<code>/data/build</code>, <code>/data/esphome/.esphome</code>, cached <code>.bin</code>) AND PlatformIO toolchains (<code>/data/.platformio</code>)? Your node <code>*.yaml</code> and <code>secrets.yaml</code> stay untouched; the next local compile will re-download toolchains.'
            : confirmScope === 'toolchains'
            ? 'Purge downloaded ESP32 compilers &amp; SDKs in <code>/data/.platformio</code> (' +
              escapeHtml(pioHuman) +
              ')? Your node <code>*.yaml</code> and <code>secrets.yaml</code> stay untouched.'
            : 'Clean local compiled build objects &amp; cached binaries in <code>/data/build</code> &amp; <code>/data/esphome/bins</code> (' +
              escapeHtml(buildHuman) +
              ')? Toolchains, node <code>*.yaml</code>, and <code>secrets.yaml</code> stay untouched.';
        confirmHtml =
          '<div class="alert-box-amber" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">' +
          '<span style="font-family:var(--font-sans);font-size:11px;">' +
          scopeDesc +
          '</span>' +
          '<span style="display:inline-flex;align-items:center;gap:6px;flex-shrink:0;">' +
          '<button type="button" id="flash-clean-confirm-btn"' +
          (disableAll ? ' disabled' : '') +
          ' class="btn-rose-soft" style="padding:3px 10px;font-size:11px;">' +
          (flashState.cleanBusy ? 'Cleaning...' : 'Confirm Clean') +
          '</button>' +
          '<button type="button" id="flash-clean-cancel-btn"' +
          (flashState.cleanBusy ? ' disabled' : '') +
          ' class="btn-secondary" style="padding:3px 10px;font-size:11px;">Cancel</button>' +
          '</span>' +
          '</div>';
      }
      return (
        '<div class="subcard-slate" style="display:flex;flex-direction:column;gap:10px;font-size:12px;border-color:#bae6fd;background:rgba(240,249,255,0.65);">' +
        '  <div style="display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:8px;">' +
        '    <div style="flex:1;min-width:240px;">' +
        '      <div class="font-semibold text-slate-900">Local Build Host (Pi 4B · Home Assistant)</div>' +
        '      <div style="font-size:11px;color:#475569;">Compiles directly on this Home Assistant host using <span class="font-mono">MAKEFLAGS=-j1</span> to prevent out-of-memory errors. Switch to <strong>Remote Host (SSH)</strong> above to compile on a faster PC or Linux host.</div>' +
        '    </div>' +
        '    <div class="flash-action-dropdown" style="flex-shrink:0;">' +
        '      <button type="button" id="flash-local-actions-dd-btn" data-flash-dd-toggle="local_build" class="actions-dropdown-btn" aria-haspopup="menu" aria-expanded="false"' +
        (disableAll || nothingToClean ? ' disabled' : '') +
        '><span>' +
        (flashState.cleanBusy ? 'Cleaning...' : 'Local build actions') +
        '</span>' +
        FLASH_CHEVRON_SVG +
        '</button>' +
        '      <div class="actions-menu flash-action-menu hidden" role="menu" aria-label="Local build actions">' +
        '        <button type="button" data-flash-clean="build" class="actions-menu-item" role="menuitem"' +
        (disableAll || buildBytes === 0 ? ' disabled' : '') +
        '><span>Clean Build Cache (' + escapeHtml(buildHuman) + ')</span></button>' +
        '        <button type="button" data-flash-clean="toolchains" class="actions-menu-item" role="menuitem"' +
        (disableAll || pioBytes === 0 ? ' disabled' : '') +
        '><span>Purge Toolchains (' + escapeHtml(pioHuman) + ')</span></button>' +
        (buildBytes > 0 && pioBytes > 0
          ? '        <div class="actions-menu-sep"></div>' +
            '        <button type="button" data-flash-clean="all" class="actions-menu-item is-danger" role="menuitem"' +
            (disableAll ? ' disabled' : '') +
            '><span>Clean All</span></button>'
          : '') +
        '      </div>' +
        '    </div>' +
        '  </div>' +
        '  <div style="padding:8px 10px;border-radius:4px;border:1px solid #cbd5e1;background:#ffffff;font-size:11px;display:flex;flex-wrap:wrap;align-items:center;gap:12px;">' +
        '    <span>ESPHome CLI: <strong class="font-mono text-emerald-700">' +
        escapeHtml(flashState.esphomeVersion ? 'v' + flashState.esphomeVersion : 'Available') +
        '</strong></span>' +
        '    <span class="text-slate-600">Build Cache: <strong class="font-mono text-slate-900">' +
        escapeHtml(buildHuman) +
        '</strong>' +
        nodeSummary +
        '</span>' +
        '    <span class="text-slate-600">Toolchains (<span class="font-mono">' +
        escapeHtml(flashState.platformioDir) +
        '</span>): <strong class="font-mono text-slate-900">' +
        escapeHtml(pioHuman) +
        '</strong></span>' +
        '  </div>' +
        confirmHtml +
        '</div>'
      );
    }

    function bindFlashCacheButtons() {
      var envWrap = document.getElementById('flash-env-banner-wrap');
      if (!envWrap) return;
      bindFlashDropdownToggles(envWrap);
      envWrap.querySelectorAll('button[data-flash-clean]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          flashState.confirmCleanScope = btn.getAttribute('data-flash-clean') || 'build';
          envWrap.innerHTML = buildFlashEnvBannerHtml();
          bindFlashCacheButtons();
        });
      });
      var confirmBtn = document.getElementById('flash-clean-confirm-btn');
      if (confirmBtn) {
        confirmBtn.addEventListener('click', function () {
          if (flashState.confirmCleanScope) {
            executeFlashCacheClean(flashState.confirmCleanScope);
          }
        });
      }
      var cancelCleanBtn = document.getElementById('flash-clean-cancel-btn');
      if (cancelCleanBtn) {
        cancelCleanBtn.addEventListener('click', function () {
          flashState.confirmCleanScope = '';
          envWrap.innerHTML = buildFlashEnvBannerHtml();
          bindFlashCacheButtons();
        });
      }
    }

    function buildRemoteConfigCardHtml(running) {
      if (flashState.buildHost !== 'remote') return '';
      var rc = flashState.remoteConfig;
      var busy = running || flashState.busy || flashState.remoteBusy;
      var probe = flashState.remoteProbe;

      var authFieldHtml =
        rc.auth_mode === 'ssh_key'
          ? '  <div class="form-grid-2">' +
            '    <div style="grid-column:1 / -1;">' +
            '      <label class="field-label">SSH Private Key ' +
            (rc.ssh_private_key === '<REDACTED>'
              ? '<span style="font-weight:400;color:#64748b;">(saved in /data/parms.ini — overwrite to replace)</span>'
              : '') +
            '</label>' +
            '      <textarea id="flash-remote-ssh-key" rows="3" spellcheck="false" placeholder="-----BEGIN OPENSSH PRIVATE KEY-----&#10;..." class="dark-textarea"></textarea>' +
            '    </div>' +
            '    <div>' +
            '      <label class="field-label">Key Passphrase (optional)</label>' +
            '      <input id="flash-remote-password" type="password" value="' +
            escapeHtml(rc.password) +
            '" placeholder="Leave blank if key has no passphrase" class="field-input font-mono" />' +
            '    </div>' +
            '    <div>' +
            '      <label class="field-label">Remote Cache Dir</label>' +
            '      <input id="flash-remote-cache-dir" value="' +
            escapeHtml(rc.cache_dir) +
            '" placeholder="~/.cache/soilmonitor-esphome" class="field-input font-mono" />' +
            '    </div>' +
            '  </div>'
          : '  <div class="form-grid-2">' +
            '    <div>' +
            '      <label class="field-label">SSH Password ' +
            (rc.password === '<REDACTED>'
              ? '<span style="font-weight:400;color:#64748b;">(saved in /data/parms.ini — overwrite to replace)</span>'
              : '') +
            '</label>' +
            '      <input id="flash-remote-password" type="password" value="' +
            escapeHtml(rc.password) +
            '" placeholder="Enter SSH password" class="field-input font-mono" />' +
            '    </div>' +
            '    <div>' +
            '      <label class="field-label">Remote Cache Dir</label>' +
            '      <input id="flash-remote-cache-dir" value="' +
            escapeHtml(rc.cache_dir) +
            '" placeholder="~/.cache/soilmonitor-esphome" class="field-input font-mono" />' +
            '    </div>' +
            '  </div>';

      var probeHtml = '';
      if (probe) {
        var rBuildsB = Number(probe.builds_bytes || 0);
        var rPioB = Number(probe.platformio_bytes || 0);
        var rTotalB = Number(probe.total_bytes || 0);
        var venvBadge = probe.esphome_venv_ready
          ? '<span class="text-emerald-700 font-semibold">venv v' +
            escapeHtml(probe.esphome_venv_version || probe.target_esphome_version || 'ready') +
            '</span>'
          : '<span class="text-amber-700 font-semibold">will bootstrap esphome==' +
            escapeHtml(probe.target_esphome_version || 'latest') +
            ' on 1st build</span>';
        var confirmRemoteHtml = '';
        if (flashState.confirmRemoteCleanScope) {
          var rScope = flashState.confirmRemoteCleanScope;
          confirmRemoteHtml =
            '<div class="alert-box-amber" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-top:8px;">' +
            '<span style="font-family:var(--font-sans);font-size:11px;">' +
            (rScope === 'all'
              ? 'Delete remote venv, PlatformIO toolchains, and build caches under ' + escapeHtml(probe.remote_base || rc.cache_dir) + '?'
              : rScope === 'toolchains'
              ? 'Delete remote PlatformIO toolchains (' + escapeHtml(probe.platformio_human || '0 B') + ')?'
              : 'Delete remote compiled build objects (' + escapeHtml(probe.builds_human || '0 B') + ')?') +
            '</span>' +
            '<span style="display:inline-flex;align-items:center;gap:6px;">' +
            '<button type="button" id="flash-remote-clean-confirm-btn"' +
            (busy ? ' disabled' : '') +
            ' class="btn-rose-soft" style="padding:3px 10px;font-size:11px;">Confirm Remote Clean</button>' +
            '<button type="button" id="flash-remote-clean-cancel-btn"' +
            (busy ? ' disabled' : '') +
            ' class="btn-secondary" style="padding:3px 10px;font-size:11px;">Cancel</button>' +
            '</span>' +
            '</div>';
        }
        probeHtml =
          '<div style="padding:8px 10px;border-radius:4px;border:1px solid #cbd5e1;background:#ffffff;font-size:11px;">' +
          '  <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">' +
          '    <div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px;flex:1;min-width:260px;">' +
          '      <span class="font-mono text-slate-800"><strong>' +
          escapeHtml(probe.os || 'Linux') +
          '</strong> · ' +
          escapeHtml(probe.cpu_cores || 1) +
          ' cores' +
          (probe.ram_mb ? ' · ' + escapeHtml(probe.ram_mb) + ' MB RAM' : '') +
          '</span>' +
          '      <span>Remote CLI: ' +
          venvBadge +
          '</span>' +
          '      <span class="font-mono text-slate-600">Builds: <strong class="text-slate-900">' +
          escapeHtml(probe.builds_human || '0 B') +
          '</strong> · Toolchains: <strong class="text-slate-900">' +
          escapeHtml(probe.platformio_human || '0 B') +
          '</strong> · Venv: <strong class="text-slate-900">' +
          escapeHtml(probe.venv_human || '0 B') +
          '</strong></span>' +
          '    </div>' +
          '    <div class="flash-action-dropdown" style="flex-shrink:0;">' +
          '      <button type="button" id="flash-remote-cleanup-dd-btn" data-flash-dd-toggle="remote_cleanup" class="actions-dropdown-btn" aria-haspopup="menu" aria-expanded="false"' +
          (busy || (rBuildsB === 0 && rPioB === 0 && rTotalB === 0) ? ' disabled' : '') +
          '><span>Remote cleanup actions</span>' +
          FLASH_CHEVRON_SVG +
          '</button>' +
          '      <div class="actions-menu flash-action-menu flash-action-menu-up hidden" role="menu" aria-label="Remote cleanup actions">' +
          '        <button type="button" data-remote-clean="builds" class="actions-menu-item" role="menuitem"' +
          (busy || rBuildsB === 0 ? ' disabled' : '') +
          '><span>Clean Remote Builds (' + escapeHtml(probe.builds_human || '0 B') + ')</span></button>' +
          '        <button type="button" data-remote-clean="toolchains" class="actions-menu-item" role="menuitem"' +
          (busy || rPioB === 0 ? ' disabled' : '') +
          '><span>Purge Remote Toolchains (' + escapeHtml(probe.platformio_human || '0 B') + ')</span></button>' +
          (rTotalB > 0
            ? '        <div class="actions-menu-sep"></div>' +
              '        <button type="button" data-remote-clean="all" class="actions-menu-item is-danger" role="menuitem"' +
              (busy ? ' disabled' : '') +
              '><span>Purge Remote All</span></button>'
            : '') +
          '      </div>' +
          '    </div>' +
          '  </div>' +
          confirmRemoteHtml +
          '</div>';
      }

      var noticeHtml = flashState.remoteNotice
        ? '<div class="alert-box-emerald" style="font-size:11px;padding:7px 10px;">' +
          escapeHtml(flashState.remoteNotice) +
          '</div>'
        : '';

      return (
        '<div class="subcard-slate" style="display:flex;flex-direction:column;gap:10px;font-size:12px;border-color:#bae6fd;background:rgba(240,249,255,0.65);">' +
        '  <div>' +
        '    <div class="font-semibold text-slate-900">Remote Build Host (SSH &amp; SFTP · TCP/22)</div>' +
        '    <div style="font-size:11px;color:#475569;">Bootstraps an isolated Python venv matched to ESPHome v' +
        escapeHtml(flashState.esphomeVersion || 'latest') +
        ', compiles multi-core using persistent remote PlatformIO/build caches, pulls back the compiled <code>.bin</code> over SFTP, and flashes locally via Pi 4B USB or Wi-Fi OTA.</div>' +
        '  </div>' +
        '  <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">' +
        '    <div class="segmented-bar">' +
        '      <button type="button" data-remote-auth-mode="password" class="seg-btn' +
        (rc.auth_mode === 'password' ? ' active' : '') +
        '">Password</button>' +
        '      <button type="button" data-remote-auth-mode="ssh_key" class="seg-btn' +
        (rc.auth_mode === 'ssh_key' ? ' active' : '') +
        '">SSH Key</button>' +
        '    </div>' +
        '    <div class="flash-action-dropdown">' +
        '      <button type="button" id="flash-remote-build-dd-btn" data-flash-dd-toggle="remote_build" class="actions-dropdown-btn" aria-haspopup="menu" aria-expanded="false"' +
        (busy ? ' disabled' : '') +
        '><span>' +
        (flashState.remoteBusy ? 'Working...' : 'Remote build actions') +
        '</span>' +
        FLASH_CHEVRON_SVG +
        '</button>' +
        '      <div class="actions-menu flash-action-menu hidden" role="menu" aria-label="Remote build actions">' +
        '        <button type="button" id="flash-remote-test-btn" class="actions-menu-item" role="menuitem"' +
        (busy ? ' disabled' : '') +
        '><span>' +
        (flashState.remoteBusy ? 'Working...' : 'Test &amp; Check Remote Cache') +
        '</span></button>' +
        '        <button type="button" id="flash-remote-save-btn" class="actions-menu-item" role="menuitem"' +
        (busy ? ' disabled' : '') +
        '><span>Save Remote Credentials</span></button>' +
        '      </div>' +
        '    </div>' +
        '  </div>' +
        '  <div class="form-grid-3">' +
        '    <div>' +
        '      <label class="field-label">Remote Host / IP</label>' +
        '      <input id="flash-remote-host" value="' +
        escapeHtml(rc.host) +
        '" placeholder="192.168.0.10 or buildbox.local" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">SSH Port</label>' +
        '      <input id="flash-remote-port" type="number" min="1" max="65535" value="' +
        escapeHtml(rc.port) +
        '" class="field-input font-mono" />' +
        '    </div>' +
        '    <div>' +
        '      <label class="field-label">SSH Username</label>' +
        '      <input id="flash-remote-user" value="' +
        escapeHtml(rc.username) +
        '" placeholder="ubuntu" class="field-input font-mono" />' +
        '    </div>' +
        '  </div>' +
        authFieldHtml +
        '  <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">' +
        '    <label style="display:inline-flex;align-items:center;gap:6px;font-size:11px;color:#334155;cursor:pointer;">' +
        '      <input id="flash-remote-clean-secrets" type="checkbox"' +
        (rc.clean_remote_secrets ? ' checked' : '') +
        ' />' +
        '      <span>Delete temporary remote <code>secrets.yaml</code> right after compile completes</span>' +
        '    </label>' +
        '  </div>' +
        noticeHtml +
        probeHtml +
        '</div>'
      );
    }

    var FLASH_CHEVRON_SVG =
      '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"></path></svg>';

    function closeAllFlashDropdowns() {
      if (!flashBackdrop) return;
      flashBackdrop.querySelectorAll('.actions-menu.flash-action-menu').forEach(function (menu) {
        menu.classList.add('hidden');
      });
      flashBackdrop.querySelectorAll('button[data-flash-dd-toggle]').forEach(function (btn) {
        btn.classList.remove('is-open');
        btn.setAttribute('aria-expanded', 'false');
      });
    }

    function bindFlashDropdownToggles(root) {
      var scope = root || flashBackdrop;
      if (!scope) return;
      scope.querySelectorAll('button[data-flash-dd-toggle]').forEach(function (btn) {
        if (btn.getAttribute('data-flash-dd-bound') === '1') return;
        btn.setAttribute('data-flash-dd-bound', '1');
        btn.addEventListener('click', function (e) {
          e.stopPropagation();
          var wrap = btn.closest('.flash-action-dropdown');
          var menu = wrap ? wrap.querySelector('.actions-menu.flash-action-menu') : null;
          if (!menu) return;
          var wasOpen = !menu.classList.contains('hidden');
          closeAllFlashDropdowns();
          if (!wasOpen) {
            if (btn.getAttribute('data-flash-dd-toggle') === 'yaml') {
              var lbl = document.getElementById('flash-save-yaml-label');
              var fnEl = document.getElementById('flash-filename-input');
              var curFn = String((fnEl ? fnEl.value : flashState.filename) || '').trim() || 'device.yaml';
              if (lbl && !flashState.saveBusy) {
                lbl.textContent = 'Save ' + curFn;
              }
            }
            menu.classList.remove('hidden');
            btn.classList.add('is-open');
            btn.setAttribute('aria-expanded', 'true');
          }
        });
      });
    }

    function buildFlashBinBadgeHtml() {
      var curNode = extractYamlNodeName(flashState.deviceYaml) || filenameStem(flashState.filename);
      var binMatch = flashState.cachedBins.find(function (b) {
        return b.node === curNode;
      });
      if (!binMatch) return '';
      return (
        '<div style="font-size:11px;color:#047857;font-family:var(--font-mono);align-self:center;">Pre-compiled .bin ready for <strong>' +
        escapeHtml(binMatch.node) +
        '</strong> (' +
        (binMatch.factory_human ? 'factory ' + escapeHtml(binMatch.factory_human) : '') +
        (binMatch.factory_human && binMatch.ota_human ? ' / ' : '') +
        (binMatch.ota_human ? 'ota ' + escapeHtml(binMatch.ota_human) : '') +
        ') — Upload Only flashes directly</div>'
      );
    }

    function refreshRemoteCardOnly() {
      var wrap = document.getElementById('flash-remote-card-wrap');
      if (!wrap) return;
      syncFlashInputsToState();
      var running = !!(flashState.activeJob && flashState.activeJob.status === 'running');
      wrap.innerHTML = buildRemoteConfigCardHtml(running);
      var sshKeyArea = document.getElementById('flash-remote-ssh-key');
      if (sshKeyArea) sshKeyArea.value = flashState.remoteConfig.ssh_private_key || '';
      bindRemoteCardEvents();
    }

    function bindRemoteCardEvents() {
      var wrap = document.getElementById('flash-remote-card-wrap');
      if (!wrap) return;
      bindFlashDropdownToggles(wrap);
      wrap.querySelectorAll('button[data-remote-auth-mode]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncFlashInputsToState();
          flashState.remoteConfig.auth_mode =
            btn.getAttribute('data-remote-auth-mode') === 'ssh_key' ? 'ssh_key' : 'password';
          renderFlashModal();
        });
      });

      var remoteTestBtn = document.getElementById('flash-remote-test-btn');
      if (remoteTestBtn) {
        remoteTestBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          testRemoteBuildHost();
        });
      }
      var remoteSaveBtn = document.getElementById('flash-remote-save-btn');
      if (remoteSaveBtn) {
        remoteSaveBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          saveRemoteBuildConfig();
        });
      }

      wrap.querySelectorAll('button[data-remote-clean]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          syncFlashInputsToState();
          flashState.confirmRemoteCleanScope = btn.getAttribute('data-remote-clean') || 'builds';
          renderFlashModal();
        });
      });
      var rConfirmBtn = document.getElementById('flash-remote-clean-confirm-btn');
      if (rConfirmBtn) {
        rConfirmBtn.addEventListener('click', function () {
          if (flashState.confirmRemoteCleanScope) {
            executeRemoteCacheClean(flashState.confirmRemoteCleanScope);
          }
        });
      }
      var rCancelBtn = document.getElementById('flash-remote-clean-cancel-btn');
      if (rCancelBtn) {
        rCancelBtn.addEventListener('click', function () {
          syncFlashInputsToState();
          flashState.confirmRemoteCleanScope = '';
          renderFlashModal();
        });
      }
    }

    function extractOtaCredSummary(yamlText, secretsText) {
      var m = String(yamlText || '').match(
        /^ota:\s*(?:\r?\n[ \t]+[^\r\n]*)*?\r?\n[ \t]+password:\s*([^\r\n#]+)/m
      );
      var rawRef = m && m[1] ? m[1].trim() : '';
      var secretMatch = rawRef.match(/^!secret\s+([A-Za-z0-9_.-]+)/);
      if (secretMatch && secretMatch[1]) {
        var keyName = secretMatch[1];
        var secMatch = String(secretsText || '').match(
          new RegExp('^[ \\t]*' + keyName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '[ \\t]*:[ \\t]*([^\\r\\n#]+)', 'm')
        );
        var valRaw = secMatch && secMatch[1] ? secMatch[1].trim() : '';
        return {
          mode: 'secret',
          key: keyName,
          configured: !!valRaw,
          masked: valRaw.indexOf('<REDACTED>') !== -1,
        };
      }
      return {
        mode: rawRef ? 'inline' : 'none',
        key: rawRef ? '(inline in YAML)' : 'Not configured in YAML',
        configured: !!rawRef,
        masked: false,
      };
    }

    function buildFlashOtaAuthSectionHtml(running) {
      var otaCreds = extractOtaCredSummary(flashState.deviceYaml, flashState.secretsYaml);
      var target = String(flashState.otaTarget || '').trim();
      var oa = flashState.otaAuth || {};
      var activeCheckMatches = !!(oa.status && oa.target && oa.target === target);

      var otaCredDesc =
        otaCreds.mode === 'secret'
          ? 'Key <strong class="font-mono">' +
            escapeHtml(otaCreds.key) +
            '</strong> · ' +
            (otaCreds.configured
              ? '<span class="text-emerald-700 font-semibold">Configured in secrets.yaml' +
                (otaCreds.masked ? ' (&lt;REDACTED&gt;)' : '') +
                '</span>'
              : '<span class="text-amber-700 font-semibold">Not yet in secrets.yaml (' +
                (flashState.autoFillSecrets ? 'will auto-seed on save' : 'add below or in Step 1') +
                ')</span>')
          : '<span class="font-mono">' + escapeHtml(otaCreds.key) + '</span>';

      var checkBtnDisabled = running || oa.busy || !target ? ' disabled' : '';
      var headerBtns =
        '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">' +
        '  <button type="button" id="flash-check-ota-btn" class="btn-secondary" style="padding:3px 9px;font-size:11px;"' +
        checkBtnDisabled +
        '>' +
        (oa.busy ? 'Checking OTA...' : 'Check OTA Password') +
        '</button>' +
        (oa.status === 'verified' || oa.status === 'unreachable' || oa.showInput
          ? '  <button type="button" id="flash-toggle-ota-input-btn" class="btn-secondary" style="padding:3px 9px;font-size:11px;"' +
            (running || oa.busy ? ' disabled' : '') +
            '>' +
            (oa.showInput ? 'Hide Input' : 'Enter OTA Password') +
            '</button>'
          : '') +
        '</div>';

      var statusBannerHtml = '';
      if (oa.busy) {
        statusBannerHtml =
          '<div style="padding:6px 10px;border-radius:6px;border:1px solid #cbd5e1;background:#ffffff;color:#334155;font-size:11px;">' +
          'Checking existing OTA password for <span class="font-mono font-semibold">' +
          escapeHtml((oa.secretKey || otaCreds.key || 'device')) +
          '</span> against <span class="font-mono">' +
          escapeHtml(target) +
          ':3232</span>...' +
          '</div>';
      } else if (activeCheckMatches) {
        if (oa.status === 'verified' && oa.ok) {
          statusBannerHtml =
            '<div style="padding:6px 10px;border-radius:6px;border:1px solid #6ee7b7;background:#ecfdf5;color:#065f46;font-size:11.5px;">' +
            '<strong>OTA Auth Verified:</strong> ' +
            escapeHtml(oa.message) +
            '</div>';
        } else if (oa.status === 'invalid' || oa.status === 'missing') {
          statusBannerHtml =
            '<div style="padding:7px 10px;border-radius:6px;border:1px solid #fcd34d;background:#fffbeb;color:#92400e;font-size:11.5px;">' +
            '<strong>OTA Password Required:</strong> ' +
            escapeHtml(oa.message) +
            '</div>';
        } else if (oa.status === 'unreachable') {
          statusBannerHtml =
            '<div style="padding:6px 10px;border-radius:6px;border:1px solid #cbd5e1;background:#f8fafc;color:#475569;font-size:11px;">' +
            escapeHtml(oa.message) +
            '</div>';
        }
      }

      var inputFormHtml = '';
      if (oa.showInput) {
        var pwType = oa.showPassText ? 'text' : 'password';
        var keyHint = otaCreds.mode === 'secret' ? otaCreds.key : (oa.secretKey || 'ota_password');
        inputFormHtml =
          '<div style="display:flex;flex-direction:column;gap:6px;padding:8px 10px;border-radius:6px;border:1px solid #bae6fd;background:#f0f9ff;">' +
          '  <div style="font-size:11px;color:#0c4a6e;">' +
          '    <strong>Enter OTA Password</strong> (target key: <span class="font-mono">' +
          escapeHtml(keyHint) +
          '</span>) — <span style="opacity:0.9;">secrets.yaml is NOT updated until contact with ' +
          escapeHtml(target || 'the device') +
          ' succeeds.</span>' +
          '  </div>' +
          '  <div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;">' +
          '    <input id="flash-ota-candidate-pw" type="' +
          pwType +
          '" autocomplete="off" spellcheck="false" value="' +
          escapeHtml(oa.candidatePassword || '') +
          '" placeholder="Current OTA password running on device" class="field-input font-mono" style="flex:1;min-width:200px;" />' +
          '    <button type="button" id="flash-ota-pw-eye-btn" class="btn-secondary" style="padding:5px 9px;font-size:11px;">' +
          (oa.showPassText ? 'Hide' : 'Show') +
          '</button>' +
          '    <button type="button" id="flash-ota-validate-save-btn" class="btn-cyan" style="padding:5px 12px;font-size:11px;"' +
          (running || oa.busy || !target || !String(oa.candidatePassword || '') ? ' disabled' : '') +
          '>' +
          (oa.busy ? 'Validating...' : 'Validate &amp; Save to secrets.yaml') +
          '</button>' +
          '  </div>' +
          '</div>';
      }

      return (
        '<div style="width:100%;display:flex;flex-direction:column;gap:8px;padding-top:8px;border-top:1px dashed #cbd5e1;font-size:11px;color:#334155;">' +
        '  <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">' +
        '    <div>Local Wi-Fi OTA Credentials: ' +
        otaCredDesc +
        '</div>' +
        headerBtns +
        '  </div>' +
        statusBannerHtml +
        inputFormHtml +
        '</div>'
      );
    }

    function updateFlashOtaAuthOnly() {
      var wrap = document.getElementById('flash-ota-auth-wrap');
      if (!wrap) return;
      var running = !!(flashState.activeJob && flashState.activeJob.status === 'running');
      wrap.innerHTML = buildFlashOtaAuthSectionHtml(running);
      bindFlashOtaAuthEvents();
    }

    function bindFlashOtaAuthEvents() {
      var checkBtn = document.getElementById('flash-check-ota-btn');
      if (checkBtn) {
        checkBtn.addEventListener('click', function () {
          verifyOtaCredentials(false, null);
        });
      }
      var toggleBtn = document.getElementById('flash-toggle-ota-input-btn');
      if (toggleBtn) {
        toggleBtn.addEventListener('click', function () {
          flashState.otaAuth.showInput = !flashState.otaAuth.showInput;
          updateFlashOtaAuthOnly();
        });
      }
      var pwIn = document.getElementById('flash-ota-candidate-pw');
      if (pwIn) {
        pwIn.addEventListener('input', function () {
          flashState.otaAuth.candidatePassword = pwIn.value;
          var saveBtn = document.getElementById('flash-ota-validate-save-btn');
          if (saveBtn) {
            var running = !!(flashState.activeJob && flashState.activeJob.status === 'running');
            saveBtn.disabled = running || flashState.otaAuth.busy || !String(flashState.otaTarget || '').trim() || !pwIn.value;
          }
        });
      }
      var eyeBtn = document.getElementById('flash-ota-pw-eye-btn');
      if (eyeBtn) {
        eyeBtn.addEventListener('click', function () {
          flashState.otaAuth.showPassText = !flashState.otaAuth.showPassText;
          updateFlashOtaAuthOnly();
        });
      }
      var valSaveBtn = document.getElementById('flash-ota-validate-save-btn');
      if (valSaveBtn) {
        valSaveBtn.addEventListener('click', function () {
          var cand = String(flashState.otaAuth.candidatePassword || '');
          verifyOtaCredentials(false, cand);
        });
      }
    }

    async function verifyOtaCredentials(silent, candidatePassword) {
      syncFlashInputsToState();
      var target = String(flashState.otaTarget || '').trim();
      if (!target) {
        if (!silent) deps.notify('err', 'Enter an OTA hostname or IP address first.');
        return null;
      }
      if (candidatePassword !== null && candidatePassword !== undefined && !String(candidatePassword)) {
        if (!silent) deps.notify('err', 'Enter an OTA password to test before saving to secrets.yaml.');
        return null;
      }
      flashState.otaAuth.busy = true;
      flashState.otaAuth.target = target;
      updateFlashOtaAuthOnly();
      try {
        var bodyObj = {
          target_device: target,
          device_yaml: flashState.deviceYaml,
          filename: flashState.filename,
        };
        if (candidatePassword !== null && candidatePassword !== undefined) {
          bodyObj.password = String(candidatePassword);
        }
        var res = await fetch('api/esphome/verify-ota', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(bodyObj),
        });
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'OTA credential check failed');

        flashState.otaAuth.target = json.target_device || target;
        flashState.otaAuth.status = json.status || (json.ok ? 'verified' : 'invalid');
        flashState.otaAuth.ok = !!json.ok;
        flashState.otaAuth.authRequired = json.auth_required !== false;
        flashState.otaAuth.showInput = !!json.show_input;
        flashState.otaAuth.savedToSecrets = !!json.saved_to_secrets;
        flashState.otaAuth.secretKey = json.secret_key || '';
        flashState.otaAuth.message = json.message || '';

        if (json.saved_to_secrets && json.secrets) {
          flashState.secretsYaml = String(json.secrets.content || '');
          flashState.secretsRedactedCount = Number(json.secrets.redacted_count || 0);
          flashState.missingWifi = Array.isArray(json.secrets.missing_wifi) ? json.secrets.missing_wifi : [];
          flashState.otaAuth.candidatePassword = '';
          flashState.otaAuth.showPassText = false;
        }

        if (!silent) {
          deps.notify(json.ok ? 'ok' : 'err', json.message || (json.ok ? 'OTA password verified' : 'OTA verification failed'));
        }
        return json;
      } catch (err) {
        flashState.otaAuth.status = 'invalid';
        flashState.otaAuth.ok = false;
        flashState.otaAuth.showInput = true;
        flashState.otaAuth.savedToSecrets = false;
        flashState.otaAuth.message = err && err.message ? err.message : 'OTA verification failed';
        if (!silent) {
          deps.notify('err', flashState.otaAuth.message);
        }
        return null;
      } finally {
        flashState.otaAuth.busy = false;
        if (flashState.open && flashState.step === 3 && flashState.targetMode === 'ota') {
          updateFlashOtaAuthOnly();
        }
      }
    }

    function buildFlashContextBarHtml() {
      var nodeName = extractYamlNodeName(flashState.deviceYaml) || filenameStem(flashState.filename) || 'moisture4';
      var fname = String(flashState.filename || '').trim() || nodeName + '.yaml';
      var sensor = resolveFlashTargetSensor();
      var chipText = (sensor && sensor.chip) || flashState.targetChip || '';
      var devSummary = nodeName + (fname !== nodeName + '.yaml' ? ' (' + fname + ')' : '') + (chipText ? ' · ' + chipText : '');

      var rc = flashState.remoteConfig || {};
      var buildSummary =
        flashState.buildHost === 'remote'
          ? 'Remote SSH (' + (rc.username ? rc.username + '@' : '') + (rc.host || 'not configured') + ':' + (rc.port || 22) + ')'
          : 'Pi 4B (Local' + (flashState.esphomeVersion ? ' · v' + flashState.esphomeVersion : '') + ')';

      var targetSummary =
        flashState.targetMode === 'ota'
          ? 'Local OTA · ' + (String(flashState.otaTarget || '').trim() || nodeName + '.local')
          : 'Local USB · ' + (getSelectedUsbLabel() || 'no port selected');

      return (
        '<div class="flash-context-bar">' +
        '  <div class="flash-context-cell">' +
        '    <span class="flash-context-label">Device</span>' +
        '    <span class="flash-context-val" title="' + escapeHtml(devSummary) + '">' + escapeHtml(devSummary) + '</span>' +
        '  </div>' +
        '  <div class="flash-context-cell">' +
        '    <span class="flash-context-label">Build Host</span>' +
        '    <span class="flash-context-val" title="' + escapeHtml(buildSummary) + '">' + escapeHtml(buildSummary) + '</span>' +
        '  </div>' +
        '  <div class="flash-context-cell">' +
        '    <span class="flash-context-label">Target Method</span>' +
        '    <span class="flash-context-val" title="' + escapeHtml(targetSummary) + '">' + escapeHtml(targetSummary) + '</span>' +
        '  </div>' +
        '</div>'
      );
    }

    function buildFlashStepperHtml(step) {
      var steps = [
        { num: 1, title: '1. Device, YAML & Secrets', sub: 'Select node, merge template & edit secrets' },
        { num: 2, title: '2. Local or Remote Host', sub: 'Choose Pi 4B or SSH credentials & test' },
        { num: 3, title: '3. Flash (USB / OTA)', sub: 'Target creds, compile options & flash' },
      ];
      return (
        '<div class="flash-stepper">' +
        steps
          .map(function (st) {
            var cls = st.num === step ? ' active' : st.num < step ? ' done' : '';
            return (
              '<button type="button" data-flash-step="' +
              st.num +
              '" class="flash-step-tab' +
              cls +
              '">' +
              '  <span class="flash-step-num">' +
              (st.num < step ? '&#10003;' : st.num) +
              '</span>' +
              '  <span style="min-width:0;">' +
              '    <div class="flash-step-title">' + escapeHtml(st.title) + '</div>' +
              '    <div class="flash-step-sub">' + escapeHtml(st.sub) + '</div>' +
              '  </span>' +
              '</button>'
            );
          })
          .join('') +
        '</div>'
      );
    }

    function updateFlashContextBarOnly() {
      var wrap = document.getElementById('flash-context-bar-wrap');
      if (wrap) {
        wrap.innerHTML = buildFlashContextBarHtml();
      }
    }

    function renderFlashModal() {
      if (!flashState.open) return;
      var job = flashState.activeJob;
      var running = !!(job && job.status === 'running');
      var step = Math.max(1, Math.min(3, Number(flashState.step || 1)));
      flashState.step = step;

      var templateOptions = [];
      flashState.savedDevices.forEach(function (d) {
        var key = 'saved:' + d.filename;
        templateOptions.push(
          '<option value="' +
            escapeHtml(key) +
            '"' +
            (flashState.selectedTemplateKey === key ? ' selected' : '') +
            '>Saved: ' +
            escapeHtml(d.filename) +
            (d.update_available ? ' (Update available)' : '') +
            '</option>'
        );
      });
      flashState.presets.forEach(function (p) {
        var key = 'preset:' + p.id;
        templateOptions.push(
          '<option value="' +
            escapeHtml(key) +
            '"' +
            (flashState.selectedTemplateKey === key ? ' selected' : '') +
            '>Preset: ' +
            escapeHtml(p.label) +
            '</option>'
        );
      });

      var usbOptions = flashState.usbPorts.length
        ? flashState.usbPorts
            .map(function (p) {
              return (
                '<option value="' +
                escapeHtml(p.port) +
                '"' +
                (flashState.selectedUsbPort === p.port ? ' selected' : '') +
                '>' +
                escapeHtml(p.label) +
                '</option>'
              );
            })
            .join('')
        : '<option value="">No USB serial ports detected (/dev/ttyACM* / /dev/ttyUSB*)</option>';

      var wifiWarnHtml =
        flashState.missingWifi && flashState.missingWifi.length > 0
          ? '<div class="alert-box-amber">Set your real <strong>' +
            escapeHtml(flashState.missingWifi.join(', ')) +
            '</strong> in secrets.yaml before flashing so new devices join your Wi-Fi immediately.</div>'
          : '';

      var errHtml = flashState.errorMsg
        ? '<div class="alert-box-rose">' + escapeHtml(flashState.errorMsg) + '</div>'
        : '';

      var binHtml = buildFlashBinBadgeHtml();
      var binBadgeHtml =
        '<div id="flash-cached-bin-wrap"' +
        (binHtml ? '' : ' class="hidden"') +
        ' style="align-self:center;">' +
        binHtml +
        '</div>';

      var stepContentHtml = '';

      if (step === 1) {
        var yamlActionBusy = running || flashState.busy || flashState.saveBusy || flashState.mergeBusy;
        var secretsActionBusy = flashState.busy || flashState.saveBusy;
        var activeYamlLabelName = String(flashState.filename || '').trim() || 'device.yaml';
        stepContentHtml =
          wifiWarnHtml +
          '<div class="flash-grid-2">' +
          '  <div class="flash-editor-col">' +
          '    <div class="flash-editor-hdr">' +
          '      <span class="font-semibold text-slate-800" style="font-size:12px;">1. Device Name &amp; YAML</span>' +
          '      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">' +
          '        <select id="flash-template-select" class="field-select" style="width:auto;max-width:230px;padding:4px 8px;font-size:11px;">' +
          templateOptions.join('') +
          '        </select>' +
          '        <div class="flash-action-dropdown">' +
          '          <button type="button" id="flash-yaml-dd-btn" data-flash-dd-toggle="yaml" class="actions-dropdown-btn" aria-haspopup="menu" aria-expanded="false"' +
          (yamlActionBusy ? ' disabled' : '') +
          '><span>' +
          (flashState.saveBusy ? 'Saving...' : 'Yaml actions') +
          '</span>' +
          FLASH_CHEVRON_SVG +
          '</button>' +
          '          <div class="actions-menu flash-action-menu hidden" role="menu" aria-label="YAML actions">' +
          '            <button type="button" id="flash-device-file-btn" class="actions-menu-item" role="menuitem"' +
          (yamlActionBusy ? ' disabled' : '') +
          '><span>Upload .yaml</span></button>' +
          '            <button type="button" id="flash-save-yaml-btn" class="actions-menu-item" role="menuitem"' +
          (yamlActionBusy ? ' disabled' : '') +
          '><span id="flash-save-yaml-label">' +
          (flashState.saveBusy ? 'Saving...' : 'Save ' + escapeHtml(activeYamlLabelName)) +
          '</span></button>' +
          '          </div>' +
          '          <input id="flash-device-file" type="file" accept=".yaml,.yml,text/yaml" style="display:none;" />' +
          '        </div>' +
          '      </div>' +
          '    </div>' +
          '    <div style="display:flex;align-items:center;gap:8px;">' +
          '      <label style="font-size:11px;color:#475569;white-space:nowrap;">Device Filename:</label>' +
          '      <input id="flash-filename-input" value="' +
          escapeHtml(flashState.filename) +
          '" placeholder="moisture4.yaml" class="field-input font-mono" style="flex:1;" />' +
          '    </div>' +
          '    <div id="flash-merge-banner-wrap">' +
          buildFlashMergeBannerHtml() +
          '</div>' +
          '    <div id="flash-node-mismatch-wrap">' +
          buildFlashNodeMismatchHtml(flashState.filename, flashState.deviceYaml) +
          '</div>' +
          '    <textarea id="flash-device-yaml" rows="13" spellcheck="false" class="dark-textarea"></textarea>' +
          '  </div>' +
          '  <div class="flash-editor-col">' +
          '    <div class="flash-editor-hdr">' +
          '      <span class="font-semibold text-slate-800" style="font-size:12px;">2. secrets.yaml <span class="font-mono" style="font-weight:400;color:#64748b;">(' +
          flashState.secretsRedactedCount +
          ' &lt;REDACTED&gt;)</span></span>' +
          '      <div class="flash-action-dropdown">' +
          '        <button type="button" id="flash-secrets-dd-btn" data-flash-dd-toggle="secrets" class="actions-dropdown-btn" aria-haspopup="menu" aria-expanded="false"' +
          (secretsActionBusy ? ' disabled' : '') +
          '><span>Secrets actions</span>' +
          FLASH_CHEVRON_SVG +
          '</button>' +
          '        <div class="actions-menu flash-action-menu hidden" role="menu" aria-label="Secrets actions">' +
          '          <button type="button" id="flash-secrets-file-btn" class="actions-menu-item" role="menuitem"' +
          (secretsActionBusy ? ' disabled' : '') +
          '><span>Upload secrets.yaml</span></button>' +
          '          <button type="button" id="flash-save-secrets-btn" class="actions-menu-item" role="menuitem"' +
          (secretsActionBusy ? ' disabled' : '') +
          '><span>Save Secrets</span></button>' +
          '        </div>' +
          '        <input id="flash-secrets-file" type="file" accept=".yaml,.yml,text/yaml" style="display:none;" />' +
          '      </div>' +
          '    </div>' +
          '    <label style="display:inline-flex;align-items:center;gap:8px;font-size:11px;color:#475569;cursor:pointer;min-height:29px;">' +
          '      <input id="flash-auto-secrets" type="checkbox"' +
          (flashState.autoFillSecrets ? ' checked' : '') +
          ' />' +
          '      <span>Auto-generate missing *_api_key / *_ota_password &amp; seed MQTT/webserver</span>' +
          '    </label>' +
          '    <textarea id="flash-secrets-yaml" rows="13" spellcheck="false" class="dark-textarea"></textarea>' +
          '  </div>' +
          '</div>';
      } else if (step === 2) {
        stepContentHtml =
          '<div class="subcard-slate" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;font-size:12px;">' +
          '  <div>' +
          '    <div class="font-semibold text-slate-900">Select Build Host</div>' +
          '    <div style="font-size:11px;color:#475569;">Compile locally on Pi 4B (single-core safe) or offload multi-core compilation to an SSH/SFTP build machine.</div>' +
          '  </div>' +
          '  <div class="segmented-bar">' +
          '    <button type="button" data-flash-build-host="local" class="seg-btn' +
          (flashState.buildHost === 'local' ? ' active' : '') +
          '">Pi 4B (Local)</button>' +
          '    <button type="button" data-flash-build-host="remote" class="seg-btn' +
          (flashState.buildHost === 'remote' ? ' active' : '') +
          '">Remote Host (SSH)</button>' +
          '  </div>' +
          '</div>' +
          (flashState.buildHost === 'remote'
            ? '<div id="flash-remote-card-wrap">' + buildRemoteConfigCardHtml(running) + '</div>'
            : '<div id="flash-env-banner-wrap">' + buildFlashEnvBannerHtml() + '</div>');
      } else {
        var otaSleepBarHtml =
          flashState.targetMode === 'ota'
            ? '<div id="flash-ota-auth-wrap" style="width:100%;">' +
              buildFlashOtaAuthSectionHtml(running) +
              '</div>' +
              '<div style="width:100%;display:flex;flex-wrap:wrap;align-items:center;gap:14px;font-size:11px;color:#334155;">' +
              '  <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">' +
              '    <input type="checkbox" id="flash-auto-sleep-chk"' + (flashState.autoHandleSleep ? ' checked' : '') + ' />' +
              '    <span>Auto-handle sleeping device (pre-compile, queue <strong>Keep Awake</strong>, wait for wake &amp; flash)</span>' +
              '  </label>' +
              (flashState.autoHandleSleep
                ? '  <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">' +
                  '    <input type="checkbox" id="flash-restore-sleep-chk"' + (flashState.restoreSleepAfterOta ? ' checked' : '') + ' />' +
                  '    <span>Restore Deep Sleep (ON) automatically after OTA finishes</span>' +
                  '  </label>'
                : '') +
              '</div>'
            : '<div style="width:100%;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;padding-top:6px;border-top:1px dashed #cbd5e1;font-size:11px;color:#334155;">' +
              '  <span><strong>Local USB Upload Port:</strong> <span class="font-mono">' +
              escapeHtml(getSelectedUsbLabel() || 'No USB serial port selected — click Rescan USB') +
              '</span></span>' +
              '  <span style="color:#64748b;">For initial flash or recovery, hold BOOT &rarr; tap RESET &rarr; release BOOT before clicking Rescan USB.</span>' +
              '</div>';

        var actionDisabled =
          running ||
          flashState.busy ||
          flashState.saveBusy ||
          flashState.mergeBusy ||
          flashState.cleanBusy ||
          flashState.probeBusy ||
          !flashState.esphomeAvailable;

        var hostSummaryText =
          flashState.buildHost === 'remote'
            ? String((flashState.remoteConfig && flashState.remoteConfig.host) || '').trim()
              ? 'Remote SSH (' +
                escapeHtml(
                  (String(flashState.remoteConfig.username || '').trim() || 'ubuntu') +
                    '@' +
                    String(flashState.remoteConfig.host || '').trim() +
                    ':' +
                    (flashState.remoteConfig.port || 22)
                ) +
                ') · Multi-core compile, local flash'
              : 'Remote Host (SSH) · Configure host/credentials in Step 2'
            : 'Pi 4B (Local' +
              (flashState.esphomeVersion ? ' · v' + escapeHtml(flashState.esphomeVersion) : '') +
              ') · Single-core safe local ESPHome compile';

        stepContentHtml =
          '<div class="subcard-slate" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;font-size:12px;">' +
          '  <div>' +
          '    <div class="font-semibold text-slate-900">Build Host</div>' +
          '    <div style="font-size:11px;color:#475569;">' +
          hostSummaryText +
          '</div>' +
          '  </div>' +
          '  <div class="segmented-bar">' +
          '    <button type="button" data-flash-build-host="local" class="seg-btn' +
          (flashState.buildHost === 'local' ? ' active' : '') +
          '">Pi 4B (Local)</button>' +
          '    <button type="button" data-flash-build-host="remote" class="seg-btn' +
          (flashState.buildHost === 'remote' ? ' active' : '') +
          '">Remote Host (SSH)</button>' +
          '  </div>' +
          '</div>' +
          '<div class="subcard-slate" style="display:flex;flex-direction:column;gap:10px;font-size:12px;">' +
          '  <div style="display:flex;flex-wrap:wrap;align-items:flex-end;gap:12px;">' +
          '    <div>' +
          '      <span class="field-label">Local Upload Method</span>' +
          '      <div class="segmented-bar">' +
          '        <button type="button" data-flash-target-mode="usb" class="seg-btn' +
          (flashState.targetMode === 'usb' ? ' active' : '') +
          '">Local USB Serial</button>' +
          '        <button type="button" data-flash-target-mode="ota" class="seg-btn' +
          (flashState.targetMode === 'ota' ? ' active' : '') +
          '">Local Wi-Fi OTA</button>' +
          '      </div>' +
          '    </div>' +
          (flashState.targetMode === 'usb'
            ? '    <div style="flex:1;min-width:250px;">' +
              '      <label class="field-label">Local USB Serial Port (Pi 4B)</label>' +
              '      <div style="display:flex;gap:6px;flex-wrap:wrap;">' +
              '        <select id="flash-usb-select" class="field-select font-mono" style="flex:1;min-width:170px;">' +
              usbOptions +
              '        </select>' +
              '        <button type="button" id="flash-rescan-usb-btn" class="btn-secondary" style="white-space:nowrap;">' +
              ICON_REFRESH +
              ' Rescan USB</button>' +
              '        <button type="button" id="flash-probe-target-btn" class="btn-secondary" style="white-space:nowrap;"' +
              (running || flashState.probeBusy || !flashState.selectedUsbPort ? ' disabled' : '') +
              '>' +
              (flashState.probeBusy ? 'Reading...' : 'Read Device Name') +
              '</button>' +
              '      </div>' +
              '    </div>'
            : '    <div style="flex:1;min-width:250px;">' +
              '      <label class="field-label">Local Wi-Fi OTA Hostname or IP</label>' +
              '      <div style="display:flex;gap:6px;flex-wrap:wrap;">' +
              '        <input id="flash-ota-input" value="' +
              escapeHtml(flashState.otaTarget) +
              '" placeholder="moisture4.local or 192.168.1.85" class="field-input font-mono" style="flex:1;min-width:170px;" />' +
              '        <button type="button" id="flash-probe-target-btn" class="btn-secondary" style="white-space:nowrap;"' +
              (running || flashState.probeBusy || !String(flashState.otaTarget || '').trim() ? ' disabled' : '') +
              '>' +
              (flashState.probeBusy ? 'Reading...' : 'Read Device Name') +
              '</button>' +
              '      </div>' +
              '    </div>') +
          '  </div>' +
          binBadgeHtml +
          '<div id="flash-probe-status-wrap">' +
          buildFlashProbeStatusHtml(running) +
          '</div>' +
          otaSleepBarHtml +
          '</div>' +
          '<div class="flash-actions-bar">' +
          '  <div class="flash-actions-group">' +
          '    <div class="flash-action-dropdown">' +
          '      <button type="button" id="flash-step3-build-dd-btn" data-flash-dd-toggle="step3_build" class="actions-dropdown-btn" aria-haspopup="menu" aria-expanded="false"' +
          (actionDisabled ? ' disabled' : '') +
          '><span>Build actions</span>' +
          FLASH_CHEVRON_SVG +
          '</button>' +
          '      <div class="actions-menu flash-action-menu flash-action-menu-left hidden" role="menu" aria-label="Build actions">' +
          '        <button type="button" id="flash-build-flash-btn" class="actions-menu-item is-flash" role="menuitem" style="font-weight:600;"' +
          (actionDisabled ? ' disabled' : '') +
          '><span>' +
          escapeHtml(getFlashPrimaryActionLabel()) +
          '</span></button>' +
          '        <div class="actions-menu-sep"></div>' +
          '        <button type="button" id="flash-compile-local-btn" class="actions-menu-item" role="menuitem"' +
          (actionDisabled ? ' disabled' : '') +
          '><span>Local Compile Only</span></button>' +
          '        <button type="button" id="flash-compile-remote-btn" class="actions-menu-item" role="menuitem"' +
          (actionDisabled ? ' disabled' : '') +
          '><span>Remote Compile Only</span></button>' +
          '        <button type="button" id="flash-upload-only-btn" class="actions-menu-item" role="menuitem"' +
          (actionDisabled ? ' disabled' : '') +
          '><span>' +
          escapeHtml(getFlashUploadOnlyActionLabel()) +
          '</span></button>' +
          '      </div>' +
          '    </div>' +
          '  </div>' +
          '  <div class="flash-actions-group">' +
          '    <button type="button" id="flash-cancel-job-btn"' +
          (!running ? ' disabled' : '') +
          ' class="btn-rose-soft">Cancel Job</button>' +
          '  </div>' +
          '</div>' +
          '<div style="display:flex;flex-direction:column;gap:6px;">' +
          '  <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;font-size:12px;">' +
          '    <span class="font-semibold text-slate-800">Build &amp; Flash Output</span>' +
          '    <div id="flash-job-status-line">' +
          renderFlashJobStatusInner(job) +
          '</div>' +
          '  </div>' +
          '  <pre id="flash-log-pre" class="flash-log-pre"></pre>' +
          '</div>';
      }

      flashBackdrop.innerHTML =
        '<div class="modal-panel modal-6xl">' +
        '  <div class="modal-header">' +
        '    <div>' +
        '      <h3 id="flash-modal-title" class="modal-title">' +
        ICON_ZAP +
        ' ESPHome Firmware Builder &amp; USB / OTA Flasher</h3>' +
        '      <p class="modal-sub">Prepare node YAML &amp; secrets, choose Pi 4B or Remote SSH host, and compile/flash via USB or sleeping-aware Wi-Fi OTA.</p>' +
        '    </div>' +
        '    <button type="button" id="flash-modal-close" class="modal-close-btn">' +
        ICON_X +
        '</button>' +
        '  </div>' +
        '  <div id="flash-context-bar-wrap">' +
        buildFlashContextBarHtml() +
        '</div>' +
        buildFlashStepperHtml(step) +
        errHtml +
        stepContentHtml +
        '  <div class="flash-wizard-footer">' +
        '    <span class="font-mono" style="font-size:11px;color:#64748b;">Step ' +
        step +
        ' of 3</span>' +
        '    <div style="display:flex;align-items:center;gap:8px;">' +
        '      <button type="button" id="flash-prev-btn"' +
        (step <= 1 ? ' disabled' : '') +
        ' class="btn-secondary">Prev</button>' +
        '      <button type="button" id="flash-next-btn"' +
        (step >= 3 ? ' disabled' : '') +
        ' class="btn-cyan">Next</button>' +
        '      <button type="button" id="flash-close-btn" class="btn-secondary">' +
        (flashState.activeJob && flashState.activeJob.status === 'ok' ? 'Close' : 'Cancel') +
        '</button>' +
        '    </div>' +
        '  </div>' +
        '</div>';

      if (step === 1) {
        document.getElementById('flash-device-yaml').value = flashState.deviceYaml;
        document.getElementById('flash-secrets-yaml').value = flashState.secretsYaml;
      } else if (step === 2) {
        var sshKeyArea = document.getElementById('flash-remote-ssh-key');
        if (sshKeyArea) sshKeyArea.value = flashState.remoteConfig.ssh_private_key || '';
      }
      flashBackdrop.classList.remove('hidden');
      if (step === 3) {
        updateFlashJobConsoleOnly();
      } else if (step === 1) {
        updateFlashMismatchBannerOnly();
      }
      bindFlashEvents();
    }

    function bindFlashEvents() {
      document.getElementById('flash-modal-close').addEventListener('click', closeFlashModal);
      document.getElementById('flash-close-btn').addEventListener('click', closeFlashModal);

      flashBackdrop.querySelectorAll('button[data-flash-step]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncFlashInputsToState();
          var targetStep = parseInt(btn.getAttribute('data-flash-step') || '1', 10);
          if (targetStep >= 1 && targetStep <= 3) {
            flashState.step = targetStep;
            flashState.errorMsg = '';
            renderFlashModal();
            if (flashState.step === 2 && flashState.buildHost === 'remote' && !flashState.remoteProbe) {
              probeRemoteHostSilently();
            } else if (
              flashState.step === 3 &&
              flashState.targetMode === 'ota' &&
              String(flashState.otaTarget || '').trim() &&
              !flashState.otaAuth.busy &&
              flashState.otaAuth.target !== String(flashState.otaTarget || '').trim()
            ) {
              verifyOtaCredentials(true, null);
            }
          }
        });
      });

      var prevBtn = document.getElementById('flash-prev-btn');
      if (prevBtn) {
        prevBtn.addEventListener('click', function () {
          syncFlashInputsToState();
          if (flashState.step > 1) {
            flashState.step -= 1;
            flashState.errorMsg = '';
            renderFlashModal();
          }
        });
      }

      var nextBtn = document.getElementById('flash-next-btn');
      if (nextBtn) {
        nextBtn.addEventListener('click', function () {
          syncFlashInputsToState();
          if (flashState.step === 1 && !String(flashState.filename || '').trim()) {
            flashState.errorMsg = 'Enter a Device Filename (e.g. device1.yaml) before continuing.';
            renderFlashModal();
            return;
          }
          if (flashState.step < 3) {
            flashState.step += 1;
            flashState.errorMsg = '';
            renderFlashModal();
            if (flashState.step === 2 && flashState.buildHost === 'remote' && !flashState.remoteProbe) {
              probeRemoteHostSilently();
            } else if (
              flashState.step === 3 &&
              flashState.targetMode === 'ota' &&
              String(flashState.otaTarget || '').trim() &&
              !flashState.otaAuth.busy &&
              flashState.otaAuth.target !== String(flashState.otaTarget || '').trim()
            ) {
              verifyOtaCredentials(true, null);
            }
          }
        });
      }

      var fnInput = document.getElementById('flash-filename-input');
      var ymInput = document.getElementById('flash-device-yaml');
      if (fnInput) {
        fnInput.addEventListener('input', function () {
          flashState.filename = fnInput.value;
          flashState.pendingRenameConfirm = null;
          var saveYamlLbl = document.getElementById('flash-save-yaml-label');
          if (saveYamlLbl && !flashState.saveBusy) {
            saveYamlLbl.textContent = 'Save ' + (String(fnInput.value || '').trim() || 'device.yaml');
          }
          updateFlashMismatchBannerOnly();
          updateFlashContextBarOnly();
        });
      }
      if (ymInput) {
        ymInput.addEventListener('input', function () {
          flashState.deviceYaml = ymInput.value;
          flashState.mergeReport = null;
          flashState.showMergeDiff = false;
          flashState.pendingRenameConfirm = null;
          updateFlashMismatchBannerOnly();
          updateFlashContextBarOnly();
        });
      }

      var otaInput = document.getElementById('flash-ota-input');
      if (otaInput) {
        otaInput.addEventListener('input', function () {
          flashState.otaTarget = otaInput.value;
          flashState.targetProbe = null;
          flashState.pendingRenameConfirm = null;
          if (flashState.otaAuth.target !== String(otaInput.value || '').trim()) {
            flashState.otaAuth.status = '';
            flashState.otaAuth.ok = false;
            flashState.otaAuth.showInput = false;
            flashState.otaAuth.message = '';
          }
          updateFlashContextBarOnly();
          updateFlashProbeStatusOnly();
          updateFlashOtaAuthOnly();
          var pb = document.getElementById('flash-probe-target-btn');
          if (pb && !flashState.probeBusy) {
            pb.disabled = !String(flashState.otaTarget || '').trim();
          }
        });
      }

      var usbSelect = document.getElementById('flash-usb-select');
      if (usbSelect) {
        usbSelect.addEventListener('change', function () {
          flashState.selectedUsbPort = usbSelect.value;
          flashState.targetProbe = null;
          flashState.pendingRenameConfirm = null;
          renderFlashModal();
        });
      }

      var autoSleepChk = document.getElementById('flash-auto-sleep-chk');
      if (autoSleepChk) {
        autoSleepChk.addEventListener('change', function () {
          syncFlashInputsToState();
          flashState.autoHandleSleep = !!autoSleepChk.checked;
          renderFlashModal();
        });
      }
      var restoreSleepChk = document.getElementById('flash-restore-sleep-chk');
      if (restoreSleepChk) {
        restoreSleepChk.addEventListener('change', function () {
          flashState.restoreSleepAfterOta = !!restoreSleepChk.checked;
        });
      }

      flashBackdrop.querySelectorAll('button[data-flash-build-host]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncFlashInputsToState();
          flashState.buildHost = btn.getAttribute('data-flash-build-host') || 'local';
          flashState.pendingRenameConfirm = null;
          flashState.errorMsg = '';
          renderFlashModal();
          if (flashState.buildHost === 'remote' && !flashState.remoteProbe) {
            probeRemoteHostSilently();
          }
        });
      });

      bindRemoteCardEvents();
      bindFlashCacheButtons();
      bindFlashProbeActionButtons();
      bindFlashOtaAuthEvents();

      var probeBtn = document.getElementById('flash-probe-target-btn');
      if (probeBtn) {
        probeBtn.addEventListener('click', function () {
          probeCurrentFlashTarget(false);
        });
      }

      flashBackdrop.querySelectorAll('button[data-flash-target-mode]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          syncFlashInputsToState();
          flashState.targetMode = btn.getAttribute('data-flash-target-mode');
          flashState.targetProbe = null;
          flashState.pendingRenameConfirm = null;
          renderFlashModal();
          if (
            flashState.step === 3 &&
            flashState.targetMode === 'ota' &&
            String(flashState.otaTarget || '').trim() &&
            !flashState.otaAuth.busy &&
            flashState.otaAuth.target !== String(flashState.otaTarget || '').trim()
          ) {
            verifyOtaCredentials(true, null);
          }
        });
      });

      var rescanBtn = document.getElementById('flash-rescan-usb-btn');
      if (rescanBtn) {
        rescanBtn.addEventListener('click', rescanUsbPorts);
      }

      var tplSelect = document.getElementById('flash-template-select');
      if (tplSelect) {
        tplSelect.addEventListener('change', function () {
          syncFlashInputsToState();
          var val = tplSelect.value;
          flashState.selectedTemplateKey = val;
          flashState.mergeReport = null;
          flashState.showMergeDiff = false;
          if (val.indexOf('saved:') === 0) {
            var fn = val.slice(6);
            var sMatch = flashState.savedDevices.find(function (d) {
              return d.filename === fn;
            });
            if (sMatch) {
              flashState.filename = sMatch.filename;
              flashState.deviceYaml = sMatch.content;
            }
          } else if (val.indexOf('preset:') === 0) {
            var pid = val.slice(7);
            var pMatch = flashState.presets.find(function (p) {
              return p.id === pid;
            });
            if (pMatch) {
              flashState.filename = pMatch.filename;
              flashState.deviceYaml = pMatch.content;
            }
          }
          renderFlashModal();
        });
      }

      bindFlashDropdownToggles(flashBackdrop);
      if (!flashBackdrop._ddOutsideBound) {
        flashBackdrop._ddOutsideBound = true;
        document.addEventListener('click', function (e) {
          if (!flashState.open) return;
          if (e.target && e.target.closest && e.target.closest('.flash-action-dropdown')) return;
          closeAllFlashDropdowns();
        });
        document.addEventListener('keydown', function (e) {
          if (e.key === 'Escape' && flashState.open) {
            closeAllFlashDropdowns();
          }
        });
      }

      var devFile = document.getElementById('flash-device-file');
      var devFileBtn = document.getElementById('flash-device-file-btn');
      if (devFileBtn && devFile) {
        devFileBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          devFile.click();
        });
      }
      if (devFile) {
        devFile.addEventListener('change', function () {
          var f = devFile.files && devFile.files[0];
          if (!f) return;
          var reader = new FileReader();
          reader.onload = function () {
            syncFlashInputsToState();
            flashState.filename = f.name || flashState.filename;
            flashState.deviceYaml = String(reader.result || '');
            flashState.selectedTemplateKey = '';
            flashState.mergeReport = null;
            flashState.showMergeDiff = false;
            renderFlashModal();
          };
          reader.readAsText(f);
        });
      }

      var secFile = document.getElementById('flash-secrets-file');
      var secFileBtn = document.getElementById('flash-secrets-file-btn');
      if (secFileBtn && secFile) {
        secFileBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          secFile.click();
        });
      }
      if (secFile) {
        secFile.addEventListener('change', function () {
          var f = secFile.files && secFile.files[0];
          if (!f) return;
          var reader = new FileReader();
          reader.onload = function () {
            syncFlashInputsToState();
            flashState.secretsYaml = String(reader.result || '');
            renderFlashModal();
          };
          reader.readAsText(f);
        });
      }

      var saveYamlBtn = document.getElementById('flash-save-yaml-btn');
      if (saveYamlBtn) {
        saveYamlBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          saveDeviceYamlFromFlashModal();
        });
      }

      var saveSecretsBtn = document.getElementById('flash-save-secrets-btn');
      if (saveSecretsBtn) {
        saveSecretsBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          saveSecretsFromFlashModal();
        });
      }

      var compileLocalBtn = document.getElementById('flash-compile-local-btn');
      if (compileLocalBtn) {
        compileLocalBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          startFlashJob('compile_only', 'local');
        });
      }
      var compileRemoteBtn = document.getElementById('flash-compile-remote-btn');
      if (compileRemoteBtn) {
        compileRemoteBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          startFlashJob('compile_only', 'remote');
        });
      }
      var uploadOnlyBtn = document.getElementById('flash-upload-only-btn');
      if (uploadOnlyBtn) {
        uploadOnlyBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          startFlashJob('upload_only');
        });
      }
      var buildFlashBtn = document.getElementById('flash-build-flash-btn');
      if (buildFlashBtn) {
        buildFlashBtn.addEventListener('click', function () {
          closeAllFlashDropdowns();
          startFlashJob('compile_and_flash');
        });
      }
      var cancelJobBtn = document.getElementById('flash-cancel-job-btn');
      if (cancelJobBtn) {
        cancelJobBtn.addEventListener('click', cancelActiveFlashJob);
      }
    }

    async function openFlashModal(opts) {
      flashState.errorMsg = '';
      flashState.remoteNotice = '';
      flashState.confirmCleanScope = '';
      flashState.confirmRemoteCleanScope = '';
      flashState.mergeReport = null;
      flashState.showMergeDiff = false;
      flashState.pendingOtaContext = null;
      flashState.targetProbe = null;
      flashState.pendingRenameConfirm = null;
      flashState.probeBusy = false;
      flashState.otaAuth = {
        busy: false,
        target: '',
        status: '',
        ok: false,
        authRequired: true,
        showInput: false,
        savedToSecrets: false,
        secretKey: '',
        message: '',
        candidatePassword: '',
        showPassText: false,
      };
      flashState.step = 1;
      if (!opts || !opts.sensor) {
        flashState.targetSensorId = '';
        flashState.targetChip = '';
      }
      try {
        var res = await fetch('api/esphome/state');
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'HTTP ' + res.status);
        applyFlashStateSnapshot(json, false);
        if (opts && opts.sensor) {
          applyFlashSensorTarget(opts);
        }
        if (flashState.activeJob && flashState.activeJob.status === 'running') {
          flashState.step = 3;
        }
        flashState.open = true;
        renderFlashModal();
        if (flashState.activeJob && flashState.activeJob.status === 'running') {
          scheduleFlashJobPoll(flashState.activeJob.job_id);
        } else if (flashState.buildHost === 'remote') {
          probeRemoteHostSilently();
        }
      } catch (err) {
        deps.notify(
          'err',
          'Could not open ESPHome Flasher: ' + (err && err.message ? err.message : 'Unknown error')
        );
      }
    }

    // ------------------------------------------------------------------
    // 7. Cancelable Wake-Wait Spinner Dialog (auto-resumes on wake)
    // ------------------------------------------------------------------
    var wakeWaitTimer = null;
    var wakePollTimer = null;
    var wakeActiveToken = 0;

    function formatDurationMmSs(seconds) {
      var s = Math.max(0, Math.floor(seconds));
      var mins = Math.floor(s / 60);
      var rem = s % 60;
      return (mins < 10 ? '0' : '') + mins + ':' + (rem < 10 ? '0' : '') + rem;
    }

    function formatRelativeSpan(seconds) {
      var abs = Math.max(0, Math.round(Math.abs(seconds)));
      if (abs < 60) return abs + 's';
      var m = Math.floor(abs / 60);
      var s = abs % 60;
      if (m < 60) return m + 'm ' + s + 's';
      var h = Math.floor(m / 60);
      return h + 'h ' + (m % 60) + 'm';
    }

    function closeWakeWaitModal() {
      wakeActiveToken += 1;
      if (wakeWaitTimer) {
        global.clearInterval(wakeWaitTimer);
        wakeWaitTimer = null;
      }
      if (wakePollTimer) {
        global.clearInterval(wakePollTimer);
        wakePollTimer = null;
      }
      if (wakeWaitBackdrop) {
        wakeWaitBackdrop.classList.add('hidden');
        wakeWaitBackdrop.innerHTML = '';
      }
    }

    function openWakeWaitModal(opts) {
      closeWakeWaitModal();
      if (!wakeWaitBackdrop || !opts || !opts.sensor) return;
      var myToken = ++wakeActiveToken;
      var s = opts.sensor;
      var devId = s.device_id;
      var actionLabel = opts.actionLabel || 'Action';
      var sleepMinutes = Number(opts.sleepMinutes || s.sleep_minutes || 30);
      var lastContactTs = opts.lastContactTs || s.last_ts || s.last_rssi_ts || null;
      var estWakeTs = opts.estWakeTs || (lastContactTs ? lastContactTs + sleepMinutes * 60 : null);
      var sinceTs = Number(opts.sinceTs || Math.floor(Date.now() / 1000) - 2);
      var startedAtMs = Date.now();
      var st = deps.getState();
      var tz = st ? st.timezone : undefined;
      var keepAwakeQueued = !!s.keep_awake;

      function updateDynamicClocks() {
        var elapsedEl = document.getElementById('wake-wait-elapsed');
        var lastAgeEl = document.getElementById('wake-wait-last-age');
        var estCountdownEl = document.getElementById('wake-wait-est-countdown');
        var nowSec = Math.floor(Date.now() / 1000);
        if (elapsedEl) {
          elapsedEl.textContent = formatDurationMmSs((Date.now() - startedAtMs) / 1000);
        }
        if (lastAgeEl) {
          lastAgeEl.textContent = lastContactTs ? formatRelativeSpan(nowSec - lastContactTs) + ' ago' : 'Never seen';
        }
        if (estCountdownEl) {
          if (!estWakeTs) {
            estCountdownEl.textContent = 'Waiting for first check-in';
          } else {
            var diff = estWakeTs - nowSec;
            if (diff > 0) {
              estCountdownEl.textContent = 'in ~' + formatRelativeSpan(diff);
              estCountdownEl.className = 'text-xs font-mono text-cyan-700';
            } else {
              estCountdownEl.textContent = 'Due now (+' + formatRelativeSpan(-diff) + ' past window)';
              estCountdownEl.className = 'text-xs font-mono text-amber-700 font-semibold';
            }
          }
        }
      }

      var lastContactStr = lastContactTs ? formatClock(lastContactTs, tz, true) : 'Never';
      var estWakeStr = estWakeTs ? formatClock(estWakeTs, tz, true) : 'Unknown (no baseline)';

      wakeWaitBackdrop.innerHTML =
        '<div class="modal-panel modal-lg">' +
        '  <div class="modal-header">' +
        '    <div>' +
        '      <h3 id="wake-wait-modal-title" class="modal-title">' +
        '        Waiting for ' + escapeHtml(s.friendly_name || devId) +
        '      </h3>' +
        '      <p class="modal-sub font-mono">' + escapeHtml(devId) + ' · Pending: ' + escapeHtml(actionLabel) + '</p>' +
        '    </div>' +
        '    <button type="button" id="wake-wait-close" class="modal-close-btn">' + ICON_X + '</button>' +
        '  </div>' +
        '  <div class="wake-wait-hero">' +
        '    <div class="wake-spinner-ring" aria-hidden="true"></div>' +
        '    <div style="flex:1;min-width:0;">' +
        '      <div class="text-sm font-semibold text-slate-900">Node is not responding (possibly in deep sleep)</div>' +
        '      <div class="text-xs text-slate-600" style="margin-top:2px;">' +
        escapeHtml(
          opts.keepAwakeNotice ||
            ('Listening for MQTT check-in or ESPHome HTTP port 80. ' + actionLabel + ' will resume automatically when it wakes.')
        ) +
        '</div>' +
        '    </div>' +
        '    <div style="text-align:right;flex-shrink:0;">' +
        '      <div class="text-xs text-slate-500">Spinning</div>' +
        '      <div id="wake-wait-elapsed" class="font-mono font-bold text-slate-900" style="font-size:18px;">00:00</div>' +
        '    </div>' +
        '  </div>' +
        '  <div class="wake-wait-stats-grid">' +
        '    <div class="wake-stat-card">' +
        '      <div class="wake-stat-label">Configured Sleep Window</div>' +
        '      <div class="wake-stat-val">' + escapeHtml(sleepMinutes) + ' min</div>' +
        '      <div class="text-xs text-slate-500">Per node sleep cadence</div>' +
        '    </div>' +
        '    <div class="wake-stat-card">' +
        '      <div class="wake-stat-label">Last Contact</div>' +
        '      <div class="wake-stat-val" style="font-size:12px;">' + escapeHtml(lastContactStr) + '</div>' +
        '      <div id="wake-wait-last-age" class="text-xs font-mono text-slate-500">--</div>' +
        '    </div>' +
        '    <div class="wake-stat-card" style="grid-column:1 / -1;">' +
        '      <div class="wake-stat-label">Estimated Next Wake</div>' +
        '      <div style="display:flex;align-items:baseline;justify-content:space-between;gap:8px;flex-wrap:wrap;">' +
        '        <span class="wake-stat-val">' + escapeHtml(estWakeStr) + '</span>' +
        '        <span id="wake-wait-est-countdown" class="text-xs font-mono text-cyan-700">--</span>' +
        '      </div>' +
        '    </div>' +
        '  </div>' +
        '  <label style="display:flex;align-items:center;gap:8px;font-size:12px;color:#334155;padding:8px 10px;border:1px solid #e2e8f0;border-radius:6px;background:#f8fafc;cursor:pointer;">' +
        '    <input type="checkbox" id="wake-wait-keep-awake"' + (keepAwakeQueued || opts.keepAwakeNotice ? ' checked' : '') + ' />' +
        '    <span>Queue <strong>Keep Awake</strong> (retained <span class="font-mono">deep_sleep=OFF</span>) so the node stays online after waking</span>' +
        '  </label>' +
        '  <div class="modal-footer-end" style="justify-content:space-between;gap:8px;">' +
        (opts.extraActionLabel && typeof opts.onExtraAction === 'function'
          ? '    <button type="button" id="wake-wait-extra-btn" class="btn-cyan">' + escapeHtml(opts.extraActionLabel) + '</button>'
          : '    <span></span>') +
        '    <button type="button" id="wake-wait-cancel-btn" class="btn-secondary">Cancel Wait</button>' +
        '  </div>' +
        '</div>';

      wakeWaitBackdrop.classList.remove('hidden');
      updateDynamicClocks();

      function handleCancel() {
        closeWakeWaitModal();
        if (typeof opts.onCancel === 'function') opts.onCancel();
      }

      document.getElementById('wake-wait-close').addEventListener('click', handleCancel);
      document.getElementById('wake-wait-cancel-btn').addEventListener('click', handleCancel);
      var extraBtn = document.getElementById('wake-wait-extra-btn');
      if (extraBtn && typeof opts.onExtraAction === 'function') {
        extraBtn.addEventListener('click', function () {
          closeWakeWaitModal();
          opts.onExtraAction();
        });
      }

      var kaChk = document.getElementById('wake-wait-keep-awake');
      if (kaChk) {
        kaChk.addEventListener('change', async function () {
          try {
            await fetch('api/sensors/' + encodeURIComponent(devId) + '/keep-awake', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ keep_awake: !!kaChk.checked }),
            });
            deps.notify('ok', (kaChk.checked ? 'Queued Keep Awake (OFF)' : 'Cleared Keep Awake (ON)') + ' for ' + devId);
            deps.fetchAll();
          } catch (_e) {}
        });
      }

      wakeWaitTimer = global.setInterval(function () {
        if (myToken !== wakeActiveToken) return;
        updateDynamicClocks();
      }, 1000);

      async function pollOnce() {
        if (myToken !== wakeActiveToken) return;
        try {
          var res = await fetch(
            'api/sensors/' + encodeURIComponent(devId) + '/probe?since_ts=' + encodeURIComponent(sinceTs)
          );
          if (!res.ok) return;
          var json = await res.json();
          if (myToken !== wakeActiveToken) return;
          if (json.last_contact_ts) lastContactTs = json.last_contact_ts;
          if (json.estimated_next_wake_ts) estWakeTs = json.estimated_next_wake_ts;
          if (json.online) {
            closeWakeWaitModal();
            deps.notify('ok', devId + ' responded (' + (json.via || 'online') + ') — resuming ' + actionLabel);
            if (typeof opts.onResume === 'function') opts.onResume(json);
          }
        } catch (_e) {}
      }

      wakePollTimer = global.setInterval(pollOnce, 2000);
    }

    // ------------------------------------------------------------------
    // 8. App Log Modal (Sensor Monitor Python Backend Log)
    // ------------------------------------------------------------------
    var appLogsState = {
      open: false,
      level: 'ALL',
      deviceId: 'ALL',
      q: '',
      autoRefresh: true,
      timer: null,
      logs: [],
    };

    function closeAppLogsModal() {
      appLogsState.open = false;
      if (appLogsState.timer) {
        global.clearInterval(appLogsState.timer);
        appLogsState.timer = null;
      }
      if (appLogsBackdrop) {
        appLogsBackdrop.classList.add('hidden');
        appLogsBackdrop.innerHTML = '';
      }
    }

    function renderAppLogsLines() {
      var box = document.getElementById('app-logs-console');
      if (!box) return;
      var st = deps.getState();
      var tz = st ? st.timezone : undefined;
      var list = appLogsState.logs || [];
      if (!list.length) {
        box.innerHTML = '<div style="color:#64748b;padding:24px;text-align:center;">No Sensor Monitor log entries match these filters.</div>';
        return;
      }
      box.innerHTML = list
        .map(function (entry) {
          var lvl = String(entry.level || 'INFO').toUpperCase();
          return (
            '<div class="log-line">' +
            '  <span class="log-ts">' + escapeHtml(formatClock(entry.ts, tz, true)) + '</span>' +
            '  <span class="log-tag log-lvl-' + escapeHtml(lvl) + '">' + escapeHtml(lvl) + '</span>' +
            '  <span style="flex:1;">' + escapeHtml(entry.message) + '</span>' +
            '</div>'
          );
        })
        .join('');
      box.scrollTop = box.scrollHeight;
    }

    async function refreshAppLogsData() {
      if (!appLogsState.open) return;
      try {
        var params = new URLSearchParams({ limit: '400' });
        if (appLogsState.level && appLogsState.level !== 'ALL') params.set('level', appLogsState.level);
        if (appLogsState.deviceId && appLogsState.deviceId !== 'ALL') params.set('device_id', appLogsState.deviceId);
        if (appLogsState.q.trim()) params.set('q', appLogsState.q.trim());
        var res = await fetch('api/logs?' + params.toString());
        if (!res.ok) throw new Error('HTTP ' + res.status);
        var json = await res.json();
        appLogsState.logs = json.logs || [];
        var cntEl = document.getElementById('app-logs-count');
        if (cntEl) cntEl.textContent = appLogsState.logs.length + ' lines shown';
        renderAppLogsLines();
      } catch (err) {
        deps.notify('err', 'Failed to fetch App Log: ' + (err && err.message ? err.message : 'error'));
      }
    }

    function openAppLogsModal(initialDeviceId) {
      if (!appLogsBackdrop) return;
      appLogsState.deviceId = initialDeviceId || 'ALL';
      appLogsState.open = true;
      var st = deps.getState();
      var sensors = (st && st.sensors) || [];
      var devOptions = ['<option value="ALL">All Devices / System</option>'].concat(
        sensors.map(function (s) {
          return (
            '<option value="' + escapeHtml(s.device_id) + '"' +
            (appLogsState.deviceId === s.device_id ? ' selected' : '') +
            '>' + escapeHtml((s.friendly_name || s.device_id) + ' (' + s.device_id + ')') + '</option>'
          );
        })
      );

      appLogsBackdrop.innerHTML =
        '<div class="modal-panel modal-5xl">' +
        '  <div class="modal-header">' +
        '    <div>' +
        '      <h3 id="app-logs-modal-title" class="modal-title">' + ICON_SCROLL + ' Sensor Monitor App Log</h3>' +
        '      <p class="modal-sub">Live in-memory Python add-on runtime log (MQTT, Watchdog, SMS Alerter, HTTP Actions).</p>' +
        '    </div>' +
        '    <button type="button" id="app-logs-close" class="modal-close-btn">' + ICON_X + '</button>' +
        '  </div>' +
        '  <div class="log-toolbar">' +
        '    <select id="app-logs-level" class="field-select" style="width:auto;">' +
        '      <option value="ALL">All Levels</option>' +
        '      <option value="INFO">INFO+</option>' +
        '      <option value="WARNING">WARNING+</option>' +
        '      <option value="ERROR">ERROR Only</option>' +
        '    </select>' +
        '    <select id="app-logs-device" class="field-select" style="width:auto;">' +
        devOptions.join('') +
        '    </select>' +
        '    <input type="search" id="app-logs-search" class="field-input" style="flex:1;min-width:160px;" placeholder="Filter log text..." value="' + escapeHtml(appLogsState.q) + '" />' +
        '    <label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;color:#334155;cursor:pointer;">' +
        '      <input type="checkbox" id="app-logs-auto"' + (appLogsState.autoRefresh ? ' checked' : '') + ' /> Auto-refresh' +
        '    </label>' +
        '    <button type="button" id="app-logs-refresh-btn" class="btn-secondary">' + ICON_REFRESH + ' Refresh</button>' +
        '    <a id="app-logs-download-link" href="api/logs?download=1" class="btn-secondary" download="sensor-monitor-app-log.txt">Download .txt</a>' +
        '  </div>' +
        '  <div id="app-logs-console" class="log-console">Loading App Log...</div>' +
        '  <div class="modal-footer">' +
        '    <span id="app-logs-count" class="text-xs font-mono text-slate-500">0 lines</span>' +
        '    <button type="button" id="app-logs-close-btn" class="btn-secondary">Close</button>' +
        '  </div>' +
        '</div>';

      appLogsBackdrop.classList.remove('hidden');

      function updateDownloadHref() {
        var link = document.getElementById('app-logs-download-link');
        if (!link) return;
        var p = new URLSearchParams({ download: '1', limit: '1000' });
        if (appLogsState.level !== 'ALL') p.set('level', appLogsState.level);
        if (appLogsState.deviceId !== 'ALL') p.set('device_id', appLogsState.deviceId);
        if (appLogsState.q.trim()) p.set('q', appLogsState.q.trim());
        link.href = 'api/logs?' + p.toString();
      }

      document.getElementById('app-logs-level').value = appLogsState.level;
      document.getElementById('app-logs-close').addEventListener('click', closeAppLogsModal);
      document.getElementById('app-logs-close-btn').addEventListener('click', closeAppLogsModal);
      document.getElementById('app-logs-refresh-btn').addEventListener('click', refreshAppLogsData);
      document.getElementById('app-logs-level').addEventListener('change', function (e) {
        appLogsState.level = e.target.value || 'ALL';
        updateDownloadHref();
        refreshAppLogsData();
      });
      document.getElementById('app-logs-device').addEventListener('change', function (e) {
        appLogsState.deviceId = e.target.value || 'ALL';
        updateDownloadHref();
        refreshAppLogsData();
      });
      document.getElementById('app-logs-search').addEventListener('input', function (e) {
        appLogsState.q = e.target.value || '';
        updateDownloadHref();
        refreshAppLogsData();
      });
      var autoChk = document.getElementById('app-logs-auto');
      autoChk.addEventListener('change', function () {
        appLogsState.autoRefresh = !!autoChk.checked;
        if (appLogsState.timer) {
          global.clearInterval(appLogsState.timer);
          appLogsState.timer = null;
        }
        if (appLogsState.autoRefresh) {
          appLogsState.timer = global.setInterval(refreshAppLogsData, 3000);
        }
      });
      if (appLogsState.timer) global.clearInterval(appLogsState.timer);
      if (appLogsState.autoRefresh) {
        appLogsState.timer = global.setInterval(refreshAppLogsData, 3000);
      }
      updateDownloadHref();
      refreshAppLogsData();
    }

    // ------------------------------------------------------------------
    // 9. ESP32 System Log Modal (Live SSE + Cached MQTT Debug Logs)
    // ------------------------------------------------------------------
    var sysLogsEs = null;
    var sysLogsItems = [];

    function closeSystemLogsModal() {
      if (sysLogsEs) {
        try {
          sysLogsEs.close();
        } catch (_e) {}
        sysLogsEs = null;
      }
      if (sysLogsBackdrop) {
        sysLogsBackdrop.classList.add('hidden');
        sysLogsBackdrop.innerHTML = '';
      }
    }

    function renderSystemLogConsole(tz) {
      var box = document.getElementById('sys-logs-console');
      if (!box) return;
      if (!sysLogsItems.length) {
        box.innerHTML =
          '<div style="color:#64748b;padding:24px;text-align:center;">No cached or live ESP32 log lines yet.<br/>Flash updated firmware with <span class="font-mono">mqtt.log_topic</span> or click <strong>Wait for Live Wake</strong> when sleeping.</div>';
        return;
      }
      box.innerHTML = sysLogsItems
        .slice(-300)
        .map(function (item) {
          var src = String(item.source || 'mqtt_debug');
          var badge = src === 'esphome_live' ? 'LIVE' : 'MQTT';
          return (
            '<div class="log-line">' +
            '  <span class="log-ts">' + escapeHtml(formatClock(item.ts, tz, true)) + '</span>' +
            '  <span class="log-tag log-src-' + escapeHtml(src) + '">' + badge + '</span>' +
            '  <span style="flex:1;">' + escapeHtml(item.line) + '</span>' +
            '</div>'
          );
        })
        .join('');
      box.scrollTop = box.scrollHeight;
    }

    async function openSystemLogsModal(sensor) {
      closeSystemLogsModal();
      if (!sysLogsBackdrop || !sensor) return;
      var devId = sensor.device_id;
      var st = deps.getState();
      var tz = st ? st.timezone : undefined;

      sysLogsBackdrop.innerHTML =
        '<div class="modal-panel modal-5xl">' +
        '  <div class="modal-header">' +
        '    <div>' +
        '      <h3 id="system-logs-modal-title" class="modal-title">' + ICON_SCROLL + ' ESP32 System Log — ' + escapeHtml(sensor.friendly_name || devId) + '</h3>' +
        '      <p id="sys-logs-sub" class="modal-sub font-mono">' + escapeHtml(devId) + ' · Checking live ESPHome stream &amp; cached MQTT debug buffer...</p>' +
        '    </div>' +
        '    <button type="button" id="sys-logs-close" class="modal-close-btn">' + ICON_X + '</button>' +
        '  </div>' +
        '  <div id="sys-logs-status-bar" class="alert-box-amber hidden"></div>' +
        '  <div class="log-toolbar">' +
        '    <button type="button" id="sys-logs-refresh-btn" class="btn-secondary">' + ICON_REFRESH + ' Refresh / Reconnect</button>' +
        '    <button type="button" id="sys-logs-wait-btn" class="btn-primary hidden">Wait for Live Wake</button>' +
        '    <a href="api/sensors/' + encodeURIComponent(devId) + '/system-logs?download=1" class="btn-secondary" download="' + escapeHtml(devId) + '-system-log.txt">Download .txt</a>' +
        '  </div>' +
        '  <div id="sys-logs-console" class="log-console">Connecting to device logs...</div>' +
        '  <div class="modal-footer-end">' +
        '    <button type="button" id="sys-logs-close-btn" class="btn-secondary">Close</button>' +
        '  </div>' +
        '</div>';

      sysLogsBackdrop.classList.remove('hidden');
      document.getElementById('sys-logs-close').addEventListener('click', closeSystemLogsModal);
      document.getElementById('sys-logs-close-btn').addEventListener('click', closeSystemLogsModal);

      async function loadLogsAndStream() {
        if (sysLogsEs) {
          try {
            sysLogsEs.close();
          } catch (_e) {}
          sysLogsEs = null;
        }
        try {
          var res = await fetch('api/sensors/' + encodeURIComponent(devId) + '/system-logs');
          var json = await res.json();
          if (!res.ok) throw new Error(json.message || 'Failed');
          sysLogsItems = [].concat(json.cached_lines || []).concat(json.live_lines || []);
          renderSystemLogConsole(tz);

          var statusBar = document.getElementById('sys-logs-status-bar');
          var waitBtn = document.getElementById('sys-logs-wait-btn');
          var subEl = document.getElementById('sys-logs-sub');

          if (json.online) {
            if (statusBar) statusBar.classList.add('hidden');
            if (waitBtn) waitBtn.classList.add('hidden');
            if (subEl) subEl.textContent = devId + ' · LIVE connected (' + (json.ip_address || 'LAN') + ') + cached MQTT debug';
            if (typeof global.EventSource === 'function') {
              sysLogsEs = new global.EventSource('api/sensors/' + encodeURIComponent(devId) + '/system-logs/stream');
              sysLogsEs.addEventListener('log', function (ev) {
                try {
                  var item = JSON.parse(ev.data);
                  sysLogsItems.push(item);
                  if (sysLogsItems.length > 400) sysLogsItems = sysLogsItems.slice(-300);
                  renderSystemLogConsole(tz);
                } catch (_e) {}
              });
              sysLogsEs.addEventListener('status', function (ev) {
                try {
                  var info = JSON.parse(ev.data);
                  if (info && info.online === false && statusBar) {
                    statusBar.textContent = 'Live stream ended (' + (info.message || 'node went to sleep') + '). Showing cached lines.';
                    statusBar.classList.remove('hidden');
                    if (waitBtn) waitBtn.classList.remove('hidden');
                  }
                } catch (_e) {}
              });
            }
          } else {
            if (subEl) subEl.textContent = devId + ' · Sleeping/Offline — Showing ' + (json.cached_lines || []).length + ' cached MQTT debug lines';
            if (statusBar) {
              statusBar.textContent = 'Node is currently sleeping or offline. Cached MQTT debug lines are shown below; click "Wait for Live Wake" to stream on next wake.';
              statusBar.classList.remove('hidden');
            }
            if (waitBtn) {
              waitBtn.classList.remove('hidden');
              waitBtn.onclick = function () {
                closeSystemLogsModal();
                openWakeWaitModal({
                  sensor: sensor,
                  actionLabel: 'ESP32 System Log (Live Stream)',
                  sleepMinutes: json.sleep_minutes,
                  lastContactTs: json.last_contact_ts,
                  estWakeTs: json.estimated_next_wake_ts,
                  onResume: function () {
                    openSystemLogsModal(sensor);
                  },
                });
              };
            }
          }
        } catch (err) {
          deps.notify('err', 'System Log error: ' + (err && err.message ? err.message : 'unknown'));
        }
      }

      document.getElementById('sys-logs-refresh-btn').addEventListener('click', loadLogsAndStream);
      loadLogsAndStream();
    }

    // ------------------------------------------------------------------
    // 10. Device Web Interface Modal (SSRF-safe HA Ingress Proxy)
    // ------------------------------------------------------------------
    function closeDeviceWebModal() {
      if (deviceWebBackdrop) {
        deviceWebBackdrop.classList.add('hidden');
        deviceWebBackdrop.innerHTML = '';
      }
    }

    function openDeviceWebModal(sensor) {
      if (!deviceWebBackdrop || !sensor) return;
      var devId = sensor.device_id;
      var proxyUrl = 'api/sensors/' + encodeURIComponent(devId) + '/web/';
      var lanUrl = sensor.ip_address ? 'http://' + sensor.ip_address + '/' : '';
      deviceWebBackdrop.innerHTML =
        '<div class="modal-panel modal-6xl">' +
        '  <div class="modal-header">' +
        '    <div>' +
        '      <h3 id="device-web-modal-title" class="modal-title">' + ICON_ZAP + ' Node Web Console — ' + escapeHtml(sensor.friendly_name || devId) + '</h3>' +
        '      <p class="modal-sub font-mono">' + escapeHtml(devId) + (sensor.ip_address ? ' · ' + escapeHtml(sensor.ip_address) : '') + ' · Authenticated via Add-on Proxy</p>' +
        '    </div>' +
        '    <button type="button" id="device-web-close" class="modal-close-btn">' + ICON_X + '</button>' +
        '  </div>' +
        '  <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">' +
        '    <span class="text-xs text-slate-600">Credentials from <span class="font-mono">secrets.yaml</span> are injected server-side so Home Assistant Ingress stays seamless.</span>' +
        '    <div style="display:flex;gap:8px;flex-wrap:wrap;">' +
        '      <a href="' + proxyUrl + '" target="_blank" rel="noopener noreferrer" class="btn-secondary">Open Proxied Tab</a>' +
        (lanUrl ? '<a href="' + escapeHtml(lanUrl) + '" target="_blank" rel="noopener noreferrer" class="btn-secondary">Direct LAN (' + escapeHtml(sensor.ip_address) + ')</a>' : '') +
        '    </div>' +
        '  </div>' +
        '  <iframe src="' + proxyUrl + '" class="device-web-iframe" title="' + escapeHtml(devId) + ' Web UI"></iframe>' +
        '  <div class="modal-footer-end">' +
        '    <button type="button" id="device-web-close-btn" class="btn-secondary">Close</button>' +
        '  </div>' +
        '</div>';
      deviceWebBackdrop.classList.remove('hidden');
      document.getElementById('device-web-close').addEventListener('click', closeDeviceWebModal);
      document.getElementById('device-web-close-btn').addEventListener('click', closeDeviceWebModal);
    }

    // ------------------------------------------------------------------
    // 11. Capture Calibration Point Modal
    // ------------------------------------------------------------------
    function closeCalibrateModal() {
      if (calibrateBackdrop) {
        calibrateBackdrop.classList.add('hidden');
        calibrateBackdrop.innerHTML = '';
      }
    }

    function openCalibrateModal(sensor, onSampleLiveFn) {
      if (!calibrateBackdrop || !sensor) return;
      var devId = sensor.device_id;
      var latestV = sensor.last_voltage != null ? Number(sensor.last_voltage).toFixed(3) : '';
      calibrateBackdrop.innerHTML =
        '<div class="modal-panel modal-lg">' +
        '  <div class="modal-header">' +
        '    <div>' +
        '      <h3 id="calibrate-modal-title" class="modal-title">' + ICON_ZAP + ' Capture Calibration Point — ' + escapeHtml(sensor.friendly_name || devId) + '</h3>' +
        '      <p class="modal-sub font-mono">' + escapeHtml(devId) + ' · Current Dry V=' + Number(sensor.dry_v).toFixed(3) + 'V · Wet V=' + Number(sensor.wet_v).toFixed(3) + 'V</p>' +
        '    </div>' +
        '    <button type="button" id="calibrate-close" class="modal-close-btn">' + ICON_X + '</button>' +
        '  </div>' +
        '  <div class="subcard-slate">' +
        '    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">' +
        '      <div>' +
        '        <div class="text-xs text-slate-500">Voltage to Capture (V)</div>' +
        '        <input type="number" step="0.001" id="cal-voltage-input" class="field-input font-mono" style="width:140px;margin-top:4px;font-size:15px;font-weight:600;" value="' + escapeHtml(latestV) + '" placeholder="e.g. 2.410" />' +
        '      </div>' +
        '      <button type="button" id="cal-sample-btn" class="btn-secondary">' + ICON_REFRESH + ' Sample Live Voltage</button>' +
        '    </div>' +
        '    <div class="text-xs text-slate-500" style="margin-top:8px;">Place probe in air / dry soil and click <strong>Set as Dry V (0%)</strong>, or submerge in wet soil / water and click <strong>Set as Wet V (100%)</strong>.</div>' +
        '  </div>' +
        '  <div id="cal-error-box" class="alert-box-rose hidden"></div>' +
        '  <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">' +
        '    <button type="button" id="cal-set-dry-btn" class="btn-secondary" style="justify-content:center;border-color:#fda4af;color:#9f1239;background:#fff1f2;">Set as Dry V (0%)</button>' +
        '    <button type="button" id="cal-set-wet-btn" class="btn-primary" style="justify-content:center;">Set as Wet V (100%)</button>' +
        '  </div>' +
        '  <div class="modal-footer-end">' +
        '    <button type="button" id="cal-close-btn" class="btn-secondary">Close</button>' +
        '  </div>' +
        '</div>';

      calibrateBackdrop.classList.remove('hidden');
      document.getElementById('calibrate-close').addEventListener('click', closeCalibrateModal);
      document.getElementById('cal-close-btn').addEventListener('click', closeCalibrateModal);

      var sampleBtn = document.getElementById('cal-sample-btn');
      if (sampleBtn && typeof onSampleLiveFn === 'function') {
        sampleBtn.addEventListener('click', function () {
          onSampleLiveFn(sensor, function (reading) {
            var vInp = document.getElementById('cal-voltage-input');
            if (vInp && reading && reading.voltage != null) {
              vInp.value = Number(reading.voltage).toFixed(3);
            }
          });
        });
      }

      async function saveCalPoint(target) {
        var vInp = document.getElementById('cal-voltage-input');
        var errBox = document.getElementById('cal-error-box');
        if (errBox) errBox.classList.add('hidden');
        var rawVal = vInp ? vInp.value.trim() : '';
        try {
          var res = await fetch('api/sensors/' + encodeURIComponent(devId) + '/calibrate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ target: target, voltage: rawVal ? Number(rawVal) : null }),
          });
          var json = await res.json();
          if (!res.ok) throw new Error(json.message || 'Calibration failed');
          deps.notify(
            'ok',
            devId + ' calibrated ' + (target === 'dry' ? 'Dry V' : 'Wet V') + ' = ' + Number(json.captured_voltage).toFixed(3) + 'V'
          );
          closeCalibrateModal();
          deps.fetchAll();
        } catch (err) {
          if (errBox) {
            errBox.textContent = err && err.message ? err.message : 'Calibration error';
            errBox.classList.remove('hidden');
          }
        }
      }

      document.getElementById('cal-set-dry-btn').addEventListener('click', function () {
        saveCalPoint('dry');
      });
      document.getElementById('cal-set-wet-btn').addEventListener('click', function () {
        saveCalPoint('wet');
      });
    }

    // ------------------------------------------------------------------
    // 12. Device YAML Viewer / Downloader Modal
    // ------------------------------------------------------------------
    function closeYamlViewerModal() {
      if (yamlViewerBackdrop) {
        yamlViewerBackdrop.classList.add('hidden');
        yamlViewerBackdrop.innerHTML = '';
      }
    }

    async function openYamlViewerModal(sensor, onOpenFlasherFn) {
      if (!yamlViewerBackdrop || !sensor) return;
      var devId = sensor.device_id;
      try {
        var res = await fetch('api/sensors/' + encodeURIComponent(devId) + '/yaml');
        var json = await res.json();
        if (!res.ok) throw new Error(json.message || 'Failed to load YAML');
        var filename = json.filename || (devId + '.yaml');
        var content = json.content || '';
        var tplStatus = json.template_status || null;
        var updateNote = tplStatus && tplStatus.update_available
          ? ' · Packaged update ' + (tplStatus.template_fw_version || '') + ' available (merge in Flash Firmware)'
          : '';
        yamlViewerBackdrop.innerHTML =
          '<div class="modal-panel modal-5xl">' +
          '  <div class="modal-header">' +
          '    <div>' +
          '      <h3 id="yaml-viewer-modal-title" class="modal-title">' + ICON_FILE + ' Device YAML — ' + escapeHtml(filename) + '</h3>' +
          '      <p class="modal-sub font-mono">' + escapeHtml(json.source_label || 'ESPHome Config') + ' · !secret references preserved' + escapeHtml(updateNote) + '</p>' +
          '    </div>' +
          '    <button type="button" id="yaml-viewer-close" class="modal-close-btn">' + ICON_X + '</button>' +
          '  </div>' +
          '  <textarea id="yaml-viewer-text" readonly rows="20" class="dark-textarea" style="min-height:380px;"></textarea>' +
          '  <div class="modal-footer">' +
          '    <div style="display:flex;gap:8px;flex-wrap:wrap;">' +
          '      <button type="button" id="yaml-viewer-copy-btn" class="btn-secondary">Copy YAML</button>' +
          '      <a href="api/sensors/' + encodeURIComponent(devId) + '/yaml?download=1" class="btn-primary" download="' + escapeHtml(filename) + '">Download .yaml</a>' +
          '      <button type="button" id="yaml-viewer-flash-btn" class="btn-secondary">Open in Flash Firmware</button>' +
          '    </div>' +
          '    <button type="button" id="yaml-viewer-close-btn" class="btn-secondary">Close</button>' +
          '  </div>' +
          '</div>';
        yamlViewerBackdrop.classList.remove('hidden');
        document.getElementById('yaml-viewer-text').value = content;
        document.getElementById('yaml-viewer-close').addEventListener('click', closeYamlViewerModal);
        document.getElementById('yaml-viewer-close-btn').addEventListener('click', closeYamlViewerModal);
        document.getElementById('yaml-viewer-copy-btn').addEventListener('click', function () {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(content).then(function () {
              deps.notify('ok', 'Copied ' + filename + ' to clipboard');
            });
          } else {
            var ta = document.getElementById('yaml-viewer-text');
            if (ta) {
              ta.select();
              document.execCommand('copy');
              deps.notify('ok', 'Copied ' + filename + ' to clipboard');
            }
          }
        });
        document.getElementById('yaml-viewer-flash-btn').addEventListener('click', function () {
          closeYamlViewerModal();
          if (typeof onOpenFlasherFn === 'function') {
            onOpenFlasherFn({ sensor: sensor, filename: filename, content: content });
          } else {
            openFlashModal({ sensor: sensor });
          }
        });
      } catch (err) {
        deps.notify('err', 'Could not load YAML: ' + (err && err.message ? err.message : 'error'));
      }
    }

    return {
      openSensorModal: openSensorModal,
      openParmsModal: openParmsModal,
      openDocsModal: openDocsModal,
      openSmsModal: openSmsModal,
      openAlertLogsModal: openAlertLogsModal,
      openAppLogsModal: openAppLogsModal,
      openSystemLogsModal: openSystemLogsModal,
      openWakeWaitModal: openWakeWaitModal,
      closeWakeWaitModal: closeWakeWaitModal,
      openDeviceWebModal: openDeviceWebModal,
      openCalibrateModal: openCalibrateModal,
      openYamlViewerModal: openYamlViewerModal,
      openFlashModal: openFlashModal,
      updateSmsCooldownsIfOpen: updateSmsCooldownsIfOpen,
    };
  }

  global.SoilModals = {
    createModalsController: createModalsController,
    escapeHtml: escapeHtml,
    formatClock: formatClock,
    formatLiveDateTime: formatLiveDateTime,
    formatCooldownRemaining: formatCooldownRemaining,
  };
})(window);
