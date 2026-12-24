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

  function buildChartModel(cfg) {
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
    seriesList.forEach(function (entry) {
      entry.points.forEach(function (p) {
        if (p.ts >= minTs && p.ts <= maxTs) {
          tsSet.add(p.ts);
        }
      });
    });
    var uniqueSortedTs = Array.from(tsSet).sort(function (a, b) {
      return a - b;
    });

    var isPct = cfg.isPct !== undefined ? !!cfg.isPct : cfg.metric === cfg.pctMetric;
    var yMin = cfg.yMin !== undefined ? cfg.yMin : isPct ? cfg.yMinPct : cfg.yMinVolt;
    var yMax = cfg.yMax !== undefined ? cfg.yMax : isPct ? cfg.yMaxPct : cfg.yMaxVolt;
    var yUnit = cfg.yUnit !== undefined ? cfg.yUnit : isPct ? '%' : 'V';
    var yDecimals = cfg.yDecimals !== undefined ? cfg.yDecimals : isPct ? 0 : 1;
    var width = 920;
    var height = cfg.height;
    var padL = cfg.padL !== undefined ? cfg.padL : 46;
    var padR = 16;
    var padT = 18;
    var padB = 34;
    var plotW = width - padL - padR;
    var plotH = height - padT - padB;

    var toX = function (ts) {
      return padL + ((ts - minTs) / tsSpan) * plotW;
    };
    var toY = function (val) {
      var clamped = Math.max(yMin, Math.min(yMax, val));
      return padT + plotH - ((clamped - yMin) / (yMax - yMin)) * plotH;
    };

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
      fieldKey: fieldKey,
      yMin: yMin,
      yMax: yMax,
      yTicks: cfg.yTicks || null,
      yUnit: yUnit,
      yDecimals: yDecimals,
      seriesList: seriesList,
      uniqueSortedTs: uniqueSortedTs,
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

  function createInteractiveChartController(opts) {
    var svg = document.getElementById(opts.svgId);
    var emptyEl = document.getElementById(opts.emptyId);
    var wrapEl = document.getElementById(opts.wrapId);
    var legendEl = document.getElementById(opts.legendId);
    var cursorEl = document.getElementById(opts.cursorId);
    var panLeftBtn = document.getElementById(opts.panLeftId);
    var zoomOutBtn = document.getElementById(opts.zoomOutId);
    var zoomLabelEl = document.getElementById(opts.zoomLabelId);
    var zoomInBtn = document.getElementById(opts.zoomInId);
    var panRightBtn = document.getElementById(opts.panRightId);
    var zoomResetBtn = document.getElementById(opts.zoomResetId);

    var dragState = null;
    var hoverIdx = null;
    var lastModel = null;
    var lastTimezone = undefined;
    var selectRectNode = null;
    var crosshairNode = null;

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

    function render(params) {
      var model = buildChartModel(params);
      lastModel = model;
      lastTimezone = params.timezone;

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
      while (svg.firstChild) {
        svg.removeChild(svg.firstChild);
      }

      // Clip path
      var defs = svgEl('defs');
      var clipPath = svgEl('clipPath', { id: opts.clipId });
      clipPath.appendChild(
        svgEl('rect', {
          x: model.padL,
          y: model.padT - 6,
          width: model.plotW,
          height: model.plotH + 12,
        })
      );
      defs.appendChild(clipPath);
      svg.appendChild(defs);

      // Threshold shaded bands (for % metrics or RSSI dBm bands)
      if (model.isPct && opts.lowBandTop != null && opts.highBandBottom != null) {
        var lowTop = model.toY(opts.lowBandTop);
        var lowBot = model.toY(0);
        svg.appendChild(
          svgEl('rect', {
            x: model.padL,
            y: lowTop,
            width: model.plotW,
            height: Math.max(0, lowBot - lowTop),
            fill: '#fef2f2',
          })
        );
        var highTop = model.toY(100);
        var highBot = model.toY(opts.highBandBottom);
        svg.appendChild(
          svgEl('rect', {
            x: model.padL,
            y: highTop,
            width: model.plotW,
            height: Math.max(0, highBot - highTop),
            fill: '#ecfeff',
          })
        );
      } else if (opts.rssiBands) {
        var weakTop = model.toY(-85);
        var weakBot = model.toY(model.yMin);
        svg.appendChild(
          svgEl('rect', {
            x: model.padL,
            y: weakTop,
            width: model.plotW,
            height: Math.max(0, weakBot - weakTop),
            fill: '#fef2f2',
          })
        );
        var goodTop = model.toY(model.yMax);
        var goodBot = model.toY(-67);
        svg.appendChild(
          svgEl('rect', {
            x: model.padL,
            y: goodTop,
            width: model.plotW,
            height: Math.max(0, goodBot - goodTop),
            fill: '#ecfdf5',
          })
        );
      } else if (opts.tempBands) {
        var freezeThresh = params.metric === 'temp_c' ? 0 : 32;
        var heatThresh = params.metric === 'temp_c' ? 35 : 95;
        var freezeTop = model.toY(freezeThresh);
        var freezeBot = model.toY(model.yMin);
        svg.appendChild(
          svgEl('rect', {
            x: model.padL,
            y: freezeTop,
            width: model.plotW,
            height: Math.max(0, freezeBot - freezeTop),
            fill: '#eff6ff',
          })
        );
        var heatTop = model.toY(model.yMax);
        var heatBot = model.toY(heatThresh);
        svg.appendChild(
          svgEl('rect', {
            x: model.padL,
            y: heatTop,
            width: model.plotW,
            height: Math.max(0, heatBot - heatTop),
            fill: '#fef2f2',
          })
        );
      }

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

      // Series paths + latest point markers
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
            'stroke-width': '2.25',
            'stroke-linecap': 'round',
            'stroke-linejoin': 'round',
            'stroke-dasharray': entry.style.dashArray || null,
          })
        );
        var lastPt = entry.points[entry.points.length - 1];
        if (lastPt && lastPt[model.fieldKey] !== null && lastPt[model.fieldKey] !== undefined) {
          clipGroup.appendChild(
            svgEl('circle', {
              cx: model.toX(lastPt.ts),
              cy: model.toY(lastPt[model.fieldKey]),
              r: '3',
              fill: entry.style.color,
              stroke: '#ffffff',
              'stroke-width': '1.2',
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
        stroke: '#64748b',
        'stroke-dasharray': '4 4',
        visibility: 'hidden',
      });
      svg.appendChild(crosshairNode);

      // X-axis labels (start / mid / end)
      var xLeft = svgEl('text', {
        x: model.padL,
        y: model.height - 8,
        class: 'svg-axis-label',
      });
      xLeft.textContent = formatClock(model.minTs, params.timezone, model.tsSpan <= 900);
      svg.appendChild(xLeft);

      var xMid = svgEl('text', {
        x: model.padL + model.plotW / 2,
        y: model.height - 8,
        'text-anchor': 'middle',
        class: 'svg-axis-label-mid',
      });
      xMid.textContent = formatClock((model.minTs + model.maxTs) / 2, params.timezone, model.tsSpan <= 900);
      svg.appendChild(xMid);

      var xRight = svgEl('text', {
        x: model.width - model.padR,
        y: model.height - 8,
        'text-anchor': 'end',
        class: 'svg-axis-label',
      });
      xRight.textContent = formatClock(model.maxTs, params.timezone, model.tsSpan <= 900);
      svg.appendChild(xRight);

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
