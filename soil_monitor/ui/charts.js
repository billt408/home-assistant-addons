(function (global) {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var MIN_ZOOM_SPAN_SECONDS = 60; // 1-minute granularity

  var SERIES_STYLES = [
    { color: '#0284c7', dashArray: null, label: 'Solid' },
    { color: '#ea580c', dashArray: '8 5', label: 'Dashed' },
    { color: '#16a34a', dashArray: '1.5 5', label: 'Dotted' },
    { color: '#9333ea', dashArray: '10 4 1.5 4', label: 'Dash-Dot' },
    { color: '#e11d48', dashArray: '4 4', label: 'Short Dash' },
    { color: '#ca8a04', dashArray: '10 3.5 1.5 3.5 1.5 3.5', label: 'Dash-Dot-Dot' },
    { color: '#0d9488', dashArray: '6 3 2 3', label: 'Med Dash-Dot' },
    { color: '#4f46e5', dashArray: '14 5', label: 'Wide Dash' },
  ];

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
    if (withSeconds) {
      opts.second = '2-digit';
    }
    try {
      if (timeZone) {
        return new Date(ts * 1000).toLocaleString(undefined, Object.assign({}, opts, { timeZone: timeZone }));
      }
      return new Date(ts * 1000).toLocaleString(undefined, opts);
    } catch (_err) {
      return new Date(ts * 1000).toLocaleString(undefined, opts);
    }
  }

  function clampZoomRange(startTs, endTs, outerMinTs, outerMaxTs) {
    var fullSpan = Math.max(MIN_ZOOM_SPAN_SECONDS, outerMaxTs - outerMinTs);
    var s = Math.min(startTs, endTs);
    var e = Math.max(startTs, endTs);
    var span = e - s;
    if (span >= fullSpan * 0.985) {
      return null;
    }
    if (span < MIN_ZOOM_SPAN_SECONDS) {
      var mid = (s + e) / 2;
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

  function formatZoomSpan(seconds) {
    if (seconds < 3600) {
      return Math.max(1, Math.round(seconds / 60)) + 'm';
    }
    if (seconds < 86400) {
      var h = seconds / 3600;
      return (Number.isInteger(h) ? h : h.toFixed(1)) + 'h';
    }
    var d = seconds / 86400;
    return (Number.isInteger(d) ? d : d.toFixed(1)) + 'd';
  }

  function formatWindowLabel(hours) {
    return hours < 48 ? hours + 'h' : Math.round(hours / 24) + 'd';
  }

  function sliceSeriesForWindow(points, minTs, maxTs) {
    if (!points || !points.length) return [];
    var startIdx = 0;
    while (startIdx < points.length && points[startIdx].ts < minTs) {
      startIdx++;
    }
    var keepFrom = Math.max(0, startIdx - 1);
    var endIdx = points.length - 1;
    while (endIdx >= keepFrom && points[endIdx].ts > maxTs) {
      endIdx--;
    }
    var keepTo = Math.min(points.length - 1, endIdx + 1);
    return points.slice(keepFrom, keepTo + 1);
  }

  function buildSeriesSwatchHtml(style) {
    var dashAttr = style.dashArray ? ' stroke-dasharray="' + escapeHtml(style.dashArray) + '"' : '';
    return (
      '<svg width="24" height="10" viewBox="0 0 24 10" style="flex-shrink:0" aria-hidden="true">' +
      '<line x1="1.5" y1="5" x2="22.5" y2="5" stroke="' +
      escapeHtml(style.color) +
      '" stroke-width="2.4" stroke-linecap="round"' +
      dashAttr +
      '></line></svg>'
    );
  }

  function computeAutoYBounds(seriesList, fieldKey, isPct, yUnit, fallbackMin, fallbackMax) {
    var vals = [];
    seriesList.forEach(function (entry) {
      entry.points.forEach(function (p) {
        var v = Number(p[fieldKey]);
        if (Number.isFinite(v)) vals.push(v);
      });
    });
    if (!vals.length) {
      return { yMin: fallbackMin, yMax: fallbackMax, yTicks: null };
    }
    var dataMin = Math.min.apply(null, vals);
    var dataMax = Math.max.apply(null, vals);
    var isVolt = String(yUnit || '').trim() === 'V';
    var rawSpan = dataMax - dataMin;

    var minPad = isVolt ? 0.12 : 2.5;
    var pad = Math.max(minPad, rawSpan * 0.18);
    var lo = dataMin - pad;
    var hi = dataMax + pad;

    if (rawSpan < 1e-6) {
      var half = isVolt ? 0.15 : 4;
      lo = dataMin - half;
      hi = dataMax + half;
    }
    if (isPct) {
      if (dataMin >= 0) lo = Math.max(0, lo);
      if (dataMax <= 100) hi = Math.min(100, hi);
      if (hi - lo < 4) {
        if (lo === 0) hi = Math.min(100, 8);
        else if (hi === 100) lo = Math.max(0, 92);
      }
    }

    var steps = isVolt
      ? [0.05, 0.1, 0.2, 0.25, 0.5, 1]
      : [0.5, 1, 2, 5, 10, 20, 25];
    var targetStep = Math.max(1e-4, (hi - lo) / 4);
    var step = steps[steps.length - 1];
    for (var i = 0; i < steps.length; i++) {
      if (steps[i] >= targetStep * 0.85) {
        step = steps[i];
        break;
      }
    }

    var niceMin = Math.floor(lo / step) * step;
    var niceMax = Math.ceil(hi / step) * step;
    if (isPct) {
      if (niceMin < 0 && dataMin >= 0) niceMin = 0;
      if (niceMax > 100 && dataMax <= 100) niceMax = 100;
    }
    if (niceMax <= niceMin) {
      niceMax = niceMin + step * 4;
    }

    // Keep at most ~7 ticks for clarity
    while ((niceMax - niceMin) / step > 6.5) {
      var idx = steps.indexOf(step);
      if (idx === -1 || idx >= steps.length - 1) break;
      step = steps[idx + 1];
      niceMin = Math.floor(lo / step) * step;
      niceMax = Math.ceil(hi / step) * step;
      if (isPct) {
        if (niceMin < 0 && dataMin >= 0) niceMin = 0;
        if (niceMax > 100 && dataMax <= 100) niceMax = 100;
      }
    }

    var ticks = [];
    for (var vTick = niceMin; vTick <= niceMax + step * 0.001; vTick += step) {
      ticks.push(Math.round(vTick * 1000) / 1000);
    }
    return {
      yMin: Math.round(niceMin * 1000) / 1000,
      yMax: Math.round(niceMax * 1000) / 1000,
      yTicks: ticks,
    };
  }

  function formatReadoutValue(val, yUnit, isPct, fieldKey) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return '--';
    var num = Number(val);
    var unit = String(yUnit || '');
    if (fieldKey === 'voltage' || fieldKey === 'battery_v' || unit.trim() === 'V') {
      return num.toFixed(fieldKey === 'battery_v' ? 2 : 3) + ' V';
    }
    if (fieldKey === 'rssi_dbm' || unit.indexOf('dBm') >= 0) {
      return Math.round(num) + ' dBm';
    }
    if (isPct || unit === '%') {
      return num.toFixed(1) + '%';
    }
    return num.toFixed(1) + unit;
  }

  function buildChartModel(cfg, measuredWidth) {
    var sensors = cfg.sensors || [];
    var hiddenNodes = cfg.hiddenNodes || {};
    var visibleSensors = sensors.filter(function (s) {
      if (hiddenNodes[s.device_id]) return false;
      if (
        cfg.skipNoSensor &&
        (s.sensor_mode === 'none' ||
          s.moisture_sensor_present === false ||
          s.last_level === 'no_sensor')
      ) {
        return false;
      }
      return true;
    });
    var outerMaxTs = cfg.sharedMaxTs;
    var outerMinTs = outerMaxTs - cfg.hours * 3600;
    var activeRange = cfg.zoomRange
      ? clampZoomRange(cfg.zoomRange.startTs, cfg.zoomRange.endTs, outerMinTs, outerMaxTs)
      : null;
    var minTs = activeRange ? activeRange.startTs : outerMinTs;
    var maxTs = activeRange ? activeRange.endTs : outerMaxTs;
    var tsSpan = Math.max(MIN_ZOOM_SPAN_SECONDS, maxTs - minTs);
    var fieldKey = cfg.fieldKey || (cfg.metric === cfg.pctMetric ? cfg.pctField : cfg.voltField);

    var rawSeriesList = visibleSensors
      .map(function (s) {
        var pts = (cfg.historyByDevice[s.device_id] || []).filter(function (p) {
          if (!p || p[fieldKey] === null || p[fieldKey] === undefined) return false;
          if (cfg.skipNoSensor) {
            var pl = String(p.level || '').toLowerCase();
            if (pl === 'no_sensor' || pl === 'fault' || pl === 'no moisture sensor') {
              return false;
            }
          }
          return true;
        });
        return {
          sensor: s,
          style: cfg.sensorStyleMap[s.device_id] || SERIES_STYLES[0],
          points: pts,
        };
      })
      .filter(function (entry) {
        return entry.points.length > 0;
      });

    var seriesList = rawSeriesList
      .map(function (entry) {
        return {
          sensor: entry.sensor,
          style: entry.style,
          points: sliceSeriesForWindow(entry.points, minTs, maxTs),
        };
      })
      .filter(function (entry) {
        return entry.points.length > 0;
      });

    var tsSet = new Set();
    var windowVals = [];
    seriesList.forEach(function (entry) {
      entry.points.forEach(function (p) {
        if (p.ts >= minTs && p.ts <= maxTs) {
          tsSet.add(p.ts);
          var num = Number(p[fieldKey]);
          if (Number.isFinite(num)) windowVals.push(num);
        }
      });
    });
    var uniqueSortedTs = Array.from(tsSet).sort(function (a, b) {
      return a - b;
    });

    var isPct = cfg.isPct !== undefined ? !!cfg.isPct : cfg.metric === cfg.pctMetric;
    var baseYMin = cfg.yMin !== undefined ? cfg.yMin : isPct ? cfg.yMinPct : cfg.yMinVolt;
    var baseYMax = cfg.yMax !== undefined ? cfg.yMax : isPct ? cfg.yMaxPct : cfg.yMaxVolt;
    var yUnit = cfg.yUnit !== undefined ? cfg.yUnit : isPct ? '%' : 'V';
    var yDecimals = cfg.yDecimals !== undefined ? cfg.yDecimals : isPct ? 0 : 1;

    var yMin = baseYMin;
    var yMax = baseYMax;
    var yTicks = cfg.yTicks || null;

    if (cfg.yAutoScale) {
      var autoBounds = computeAutoYBounds(seriesList, fieldKey, isPct, yUnit, baseYMin, baseYMax);
      yMin = autoBounds.yMin;
      yMax = autoBounds.yMax;
      yTicks = autoBounds.yTicks;
    }

    var ySpan = Math.max(1e-6, yMax - yMin);
    if (yUnit.trim() === 'V' && ySpan < 1.0 && yDecimals < 2) {
      yDecimals = 2;
    } else if (yUnit === '%' && ySpan <= 12 && yTicks && yTicks.some(function (t) { return !Number.isInteger(t); })) {
      yDecimals = 1;
    }

    var width = Math.max(760, Math.round(measuredWidth || 1240));
    var height = cfg.height;
    var padL = cfg.padL !== undefined ? cfg.padL : 56;
    var padR = 24;
    var padT = 22;
    var padB = 38;
    var plotW = width - padL - padR;
    var plotH = height - padT - padB;

    var toX = function (ts) {
      return padL + ((ts - minTs) / tsSpan) * plotW;
    };
    var toY = function (val) {
      var clamped = Math.max(yMin, Math.min(yMax, val));
      return padT + plotH - ((clamped - yMin) / ySpan) * plotH;
    };

    var stats = null;
    if (windowVals.length) {
      var sum = 0;
      var vMin = Infinity;
      var vMax = -Infinity;
      for (var vi = 0; vi < windowVals.length; vi++) {
        var v = windowVals[vi];
        sum += v;
        if (v < vMin) vMin = v;
        if (v > vMax) vMax = v;
      }
      stats = {
        count: windowVals.length,
        min: vMin,
        avg: sum / windowVals.length,
        max: vMax,
      };
    }

    return {
      width: width,
      height: height,
      padL: padL,
      padR: padR,
      padT: padT,
      padB: padB,
      plotW: plotW,
      plotH: plotH,
      outerMinTs: outerMinTs,
      outerMaxTs: outerMaxTs,
      minTs: minTs,
      maxTs: maxTs,
      tsSpan: tsSpan,
      isZoomed: activeRange !== null,
      hasData: rawSeriesList.length > 0,
      isPct: isPct,
      yAutoScale: !!cfg.yAutoScale,
      fieldKey: fieldKey,
      yMin: yMin,
      yMax: yMax,
      yTicks: yTicks,
      yUnit: yUnit,
      yDecimals: yDecimals,
      seriesList: seriesList,
      uniqueSortedTs: uniqueSortedTs,
      stats: stats,
      toX: toX,
      toY: toY,
    };
  }

  function svgEl(tag, attrs) {
    var el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (attrs[k] !== null && attrs[k] !== undefined) {
          el.setAttribute(k, String(attrs[k]));
        }
      });
    }
    return el;
  }

  function findNearestPointAtTs(points, targetTs, maxDiffSec) {
    if (!points || !points.length) return null;
    var best = null;
    var bestDiff = Infinity;
    for (var i = 0; i < points.length; i++) {
      var d = Math.abs(points[i].ts - targetTs);
      if (d < bestDiff) {
        bestDiff = d;
        best = points[i];
      }
    }
    if (best && maxDiffSec != null && bestDiff > maxDiffSec) return null;
    return best;
  }

  function createInteractiveChartController(opts) {
    var svg = document.getElementById(opts.svgId);
    var emptyEl = document.getElementById(opts.emptyId);
    var wrapEl = document.getElementById(opts.wrapId);
    var legendEl = document.getElementById(opts.legendId);
    var cursorEl = document.getElementById(opts.cursorId);
    var statsEl = opts.statsId ? document.getElementById(opts.statsId) : null;
    var panLeftBtn = document.getElementById(opts.panLeftId);
    var zoomOutBtn = document.getElementById(opts.zoomOutId);
    var zoomLabelEl = document.getElementById(opts.zoomLabelId);
    var zoomInBtn = document.getElementById(opts.zoomInId);
    var panRightBtn = document.getElementById(opts.panRightId);
    var zoomResetBtn = document.getElementById(opts.zoomResetId);

    var dragState = null;
    var hoverIdx = null;
    var lastModel = null;
    var lastParams = null;
    var lastTimezone = undefined;
    var lastRenderedWidth = 0;
    var resizeRafId = null;
    var selectRectNode = null;
    var crosshairNode = null;
    var hoverGroupNode = null;

    function measurePlotContainerWidth() {
      var candidates = [
        wrapEl && wrapEl.clientWidth,
        svg && svg.parentElement && svg.parentElement.clientWidth,
        svg && svg.clientWidth,
      ];
      for (var i = 0; i < candidates.length; i++) {
        if (candidates[i] && candidates[i] >= 320) {
          return Math.round(candidates[i]);
        }
      }
      return 1240;
    }

    function updateCursorClass() {
      svg.classList.remove('cursor-grabbing', 'cursor-grab', 'cursor-crosshair');
      if (dragState && dragState.mode === 'pan') {
        svg.classList.add('cursor-grabbing');
      } else if (lastModel && lastModel.isZoomed) {
        svg.classList.add('cursor-grab');
      } else {
        svg.classList.add('cursor-crosshair');
      }
    }

    function clearNodeChildren(node) {
      while (node && node.firstChild) {
        node.removeChild(node.firstChild);
      }
    }

    function updateOverlayElements() {
      if (!lastModel) return;
      if (selectRectNode) {
        if (dragState && dragState.mode === 'select') {
          var x1 = lastModel.toX(Math.min(dragState.anchorTs, dragState.currentTs));
          var x2 = lastModel.toX(Math.max(dragState.anchorTs, dragState.currentTs));
          selectRectNode.setAttribute('x', x1.toFixed(1));
          selectRectNode.setAttribute('width', Math.max(2, x2 - x1).toFixed(1));
          selectRectNode.setAttribute('visibility', 'visible');
        } else {
          selectRectNode.setAttribute('visibility', 'hidden');
        }
      }

      var hoverTs =
        hoverIdx !== null && lastModel.uniqueSortedTs[hoverIdx] !== undefined
          ? lastModel.uniqueSortedTs[hoverIdx]
          : null;

      if (crosshairNode) {
        if (hoverTs !== null && !dragState) {
          var cx = lastModel.toX(hoverTs).toFixed(1);
          crosshairNode.setAttribute('x1', cx);
          crosshairNode.setAttribute('x2', cx);
          crosshairNode.setAttribute('visibility', 'visible');
        } else {
          crosshairNode.setAttribute('visibility', 'hidden');
        }
      }

      if (hoverGroupNode) {
        clearNodeChildren(hoverGroupNode);
        if (hoverTs !== null && !dragState && lastModel.seriesList.length > 0) {
          var maxGap = Math.max(900, Math.round(lastModel.tsSpan * 0.15));
          var items = [];
          lastModel.seriesList.forEach(function (entry) {
            var pt = findNearestPointAtTs(entry.points, hoverTs, maxGap);
            if (!pt || pt[lastModel.fieldKey] === null || pt[lastModel.fieldKey] === undefined) return;
            var px = lastModel.toX(pt.ts);
            var py = lastModel.toY(pt[lastModel.fieldKey]);
            hoverGroupNode.appendChild(
              svgEl('circle', {
                cx: px.toFixed(1),
                cy: py.toFixed(1),
                r: '4.5',
                fill: entry.style.color,
                stroke: '#ffffff',
                'stroke-width': '2',
              })
            );
            items.push({
              name: entry.sensor.friendly_name || entry.sensor.device_id,
              color: entry.style.color,
              valStr: formatReadoutValue(pt[lastModel.fieldKey], lastModel.yUnit, lastModel.isPct, lastModel.fieldKey),
              py: py,
            });
          });

          if (items.length > 0) {
            var tsHeader = formatClock(hoverTs, lastTimezone, lastModel.tsSpan <= 3600);
            var lineH = 17;
            var headerH = 22;
            var padBox = 10;
            var longestRowChars = Math.max(
              tsHeader.length,
              items.reduce(function (m, it) {
                return Math.max(m, (it.name + ': ' + it.valStr).length + 3);
              }, 0)
            );
            var boxW = Math.min(280, Math.max(176, longestRowChars * 6.8 + padBox * 2));
            var boxH = padBox * 2 + headerH + items.length * lineH;
            var cursorX = lastModel.toX(hoverTs);
            var placeLeft = cursorX + 14 + boxW > lastModel.width - lastModel.padR;
            var boxX = placeLeft
              ? Math.max(lastModel.padL + 4, cursorX - 12 - boxW)
              : Math.min(lastModel.width - lastModel.padR - boxW - 4, cursorX + 12);
            var avgY =
              items.reduce(function (sum, it) {
                return sum + it.py;
              }, 0) / items.length;
            var boxY = Math.max(
              lastModel.padT + 4,
              Math.min(lastModel.padT + lastModel.plotH - boxH - 4, avgY - boxH / 2)
            );

            hoverGroupNode.appendChild(
              svgEl('rect', {
                x: boxX.toFixed(1),
                y: boxY.toFixed(1),
                width: boxW.toFixed(1),
                height: boxH.toFixed(1),
                rx: '6',
                fill: '#0f172a',
                'fill-opacity': '0.94',
                stroke: '#334155',
                'stroke-width': '1',
              })
            );

            var hdrTxt = svgEl('text', {
              x: (boxX + padBox).toFixed(1),
              y: (boxY + padBox + 12).toFixed(1),
              fill: '#94a3b8',
              'font-size': '10.5',
              'font-family': 'var(--font-mono)',
            });
            hdrTxt.textContent = tsHeader;
            hoverGroupNode.appendChild(hdrTxt);

            hoverGroupNode.appendChild(
              svgEl('line', {
                x1: (boxX + padBox).toFixed(1),
                x2: (boxX + boxW - padBox).toFixed(1),
                y1: (boxY + padBox + 17).toFixed(1),
                y2: (boxY + padBox + 17).toFixed(1),
                stroke: '#334155',
                'stroke-width': '1',
              })
            );

            items.forEach(function (it, idx) {
              var rowY = boxY + padBox + headerH + idx * lineH + 11;
              hoverGroupNode.appendChild(
                svgEl('circle', {
                  cx: (boxX + padBox + 4).toFixed(1),
                  cy: (rowY - 3.5).toFixed(1),
                  r: '3.5',
                  fill: it.color,
                })
              );
              var nameTxt = svgEl('text', {
                x: (boxX + padBox + 13).toFixed(1),
                y: rowY.toFixed(1),
                fill: '#e2e8f0',
                'font-size': '11',
                'font-family': 'var(--font-sans)',
              });
              var truncatedName = it.name.length > 18 ? it.name.slice(0, 17) + '…' : it.name;
              nameTxt.textContent = truncatedName;
              hoverGroupNode.appendChild(nameTxt);

              var valTxt = svgEl('text', {
                x: (boxX + boxW - padBox).toFixed(1),
                y: rowY.toFixed(1),
                'text-anchor': 'end',
                fill: '#ffffff',
                'font-size': '11',
                'font-weight': '600',
                'font-family': 'var(--font-mono)',
              });
              valTxt.textContent = it.valStr;
              hoverGroupNode.appendChild(valTxt);
            });
          }
        }
      }

      if (cursorEl) {
        if (hoverTs !== null) {
          cursorEl.textContent = 'Cursor: ' + formatClock(hoverTs, lastTimezone, lastModel.tsSpan <= 3600);
          cursorEl.classList.remove('hidden');
        } else {
          cursorEl.classList.add('hidden');
          cursorEl.textContent = '';
        }
      }
    }

    function zoomByFactor(factor, anchorFrac) {
      if (!lastModel) return;
      var frac = Math.max(0, Math.min(1, anchorFrac == null ? 0.5 : anchorFrac));
      var anchorTs = lastModel.minTs + frac * lastModel.tsSpan;
      var nextSpan = Math.max(
        MIN_ZOOM_SPAN_SECONDS,
        Math.min(lastModel.outerMaxTs - lastModel.outerMinTs, lastModel.tsSpan * factor)
      );
      var nextStart = anchorTs - frac * nextSpan;
      var nextEnd = nextStart + nextSpan;
      opts.onZoomChange(clampZoomRange(nextStart, nextEnd, lastModel.outerMinTs, lastModel.outerMaxTs), true);
    }

    function panByFraction(fraction) {
      if (!lastModel) return;
      var delta = Math.round(lastModel.tsSpan * fraction);
      opts.onZoomChange(
        clampZoomRange(lastModel.minTs + delta, lastModel.maxTs + delta, lastModel.outerMinTs, lastModel.outerMaxTs),
        true
      );
    }

    if (panLeftBtn) {
      panLeftBtn.addEventListener('click', function () {
        panByFraction(-0.35);
      });
    }
    if (zoomOutBtn) {
      zoomOutBtn.addEventListener('click', function () {
        zoomByFactor(1.5, 0.5);
      });
    }
    if (zoomInBtn) {
      zoomInBtn.addEventListener('click', function () {
        zoomByFactor(0.6, 0.75);
      });
    }
    if (panRightBtn) {
      panRightBtn.addEventListener('click', function () {
        panByFraction(0.35);
      });
    }
    if (zoomResetBtn) {
      zoomResetBtn.addEventListener('click', function () {
        opts.onZoomChange(null, true);
      });
    }

    svg.addEventListener('dblclick', function () {
      opts.onZoomChange(null, true);
    });

    svg.addEventListener('mousedown', function (e) {
      if (e.button !== 0 || !lastModel) return;
      var rect = svg.getBoundingClientRect();
      var relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * lastModel.width;
      var clampedX = Math.max(lastModel.padL, Math.min(lastModel.padL + lastModel.plotW, relX));
      var ts = lastModel.minTs + ((clampedX - lastModel.padL) / lastModel.plotW) * lastModel.tsSpan;
      var mode = e.shiftKey || !lastModel.isZoomed ? 'select' : 'pan';
      dragState = {
        mode: mode,
        anchorClientX: e.clientX,
        anchorTs: ts,
        currentTs: ts,
        origStart: lastModel.minTs,
        origEnd: lastModel.maxTs,
      };
      updateCursorClass();
      updateOverlayElements();
    });

    svg.addEventListener('mouseleave', function () {
      hoverIdx = null;
      dragState = null;
      updateCursorClass();
      updateOverlayElements();
    });

    svg.addEventListener('mouseup', function () {
      if (dragState && dragState.mode === 'select' && lastModel) {
        var diff = Math.abs(dragState.currentTs - dragState.anchorTs);
        if (diff >= 10) {
          var next = clampZoomRange(dragState.anchorTs, dragState.currentTs, lastModel.outerMinTs, lastModel.outerMaxTs);
          dragState = null;
          opts.onZoomChange(next, true);
          updateCursorClass();
          return;
        }
      }
      dragState = null;
      updateCursorClass();
      updateOverlayElements();
    });

    svg.addEventListener('mousemove', function (e) {
      if (!lastModel) return;
      var rect = svg.getBoundingClientRect();
      var relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * lastModel.width;

      if (dragState) {
        if (dragState.mode === 'select') {
          var clampedX = Math.max(lastModel.padL, Math.min(lastModel.padL + lastModel.plotW, relX));
          dragState.currentTs =
            lastModel.minTs + ((clampedX - lastModel.padL) / lastModel.plotW) * lastModel.tsSpan;
          updateOverlayElements();
        } else {
          var plotScreenW = (lastModel.plotW / lastModel.width) * Math.max(1, rect.width);
          var deltaPx = e.clientX - dragState.anchorClientX;
          var deltaTs = (deltaPx / Math.max(1, plotScreenW)) * (dragState.origEnd - dragState.origStart);
          var nextRange = clampZoomRange(
            dragState.origStart - deltaTs,
            dragState.origEnd - deltaTs,
            lastModel.outerMinTs,
            lastModel.outerMaxTs
          );
          opts.onZoomChange(nextRange, false);
        }
        return;
      }

      if (!lastModel.uniqueSortedTs.length) return;
      var targetTs = lastModel.minTs + ((relX - lastModel.padL) / lastModel.plotW) * lastModel.tsSpan;
      var bestIdx = 0;
      var bestDiff = Infinity;
      for (var i = 0; i < lastModel.uniqueSortedTs.length; i++) {
        var d = Math.abs(lastModel.uniqueSortedTs[i] - targetTs);
        if (d < bestDiff) {
          bestDiff = d;
          bestIdx = i;
        }
      }
      hoverIdx = bestIdx;
      updateOverlayElements();
    });

    svg.addEventListener(
      'wheel',
      function (e) {
        if (!lastModel || Math.abs(e.deltaY) < 0.5) return;
        e.preventDefault();
        var rect = svg.getBoundingClientRect();
        var svgX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * lastModel.width;
        var frac = Math.max(0, Math.min(1, (svgX - lastModel.padL) / lastModel.plotW));
        var factor = e.deltaY < 0 ? 0.72 : 1.38;
        zoomByFactor(factor, frac);
      },
      { passive: false }
    );

    function drawThresholdLine(yVal, labelText, strokeColor, textColor) {
      if (!lastModel || yVal <= lastModel.yMin || yVal >= lastModel.yMax) return;
      var y = lastModel.toY(yVal);
      svg.appendChild(
        svgEl('line', {
          x1: lastModel.padL,
          x2: lastModel.width - lastModel.padR,
          y1: y,
          y2: y,
          stroke: strokeColor,
          'stroke-width': '1',
          'stroke-dasharray': '5 4',
          'stroke-opacity': '0.65',
        })
      );
      if (labelText) {
        var lbl = svgEl('text', {
          x: lastModel.width - lastModel.padR - 4,
          y: y - 4,
          'text-anchor': 'end',
          fill: textColor,
          'font-size': '10',
          'font-family': 'var(--font-mono)',
        });
        lbl.textContent = labelText;
        svg.appendChild(lbl);
      }
    }

    function render(params) {
      lastParams = params;
      var measuredW = measurePlotContainerWidth();
      var model = buildChartModel(params, measuredW);
      lastModel = model;
      lastTimezone = params.timezone;
      lastRenderedWidth = model.width;

      if (panLeftBtn) panLeftBtn.disabled = !model.isZoomed || model.minTs <= model.outerMinTs + 1;
      if (zoomOutBtn) zoomOutBtn.disabled = !model.isZoomed;
      if (zoomInBtn) zoomInBtn.disabled = model.tsSpan <= MIN_ZOOM_SPAN_SECONDS + 1;
      if (panRightBtn) panRightBtn.disabled = !model.isZoomed || model.maxTs >= model.outerMaxTs - 1;
      if (zoomLabelEl) {
        zoomLabelEl.textContent = model.isZoomed
          ? 'Zoom ' + formatZoomSpan(model.tsSpan)
          : formatWindowLabel(params.hours);
      }
      if (zoomResetBtn) {
        zoomResetBtn.classList.toggle('hidden', !model.isZoomed);
      }

      if (statsEl) {
        if (model.stats) {
          statsEl.textContent =
            model.stats.count +
            ' samples · Min ' +
            formatReadoutValue(model.stats.min, model.yUnit, model.isPct, model.fieldKey) +
            ' · Avg ' +
            formatReadoutValue(model.stats.avg, model.yUnit, model.isPct, model.fieldKey) +
            ' · Max ' +
            formatReadoutValue(model.stats.max, model.yUnit, model.isPct, model.fieldKey);
          statsEl.classList.remove('hidden');
        } else {
          statsEl.textContent = '';
          statsEl.classList.add('hidden');
        }
      }

      if (!model.hasData && !model.isZoomed) {
        emptyEl.classList.remove('hidden');
        wrapEl.classList.add('hidden');
        return;
      }

      emptyEl.classList.add('hidden');
      wrapEl.classList.remove('hidden');

      svg.setAttribute('viewBox', '0 0 ' + model.width + ' ' + model.height);
      updateCursorClass();

      // Clear previous SVG children cleanly
      clearNodeChildren(svg);

      // Clip path
      var defs = svgEl('defs');
      var clipPath = svgEl('clipPath', { id: opts.clipId });
      clipPath.appendChild(
        svgEl('rect', {
          x: model.padL,
          y: model.padT - 8,
          width: model.plotW,
          height: model.plotH + 16,
        })
      );
      defs.appendChild(clipPath);
      svg.appendChild(defs);

      // Threshold shaded bands (for % metrics, RSSI dBm, or Temperature)
      if (model.isPct && opts.lowBandTop != null && opts.highBandBottom != null) {
        var lowTop = model.toY(opts.lowBandTop);
        var lowBot = model.toY(model.yMin);
        if (lowBot > lowTop) {
          svg.appendChild(
            svgEl('rect', {
              x: model.padL,
              y: lowTop,
              width: model.plotW,
              height: lowBot - lowTop,
              fill: '#fef2f2',
            })
          );
        }
        var highTop = model.toY(model.yMax);
        var highBot = model.toY(opts.highBandBottom);
        if (highBot > highTop) {
          svg.appendChild(
            svgEl('rect', {
              x: model.padL,
              y: highTop,
              width: model.plotW,
              height: highBot - highTop,
              fill: '#ecfeff',
            })
          );
        }
        drawThresholdLine(
          opts.lowBandTop,
          opts.showBatteryBadge ? 'Low <= ' + opts.lowBandTop + '%' : 'Dry alert <= ' + opts.lowBandTop + '%',
          '#fda4af',
          '#be123c'
        );
        drawThresholdLine(
          opts.highBandBottom,
          opts.showBatteryBadge ? 'High >= ' + opts.highBandBottom + '%' : 'Wet >= ' + opts.highBandBottom + '%',
          '#67e8f9',
          '#0e7490'
        );
      } else if (opts.rssiBands) {
        var weakTop = model.toY(-85);
        var weakBot = model.toY(model.yMin);
        if (weakBot > weakTop) {
          svg.appendChild(
            svgEl('rect', {
              x: model.padL,
              y: weakTop,
              width: model.plotW,
              height: weakBot - weakTop,
              fill: '#fef2f2',
            })
          );
        }
        var goodTop = model.toY(model.yMax);
        var goodBot = model.toY(-67);
        if (goodBot > goodTop) {
          svg.appendChild(
            svgEl('rect', {
              x: model.padL,
              y: goodTop,
              width: model.plotW,
              height: goodBot - goodTop,
              fill: '#ecfdf5',
            })
          );
        }
        drawThresholdLine(-67, 'VGood >= -67 dBm', '#6ee7b7', '#047857');
        drawThresholdLine(-85, 'Weak <= -85 dBm', '#fda4af', '#be123c');
      } else if (opts.tempBands) {
        var freezeThresh = params.metric === 'temp_c' ? 0 : 32;
        var heatThresh = params.metric === 'temp_c' ? 35 : 95;
        var freezeTop = model.toY(freezeThresh);
        var freezeBot = model.toY(model.yMin);
        if (freezeBot > freezeTop) {
          svg.appendChild(
            svgEl('rect', {
              x: model.padL,
              y: freezeTop,
              width: model.plotW,
              height: freezeBot - freezeTop,
              fill: '#eff6ff',
            })
          );
        }
        var heatTop = model.toY(model.yMax);
        var heatBot = model.toY(heatThresh);
        if (heatBot > heatTop) {
          svg.appendChild(
            svgEl('rect', {
              x: model.padL,
              y: heatTop,
              width: model.plotW,
              height: heatBot - heatTop,
              fill: '#fef2f2',
            })
          );
        }
        drawThresholdLine(freezeThresh, 'Freeze <= ' + freezeThresh + (params.metric === 'temp_c' ? '°C' : '°F'), '#93c5fd', '#1d4ed8');
        drawThresholdLine(heatThresh, 'Heat >= ' + heatThresh + (params.metric === 'temp_c' ? '°C' : '°F'), '#fda4af', '#be123c');
      }

      // Vertical time gridlines (25%, 50%, 75%)
      [0.25, 0.5, 0.75].forEach(function (frac) {
        var vx = model.padL + frac * model.plotW;
        svg.appendChild(
          svgEl('line', {
            x1: vx,
            x2: vx,
            y1: model.padT,
            y2: model.height - model.padB,
            stroke: '#f1f5f9',
            'stroke-dasharray': '3 3',
          })
        );
      });

      // Horizontal gridlines & Y-axis labels
      var tickVals = model.yTicks
        ? model.yTicks
        : [0, 0.25, 0.5, 0.75, 1].map(function (frac) {
            return model.yMin + frac * (model.yMax - model.yMin);
          });
      tickVals.forEach(function (val) {
        var y = model.toY(val);
        svg.appendChild(
          svgEl('line', {
            x1: model.padL,
            x2: model.width - model.padR,
            y1: y,
            y2: y,
            stroke: '#e2e8f0',
            'stroke-dasharray': '3 3',
          })
        );
        var txt = svgEl('text', {
          x: model.padL - 8,
          y: y + 4,
          'text-anchor': 'end',
          class: 'svg-axis-label',
        });
        txt.textContent =
          (model.yDecimals === 0 ? Math.round(val) : val.toFixed(model.yDecimals)) + model.yUnit;
        svg.appendChild(txt);
      });

      // Outer plot frame baseline for visual grounding
      svg.appendChild(
        svgEl('line', {
          x1: model.padL,
          x2: model.width - model.padR,
          y1: model.height - model.padB,
          y2: model.height - model.padB,
          stroke: '#cbd5e1',
          'stroke-width': '1',
        })
      );

      // Series paths + sample markers
      var clipGroup = svgEl('g', { 'clip-path': 'url(#' + opts.clipId + ')' });
      model.seriesList.forEach(function (entry) {
        var pathParts = [];
        for (var i = 0; i < entry.points.length; i++) {
          var p = entry.points[i];
          var val = p[model.fieldKey];
          pathParts.push(
            (i === 0 ? 'M ' : 'L ') + model.toX(p.ts).toFixed(1) + ' ' + model.toY(val).toFixed(1)
          );
        }
        clipGroup.appendChild(
          svgEl('path', {
            d: pathParts.join(' '),
            fill: 'none',
            stroke: entry.style.color,
            'stroke-width': '2.4',
            'stroke-linecap': 'round',
            'stroke-linejoin': 'round',
            'stroke-dasharray': entry.style.dashArray || null,
          })
        );

        // Show visible telemetry sample points when series is reasonably sparse
        if (entry.points.length <= 90) {
          for (var j = 0; j < entry.points.length - 1; j++) {
            var sp = entry.points[j];
            if (sp[model.fieldKey] === null || sp[model.fieldKey] === undefined) continue;
            clipGroup.appendChild(
              svgEl('circle', {
                cx: model.toX(sp.ts).toFixed(1),
                cy: model.toY(sp[model.fieldKey]).toFixed(1),
                r: '2.4',
                fill: '#ffffff',
                stroke: entry.style.color,
                'stroke-width': '1.6',
              })
            );
          }
        }

        var lastPt = entry.points[entry.points.length - 1];
        if (lastPt && lastPt[model.fieldKey] !== null && lastPt[model.fieldKey] !== undefined) {
          clipGroup.appendChild(
            svgEl('circle', {
              cx: model.toX(lastPt.ts),
              cy: model.toY(lastPt[model.fieldKey]),
              r: '3.6',
              fill: entry.style.color,
              stroke: '#ffffff',
              'stroke-width': '1.5',
            })
          );
        }
      });
      svg.appendChild(clipGroup);

      // Drag selection rectangle (toggled without full redraw)
      selectRectNode = svgEl('rect', {
        x: model.padL,
        y: model.padT,
        width: 2,
        height: model.plotH,
        fill: '#0891b2',
        'fill-opacity': '0.14',
        stroke: '#0891b2',
        'stroke-width': '1',
        'stroke-dasharray': '3 3',
        visibility: 'hidden',
      });
      svg.appendChild(selectRectNode);

      // Hover vertical crosshair
      crosshairNode = svgEl('line', {
        x1: model.padL,
        x2: model.padL,
        y1: model.padT,
        y2: model.height - model.padB,
        stroke: '#475569',
        'stroke-width': '1.2',
        'stroke-dasharray': '4 4',
        visibility: 'hidden',
      });
      svg.appendChild(crosshairNode);

      // Interactive hover point rings + SVG tooltip box
      hoverGroupNode = svgEl('g');
      svg.appendChild(hoverGroupNode);

      // X-axis labels (5 evenly distributed timestamps across width)
      var withSec = model.tsSpan <= 900;
      var xStops = [
        { frac: 0, anchor: 'start', cls: 'svg-axis-label' },
        { frac: 0.25, anchor: 'middle', cls: 'svg-axis-label-mid' },
        { frac: 0.5, anchor: 'middle', cls: 'svg-axis-label' },
        { frac: 0.75, anchor: 'middle', cls: 'svg-axis-label-mid' },
        { frac: 1, anchor: 'end', cls: 'svg-axis-label' },
      ];
      xStops.forEach(function (st) {
        var tsVal = model.minTs + st.frac * model.tsSpan;
        var lblEl = svgEl('text', {
          x: (model.padL + st.frac * model.plotW).toFixed(1),
          y: model.height - 10,
          'text-anchor': st.anchor,
          class: st.cls,
        });
        lblEl.textContent = formatClock(tsVal, params.timezone, withSec);
        svg.appendChild(lblEl);
      });

      updateOverlayElements();

      // Interactive Legend
      if (legendEl) {
        var sensors = params.sensors || [];
        var html = sensors
          .map(function (s, idx) {
            var isHidden = !!(params.hiddenNodes && params.hiddenNodes[s.device_id]);
            var style = params.sensorStyleMap[s.device_id] || SERIES_STYLES[idx % SERIES_STYLES.length];
            var extraBat = opts.showBatteryBadge
              ? '<span class="font-mono text-slate-500">' +
                (s.last_battery_pct !== null && s.last_battery_pct !== undefined
                  ? s.last_battery_pct.toFixed(0) + '%'
                  : '--') +
                '</span>'
              : opts.showRssiBadge
              ? '<span class="font-mono text-slate-500">' +
                (s.last_rssi_dbm !== null && s.last_rssi_dbm !== undefined
                  ? s.last_rssi_dbm + ' dBm'
                  : '--') +
                '</span>'
              : opts.showTempBadge
              ? (function () {
                  var isC = params.metric === 'temp_c';
                  var tv = isC ? s.last_temp_c : s.last_temp_f;
                  return (
                    '<span class="font-mono text-slate-500">' +
                    (tv !== null && tv !== undefined
                      ? Number(tv).toFixed(1) + (isC ? '°C' : '°F')
                      : '--') +
                    '</span>'
                  );
                })()
              : '';
            var noSensorTag =
              !opts.showBatteryBadge &&
              !opts.showRssiBadge &&
              !opts.showTempBadge &&
              (s.sensor_mode === 'none' ||
                s.moisture_sensor_present === false ||
                s.last_level === 'no_sensor')
                ? '<span class="legend-tag-nosensor" title="' +
                  escapeHtml(s.diag_reason || 'No physical moisture probe detected') +
                  '">No sensor</span>'
                : '';
            return (
              '<button type="button" data-device-id="' +
              escapeHtml(s.device_id) +
              '" class="legend-btn' +
              (isHidden ? ' is-hidden' : '') +
              '">' +
              buildSeriesSwatchHtml(style) +
              '<span class="font-medium text-slate-800">' +
              escapeHtml(s.friendly_name) +
              '</span>' +
              extraBat +
              noSensorTag +
              '</button>'
            );
          })
          .join('');
        legendEl.innerHTML = html;
        var btns = legendEl.querySelectorAll('button[data-device-id]');
        btns.forEach(function (btn) {
          btn.addEventListener('click', function () {
            opts.onToggleNode(btn.getAttribute('data-device-id'));
          });
        });
      }
    }

    function scheduleResizeRedraw() {
      if (!lastParams) return;
      if (resizeRafId) global.cancelAnimationFrame(resizeRafId);
      resizeRafId = global.requestAnimationFrame(function () {
        resizeRafId = null;
        if (!lastParams) return;
        var nextW = measurePlotContainerWidth();
        if (Math.abs(nextW - lastRenderedWidth) >= 8) {
          render(lastParams);
        }
      });
    }

    if (typeof global.ResizeObserver === 'function' && (wrapEl || (svg && svg.parentElement))) {
      var ro = new global.ResizeObserver(scheduleResizeRedraw);
      ro.observe(wrapEl || svg.parentElement);
    } else {
      global.addEventListener('resize', scheduleResizeRedraw);
    }

    return {
      render: render,
    };
  }

  global.SoilCharts = {
    SERIES_STYLES: SERIES_STYLES,
    MIN_ZOOM_SPAN_SECONDS: MIN_ZOOM_SPAN_SECONDS,
    clampZoomRange: clampZoomRange,
    formatZoomSpan: formatZoomSpan,
    formatClock: formatClock,
    buildSeriesSwatchHtml: buildSeriesSwatchHtml,
    createInteractiveChartController: createInteractiveChartController,
  };
})(window);
