/**
 * TerraDrift v2.0 — Study Area Map Renderer
 * Publication-grade locator inset maps directly on HTML5 <canvas> (supports 150/300/450 DPI scaling):
 *   1. Nested 3-Panel (Country -> Region -> Study Site)
 *   2. Main Map + Corner Locator Inset (1-2 corner boxes in TL/TR/BL/BR)
 *   3. 2-Panel Side-by-Side (Regional | Study Site)
 */
(function (global) {
  'use strict';

  const WORLD_ATLAS_50M_URL = 'https://cdn.jsdelivr.net/npm/world-atlas@2/countries-50m.json';
  const WORLD_ATLAS_110M_URL = 'https://cdn.jsdelivr.net/npm/world-atlas@2/countries-110m.json';

  const MAP_THEMES = {
    natural: {
      ocean: '#dceefb',
      worldLand: '#eef2f6',
      worldBorder: '#94a3b8',
      countryLand: '#faf8ef',
      countryBorder: '#64748b',
      adm1Land: '#faf8ef',
      adm1Border: '#94a3b8',
      adm2Land: '#ffffff',
      adm2Border: '#64748b',
    },
    academic: {
      ocean: '#e8f1f8',
      worldLand: '#f1f5f9',
      worldBorder: '#cbd5e1',
      countryLand: '#ffffff',
      countryBorder: '#64748b',
      adm1Land: '#f8fafc',
      adm1Border: '#94a3b8',
      adm2Land: '#ffffff',
      adm2Border: '#94a3b8',
    },
    monochrome: {
      ocean: '#e2e8f0',
      worldLand: '#f8fafc',
      worldBorder: '#94a3b8',
      countryLand: '#ffffff',
      countryBorder: '#475569',
      adm1Land: '#f1f5f9',
      adm1Border: '#64748b',
      adm2Land: '#ffffff',
      adm2Border: '#64748b',
    },
    contrast: {
      ocean: '#cfe8f7',
      worldLand: '#e5e7eb',
      worldBorder: '#6b7280',
      countryLand: '#f5efe0',
      countryBorder: '#334155',
      adm1Land: '#f5efe0',
      adm1Border: '#64748b',
      adm2Land: '#fdfbf5',
      adm2Border: '#475569',
    },
  };

  let worldCountriesFC = null;
  let worldLoading = false;
  const pendingCallbacks = [];

  function ensureWorldAtlasLoaded(cb) {
    if (worldCountriesFC) return;
    if (cb) pendingCallbacks.push(cb);
    if (worldLoading) return;
    worldLoading = true;

    function finish(fc) {
      worldLoading = false;
      worldCountriesFC = fc;
      while (pendingCallbacks.length) {
        const fn = pendingCallbacks.shift();
        try { fn(fc); } catch (_) {}
      }
    }

    function decodeTopo(topo) {
      if (global.topojson && topo && topo.objects && topo.objects.countries) {
        return global.topojson.feature(topo, topo.objects.countries);
      }
      return null;
    }

    fetch(WORLD_ATLAS_50M_URL)
      .then((r) => {
        if (!r.ok) throw new Error('50m failed');
        return r.json();
      })
      .then((topo) => finish(decodeTopo(topo)))
      .catch(() => {
        fetch(WORLD_ATLAS_110M_URL)
          .then((r) => (r.ok ? r.json() : null))
          .then((topo) => finish(decodeTopo(topo)))
          .catch(() => finish(null));
      });
  }

  function bboxOfFeature(feat) {
    if (!feat) return null;
    if (Array.isArray(feat.bbox) && feat.bbox.length === 4) return feat.bbox;
    const geom = feat.geometry || feat;
    if (!geom || !geom.coordinates) return null;
    let xmin = Infinity, ymin = Infinity, xmax = -Infinity, ymax = -Infinity;
    function walk(obj) {
      if (!Array.isArray(obj) || !obj.length) return;
      if (typeof obj[0] === 'number' && obj.length >= 2) {
        const x = obj[0], y = obj[1];
        if (x < xmin) xmin = x;
        if (y < ymin) ymin = y;
        if (x > xmax) xmax = x;
        if (y > ymax) ymax = y;
      } else {
        obj.forEach(walk);
      }
    }
    walk(geom.coordinates);
    return Number.isFinite(xmin) ? [xmin, ymin, xmax, ymax] : null;
  }

  function bboxOfFeatureCollection(fc) {
    if (!fc || !Array.isArray(fc.features) || !fc.features.length) return null;
    let xmin = Infinity, ymin = Infinity, xmax = -Infinity, ymax = -Infinity;
    fc.features.forEach((f) => {
      const b = bboxOfFeature(f);
      if (b) {
        if (b[0] < xmin) xmin = b[0];
        if (b[1] < ymin) ymin = b[1];
        if (b[2] > xmax) xmax = b[2];
        if (b[3] > ymax) ymax = b[3];
      }
    });
    return Number.isFinite(xmin) ? [xmin, ymin, xmax, ymax] : null;
  }

  function computeRegionalCountryBbox(countryFeat, adm1Feat, centroid) {
    const fullBbox = bboxOfFeature(countryFeat);
    if (!fullBbox) return null;
    if (fullBbox[2] - fullBbox[0] <= 55) return fullBbox;

    const cx = centroid ? centroid[0] : (adm1Feat ? (bboxOfFeature(adm1Feat)[0] + bboxOfFeature(adm1Feat)[2]) / 2 : 0);
    const cy = centroid ? centroid[1] : (adm1Feat ? (bboxOfFeature(adm1Feat)[1] + bboxOfFeature(adm1Feat)[3]) / 2 : 0);
    const geom = countryFeat.geometry;
    if (!geom || geom.type !== 'MultiPolygon') return fullBbox;

    let xmin = Infinity, ymin = Infinity, xmax = -Infinity, ymax = -Infinity;
    geom.coordinates.forEach((poly) => {
      if (!poly || !poly[0] || !poly[0].length) return;
      let px0 = Infinity, py0 = Infinity, px1 = -Infinity, py1 = -Infinity;
      poly[0].forEach(([x, y]) => {
        if (x < px0) px0 = x;
        if (y < py0) py0 = y;
        if (x > px1) px1 = x;
        if (y > py1) py1 = y;
      });
      const pcx = (px0 + px1) / 2;
      const pcy = (py0 + py1) / 2;
      if (Math.abs(pcx - cx) <= 35 && Math.abs(pcy - cy) <= 25) {
        if (px0 < xmin) xmin = px0;
        if (py0 < ymin) ymin = py0;
        if (px1 > xmax) xmax = px1;
        if (py1 > ymax) ymax = py1;
      }
    });
    if (!Number.isFinite(xmin)) return fullBbox;
    if (adm1Feat) {
      const ab = bboxOfFeature(adm1Feat);
      if (ab) {
        xmin = Math.min(xmin, ab[0]);
        ymin = Math.min(ymin, ab[1]);
        xmax = Math.max(xmax, ab[2]);
        ymax = Math.max(ymax, ab[3]);
      }
    }
    return [xmin, ymin, xmax, ymax];
  }

  function padBbox(bbox, frac, minSpanDeg) {
    if (!bbox) return [-10, -10, 10, 10];
    const [xmin, ymin, xmax, ymax] = bbox;
    const dx = Math.max(minSpanDeg || 0.002, xmax - xmin);
    const dy = Math.max(minSpanDeg || 0.002, ymax - ymin);
    const cx = (xmin + xmax) / 2;
    const cy = (ymin + ymax) / 2;
    const hx = (dx / 2) * (1 + frac * 2);
    const hy = (dy / 2) * (1 + frac * 2);
    return [
      Math.max(-179.5, cx - hx),
      Math.max(-84.5, cy - hy),
      Math.min(179.5, cx + hx),
      Math.min(84.5, cy + hy),
    ];
  }

  function fitBboxToAspect(bbox, boxW, boxH, latToMercY) {
    const [xmin, ymin, xmax, ymax] = bbox;
    const mercMin = latToMercY(Math.max(-84.5, ymin));
    const mercMax = latToMercY(Math.min(84.5, ymax));
    const lonSpan = Math.max(1e-5, xmax - xmin);
    const mercDegSpan = Math.max(1e-5, ((mercMax - mercMin) * 180) / Math.PI);

    const targetRatio = Math.max(0.1, boxW / Math.max(1, boxH));
    const curRatio = lonSpan / mercDegSpan;

    let outXmin = xmin, outXmax = xmax;
    let outMercMin = mercMin, outMercMax = mercMax;

    if (curRatio > targetRatio) {
      const desiredMercRad = ((lonSpan / targetRatio) * Math.PI) / 180;
      const midM = (mercMin + mercMax) / 2;
      outMercMin = midM - desiredMercRad / 2;
      outMercMax = midM + desiredMercRad / 2;
    } else {
      const desiredLonSpan = mercDegSpan * targetRatio;
      const midX = (xmin + xmax) / 2;
      outXmin = midX - desiredLonSpan / 2;
      outXmax = midX + desiredLonSpan / 2;
    }

    const invMerc = (m) => (Math.atan(Math.sinh(m)) * 180) / Math.PI;
    return [
      Math.max(-179.8, outXmin),
      Math.max(-84.8, invMerc(outMercMin)),
      Math.min(179.8, outXmax),
      Math.min(84.8, invMerc(outMercMax)),
    ];
  }

  function hexToRgba(hex, alpha) {
    const clean = (hex || '#dc2626').replace('#', '');
    if (clean.length !== 6) return `rgba(220,38,38,${alpha})`;
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  function tracePolygonRings(ctx, polyCoords, bbox, ox, oy, dw, dh, projectLonLat) {
    polyCoords.forEach((ring) => {
      if (!ring || ring.length < 3) return;
      ring.forEach((pt, idx) => {
        const [px, py] = projectLonLat(pt[0], pt[1], bbox, ox, oy, dw, dh);
        if (idx === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.closePath();
    });
  }

  function drawFeature(ctx, feat, bbox, ox, oy, dw, dh, projectLonLat, style) {
    if (!feat || !feat.geometry) return;
    const g = feat.geometry;
    const polys = g.type === 'Polygon' ? [g.coordinates] : (g.type === 'MultiPolygon' ? g.coordinates : []);
    if (!polys.length) return;

    ctx.beginPath();
    polys.forEach((poly) => tracePolygonRings(ctx, poly, bbox, ox, oy, dw, dh, projectLonLat));
    if (style.fillStyle) {
      ctx.fillStyle = style.fillStyle;
      ctx.fill('evenodd');
    }
    if (style.strokeStyle) {
      ctx.strokeStyle = style.strokeStyle;
      ctx.lineWidth = style.lineWidth || 1;
      ctx.stroke();
    }
  }

  function drawFeatureCollection(ctx, fc, bbox, ox, oy, dw, dh, projectLonLat, style) {
    if (!fc || !Array.isArray(fc.features)) return;
    fc.features.forEach((feat) => drawFeature(ctx, feat, bbox, ox, oy, dw, dh, projectLonLat, style));
  }

  function drawAoiVectorOverlay(ctx, geom, bufferM, bbox, ox, oy, dw, dh, helpers, color, fillAlpha, lineWidth) {
    if (!geom) return;
    const { projectLonLatToCanvas, bufferPointToRing, bufferLinePreviewRings } = helpers;
    const strokeW = lineWidth || 2.3;
    const alpha = typeof fillAlpha === 'number' ? fillAlpha : 0.1;

    function drawRing(ring) {
      if (!ring || ring.length < 3) return;
      ctx.beginPath();
      ring.forEach((pt, idx) => {
        const [px, py] = projectLonLatToCanvas(pt[0], pt[1], bbox, ox, oy, dw, dh);
        if (idx === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.closePath();
      if (alpha > 0) {
        ctx.fillStyle = hexToRgba(color, alpha);
        ctx.fill();
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = strokeW;
      ctx.stroke();
    }

    function walkGeom(g) {
      if (!g) return;
      if (g.type === 'Polygon') {
        ctx.beginPath();
        tracePolygonRings(ctx, g.coordinates, bbox, ox, oy, dw, dh, projectLonLatToCanvas);
        if (alpha > 0) {
          ctx.fillStyle = hexToRgba(color, alpha);
          ctx.fill('evenodd');
        }
        ctx.strokeStyle = color;
        ctx.lineWidth = strokeW;
        ctx.stroke();
      } else if (g.type === 'MultiPolygon') {
        g.coordinates.forEach((poly) => {
          ctx.beginPath();
          tracePolygonRings(ctx, poly, bbox, ox, oy, dw, dh, projectLonLatToCanvas);
          if (alpha > 0) {
            ctx.fillStyle = hexToRgba(color, alpha);
            ctx.fill('evenodd');
          }
          ctx.strokeStyle = color;
          ctx.lineWidth = strokeW;
          ctx.stroke();
        });
      } else if (g.type === 'Point') {
        const [lon, lat] = g.coordinates;
        drawRing(bufferPointToRing(lat, lon, bufferM || 500));
      } else if (g.type === 'LineString') {
        const latlngs = g.coordinates.map((c) => ({ lat: c[1], lng: c[0] }));
        drawRing(bufferLinePreviewRings(latlngs, bufferM || 500));
        ctx.beginPath();
        g.coordinates.forEach((c, idx) => {
          const [px, py] = projectLonLatToCanvas(c[0], c[1], bbox, ox, oy, dw, dh);
          if (idx === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        });
        ctx.strokeStyle = color;
        ctx.lineWidth = strokeW;
        ctx.stroke();
      } else if (g.type === 'GeometryCollection') {
        (g.geometries || []).forEach(walkGeom);
      }
    }

    ctx.save();
    ctx.beginPath();
    ctx.rect(ox, oy, dw, dh);
    ctx.clip();
    walkGeom(geom);
    ctx.restore();
  }

  function drawSiteMarkerSymbol(ctx, lon, lat, bbox, ox, oy, dw, dh, projectLonLat, color, symbolStyle, sizeMult) {
    if (!symbolStyle || symbolStyle === 'none') return;
    const [px, py] = projectLonLat(lon, lat, bbox, ox, oy, dw, dh);
    if (px < ox || px > ox + dw || py < oy || py > oy + dh) return;
    const s = Math.max(0.5, Number(sizeMult) || 1.0);

    ctx.save();
    ctx.translate(px, py);

    if (symbolStyle === 'target_ring') {
      ctx.beginPath();
      ctx.arc(0, 0, 8 * s, 0, Math.PI * 2);
      ctx.fillStyle = hexToRgba(color, 0.2);
      ctx.fill();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.4;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(0, 0, 3.2 * s, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.2;
      ctx.stroke();
    } else if (symbolStyle === 'pin_drop') {
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.bezierCurveTo(-7 * s, -8 * s, -8 * s, -17 * s, 0, -17 * s);
      ctx.bezierCurveTo(8 * s, -17 * s, 7 * s, -8 * s, 0, 0);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.4;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(0, -11 * s, 3 * s, 0, Math.PI * 2);
      ctx.fillStyle = '#ffffff';
      ctx.fill();
    } else if (symbolStyle === 'star') {
      const outer = 8.5 * s;
      const inner = 3.8 * s;
      ctx.beginPath();
      for (let i = 0; i < 10; i++) {
        const r = i % 2 === 0 ? outer : inner;
        const a = (i * Math.PI) / 5 - Math.PI / 2;
        if (i === 0) ctx.moveTo(Math.cos(a) * r, Math.sin(a) * r);
        else ctx.lineTo(Math.cos(a) * r, Math.sin(a) * r);
      }
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.3;
      ctx.stroke();
    } else if (symbolStyle === 'diamond') {
      const d = 7.5 * s;
      ctx.beginPath();
      ctx.moveTo(0, -d);
      ctx.lineTo(d, 0);
      ctx.lineTo(0, d);
      ctx.lineTo(-d, 0);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.4;
      ctx.stroke();
    } else if (symbolStyle === 'crosshair') {
      const r = 7 * s;
      const g = 10.5 * s;
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 2.8;
      ctx.beginPath();
      ctx.arc(0, 0, r, 0, Math.PI * 2);
      ctx.moveTo(-g, 0); ctx.lineTo(-3 * s, 0);
      ctx.moveTo(3 * s, 0); ctx.lineTo(g, 0);
      ctx.moveTo(0, -g); ctx.lineTo(0, -3 * s);
      ctx.moveTo(0, 3 * s); ctx.lineTo(0, g);
      ctx.stroke();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(0, 0, r, 0, Math.PI * 2);
      ctx.moveTo(-g, 0); ctx.lineTo(-3 * s, 0);
      ctx.moveTo(3 * s, 0); ctx.lineTo(g, 0);
      ctx.moveTo(0, -g); ctx.lineTo(0, -3 * s);
      ctx.moveTo(0, 3 * s); ctx.lineTo(0, g);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(0, 0, 1.8 * s, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
    } else if (symbolStyle === 'triangle') {
      const h = 8.5 * s;
      ctx.beginPath();
      ctx.moveTo(0, -h);
      ctx.lineTo(h * 0.9, h * 0.7);
      ctx.lineTo(-h * 0.9, h * 0.7);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.4;
      ctx.stroke();
    } else if (symbolStyle === 'flag') {
      ctx.strokeStyle = '#0f172a';
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(0, 2 * s);
      ctx.lineTo(0, -14 * s);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(0, -14 * s);
      ctx.lineTo(11 * s, -10.5 * s);
      ctx.lineTo(0, -7 * s);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.0;
      ctx.stroke();
    } else {
      ctx.beginPath();
      ctx.arc(0, 0, 5.2 * s, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }

    ctx.restore();
  }

  function projectChildAnchorRect(childBbox, parentBbox, ox, oy, dw, dh, projectLonLat) {
    if (!childBbox || !parentBbox) return null;
    const [x0, y0] = projectLonLat(childBbox[0], childBbox[3], parentBbox, ox, oy, dw, dh);
    const [x1, y1] = projectLonLat(childBbox[2], childBbox[1], parentBbox, ox, oy, dw, dh);
    let rx = Math.min(x0, x1);
    let ry = Math.min(y0, y1);
    let rw = Math.abs(x1 - x0);
    let rh = Math.abs(y1 - y0);
    if (rw < 8 || rh < 8) {
      const cx = rx + rw / 2;
      const cy = ry + rh / 2;
      rw = Math.max(8, rw);
      rh = Math.max(8, rh);
      rx = cx - rw / 2;
      ry = cy - rh / 2;
    }
    return {
      rx: Math.max(ox, Math.min(ox + dw, rx)),
      ry: Math.max(oy, Math.min(oy + dh, ry)),
      rw: Math.max(4, Math.min(ox + dw - Math.max(ox, rx), rw)),
      rh: Math.max(4, Math.min(oy + dh - Math.max(oy, ry), rh)),
    };
  }

  function drawExtentFrameClean(ctx, childBbox, parentBbox, ox, oy, dw, dh, projectLonLat, color) {
    const rect = projectChildAnchorRect(childBbox, parentBbox, ox, oy, dw, dh, projectLonLat);
    if (!rect) return null;
    ctx.save();
    ctx.beginPath();
    ctx.rect(ox, oy, dw, dh);
    ctx.clip();
    ctx.strokeStyle = 'rgba(255,255,255,0.85)';
    ctx.lineWidth = 2.6;
    ctx.strokeRect(rect.rx, rect.ry, rect.rw, rect.rh);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.5;
    ctx.strokeRect(rect.rx, rect.ry, rect.rw, rect.rh);
    ctx.restore();
    return rect;
  }

  function formatCoord(val, isLat, coordFmt, spanDeg, helpers) {
    if (helpers && typeof helpers.formatGeoCoord === 'function') {
      return helpers.formatGeoCoord(val, isLat, coordFmt, spanDeg);
    }
    const hemi = isLat ? (val >= 0 ? 'N' : 'S') : (val >= 0 ? 'E' : 'W');
    return `${Math.abs(val).toFixed(3)}°${hemi}`;
  }

  function drawGraticule(ctx, ox, oy, dw, dh, bbox, coordFmt, helpers, options) {
    const [xmin, ymin, xmax, ymax] = bbox;
    const ticks = (options && options.ticks) || 3;
    const fontSize = (options && options.fontSize) || 9.5;
    const showInterior = options && options.showInterior !== false;
    const lonSpan = Math.abs(xmax - xmin);
    const latSpan = Math.abs(ymax - ymin);

    ctx.save();
    if (showInterior) {
      ctx.strokeStyle = (options && options.gridColor) || 'rgba(15, 23, 42, 0.13)';
      ctx.lineWidth = 0.65;
      for (let i = 1; i <= ticks; i++) {
        const frac = i / (ticks + 1);
        const gx = ox + frac * dw;
        const gy = oy + frac * dh;
        ctx.beginPath(); ctx.moveTo(gx, oy); ctx.lineTo(gx, oy + dh); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(ox, gy); ctx.lineTo(ox + dw, gy); ctx.stroke();
      }
    }

    ctx.strokeStyle = '#334155';
    ctx.lineWidth = (options && options.borderWidth) || 1.2;
    ctx.strokeRect(ox, oy, dw, dh);

    ctx.fillStyle = '#334155';
    ctx.font = `${fontSize}px Segoe UI, Arial`;
    for (let i = 1; i <= ticks; i++) {
      const frac = i / (ticks + 1);
      const gx = ox + frac * dw;
      const gy = oy + frac * dh;
      const lonLbl = formatCoord(xmin + frac * (xmax - xmin), false, coordFmt, lonSpan, helpers);
      const latLbl = formatCoord(ymax - frac * (ymax - ymin), true, coordFmt, latSpan, helpers);

      ctx.beginPath();
      ctx.moveTo(gx, oy); ctx.lineTo(gx, oy - 3.5);
      ctx.moveTo(gx, oy + dh); ctx.lineTo(gx, oy + dh + 3.5);
      ctx.moveTo(ox, gy); ctx.lineTo(ox - 3.5, gy);
      ctx.moveTo(ox + dw, gy); ctx.lineTo(ox + dw + 3.5, gy);
      ctx.stroke();

      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText(lonLbl, gx, oy - 4.5);
      ctx.textBaseline = 'top';
      ctx.fillText(lonLbl, gx, oy + dh + 4.5);

      ctx.save();
      ctx.translate(ox - 5.5, gy);
      ctx.rotate(-Math.PI / 2);
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText(latLbl, 0, 0);
      ctx.restore();

      ctx.save();
      ctx.translate(ox + dw + 5.5, gy);
      ctx.rotate(-Math.PI / 2);
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillText(latLbl, 0, 0);
      ctx.restore();
    }
    ctx.restore();
  }

  function drawContextPointsOnPanel(ctx, contextPoints, bbox, ox, oy, dw, dh, projectLonLat) {
    if (!contextPoints) return;
    const pts = contextPoints.points || [];
    const lines = contextPoints.lines || [];
    if (!pts.length && !lines.length) return;

    ctx.save();
    ctx.beginPath();
    ctx.rect(ox, oy, dw, dh);
    ctx.clip();

    lines.forEach((ln) => {
      if (!ln.coords || ln.coords.length < 2) return;
      ctx.beginPath();
      ln.coords.forEach((c, idx) => {
        const [px, py] = projectLonLat(c[0], c[1], bbox, ox, oy, dw, dh);
        if (idx === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.strokeStyle = '#d97706';
      ctx.lineWidth = 2;
      ctx.setLineDash([5, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
    });

    const placed = [];
    pts.forEach((pt) => {
      const [px, py] = projectLonLat(pt.lon, pt.lat, bbox, ox, oy, dw, dh);
      if (px < ox || px > ox + dw || py < oy || py > oy + dh) return;
      ctx.beginPath();
      ctx.arc(px, py, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = '#f59e0b';
      ctx.fill();
      ctx.strokeStyle = '#0f172a';
      ctx.lineWidth = 1.4;
      ctx.stroke();

      if (pt.name && !placed.some((q) => Math.hypot(q[0] - px, q[1] - py) < 28)) {
        placed.push([px, py]);
        ctx.font = 'bold 10px Segoe UI, Arial';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.strokeStyle = 'rgba(255,255,255,0.92)';
        ctx.lineWidth = 3;
        ctx.strokeText(pt.name, px + 7, py);
        ctx.fillStyle = '#0f172a';
        ctx.fillText(pt.name, px + 7, py);
      }
    });
    ctx.restore();
  }

  function drawSiteCallout(ctx, aoiBbox, bbox, ox, oy, dw, dh, projectLonLat, label, color, typo) {
    if (!label || !aoiBbox) return;
    const cx = (aoiBbox[0] + aoiBbox[2]) / 2;
    const cy = (aoiBbox[1] + aoiBbox[3]) / 2;
    const [px, py] = projectLonLat(cx, cy, bbox, ox, oy, dw, dh);
    if (px < ox + 8 || px > ox + dw - 8 || py < oy + 8 || py > oy + dh - 8) return;

    const fontFam = (typo && typo.labelFont) || "'Segoe UI', Arial, sans-serif";
    const fontWt = (typo && typo.labelWeight) || 'bold';
    const fontSize = (typo && typo.labelSize) || 11;
    const haloStyle = (typo && typo.labelHaloStyle) || 'pill_accent';
    const pos = (typo && typo.labelPosition) || 'above';

    ctx.save();
    ctx.font = `${fontWt} ${fontSize}px ${fontFam}`;
    const tw = ctx.measureText(label).width;
    const padX = 7;
    const boxW = tw + padX * 2;
    const boxH = fontSize + 8;

    let lx = px;
    let ly = py - 20;
    if (pos === 'below') ly = py + 20;
    else if (pos === 'right') { lx = px + boxW / 2 + 12; ly = py; }
    else if (pos === 'center') { lx = px; ly = py; }

    lx = Math.min(ox + dw - boxW / 2 - 4, Math.max(ox + boxW / 2 + 4, lx));
    ly = Math.min(oy + dh - boxH / 2 - 4, Math.max(oy + boxH / 2 + 4, ly));
    const bx = lx - boxW / 2;
    const by = ly - boxH / 2;

    if (haloStyle === 'banner_tag') {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.moveTo(px, py);
      ctx.lineTo(lx, by + (pos === 'below' ? 0 : boxH));
      ctx.stroke();
      ctx.fillStyle = 'rgba(255,255,255,0.96)';
      ctx.fillRect(bx, by, boxW, boxH);
      ctx.strokeRect(bx, by, boxW, boxH);
      ctx.fillStyle = '#0f172a';
    } else if (haloStyle === 'pill_dark') {
      ctx.fillStyle = 'rgba(15,23,42,0.9)';
      ctx.fillRect(bx, by, boxW, boxH);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.2;
      ctx.strokeRect(bx, by, boxW, boxH);
      ctx.fillStyle = '#f8fafc';
    } else if (haloStyle === 'pill_accent') {
      ctx.fillStyle = 'rgba(255,255,255,0.94)';
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.2;
      ctx.fillRect(bx, by, boxW, boxH);
      ctx.strokeRect(bx, by, boxW, boxH);
      ctx.fillStyle = '#0f172a';
    } else if (haloStyle === 'halo_white') {
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.strokeStyle = 'rgba(255,255,255,0.95)';
      ctx.lineWidth = 3.8;
      ctx.lineJoin = 'round';
      ctx.strokeText(label, lx, ly);
      ctx.fillStyle = '#0f172a';
      ctx.fillText(label, lx, ly);
      ctx.restore();
      return;
    } else if (haloStyle === 'halo_dark') {
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.strokeStyle = 'rgba(15,23,42,0.92)';
      ctx.lineWidth = 3.8;
      ctx.lineJoin = 'round';
      ctx.strokeText(label, lx, ly);
      ctx.fillStyle = '#ffffff';
      ctx.fillText(label, lx, ly);
      ctx.restore();
      return;
    } else {
      ctx.fillStyle = '#0f172a';
    }

    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(label, lx, ly + 0.5);
    ctx.restore();
  }

  function drawNorthArrowStyled(ctx, cx, cy, style, helpers) {
    if (style === 'split' || !style) {
      helpers.drawCompactNorthArrow(cx, cy);
      return;
    }
    ctx.save();
    ctx.fillStyle = '#0f172a';
    ctx.strokeStyle = '#0f172a';
    if (style === 'minimal') {
      ctx.font = 'bold 11px Segoe UI, Arial';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText('N', cx, cy - 12);
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(cx, cy - 10);
      ctx.lineTo(cx, cy + 12);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(cx, cy - 10);
      ctx.lineTo(cx - 5, cy - 1);
      ctx.lineTo(cx, cy - 3);
      ctx.closePath();
      ctx.fill();
    } else {
      ctx.font = 'bold 10.5px Segoe UI, Arial';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText('N', cx, cy - 13);
      ctx.beginPath();
      ctx.arc(cx, cy + 1, 10, 0, Math.PI * 2);
      ctx.strokeStyle = '#64748b';
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(cx, cy - 11);
      ctx.lineTo(cx - 4, cy + 1);
      ctx.lineTo(cx, cy - 1);
      ctx.lineTo(cx + 4, cy + 1);
      ctx.closePath();
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(cx, cy + 13);
      ctx.lineTo(cx - 3.5, cy + 1);
      ctx.lineTo(cx + 3.5, cy + 1);
      ctx.closePath();
      ctx.strokeStyle = '#0f172a';
      ctx.stroke();
    }
    ctx.restore();
  }

  function drawScaleBarStyled(ctx, rightX, bottomY, bbox, drawW, unitMode, scaleStyle, helpers) {
    if (scaleStyle !== 'minimal') {
      helpers.drawReferenceScaleBar(rightX, bottomY, bbox, drawW, unitMode);
      return;
    }
    const midLat = (bbox[1] + bbox[3]) / 2;
    const totalM = helpers.haversineMeters(midLat, bbox[0], midLat, bbox[2]);
    let unitFactor = 1, unitLabel = 'm', candidates = [40, 80, 100, 200, 400, 800, 1000, 2000, 4000, 10000, 20000];
    if (unitMode === 'feet') {
      unitFactor = 3.28084;
      unitLabel = 'ft';
      candidates = [100, 200, 400, 800, 1000, 2000, 4000, 10000, 20000, 40000];
    } else if (unitMode === 'km') {
      unitFactor = 0.001;
      unitLabel = 'km';
      candidates = [0.2, 0.4, 1, 2, 4, 8, 10, 20, 40];
    }
    const totalUnits = totalM * unitFactor;
    let targetUnits = candidates[0];
    candidates.forEach((c) => { if (c <= totalUnits * 0.34) targetUnits = c; });
    const barW = Math.max(115, Math.min(200, (targetUnits / totalUnits) * drawW));
    const sx = rightX - barW;
    const sy = bottomY - 17;

    ctx.save();
    ctx.strokeStyle = '#0f172a';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(sx, sy - 5); ctx.lineTo(sx, sy); ctx.lineTo(sx + barW, sy); ctx.lineTo(sx + barW, sy - 5);
    ctx.moveTo(sx + barW * 0.5, sy - 4); ctx.lineTo(sx + barW * 0.5, sy);
    ctx.stroke();

    ctx.fillStyle = '#0f172a';
    ctx.font = '10px Segoe UI, Arial';
    ctx.textBaseline = 'bottom';
    ctx.textAlign = 'center';
    const fmt = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1));
    ctx.fillText('0', sx, sy - 6);
    ctx.fillText(fmt(targetUnits * 0.5), sx + barW * 0.5, sy - 6);
    ctx.fillText(`${fmt(targetUnits)} ${unitLabel}`, sx + barW, sy - 6);
    ctx.restore();
  }

  function drawStudyAreaLegendBox(ctx, x, bottomY, opts) {
    const fillAlpha = opts.aoiFillMode === 'outline' ? 0 : (opts.aoiFillMode === 'accent' ? 0.22 : 0.1);
    const items = [
      { kind: 'box', fill: fillAlpha > 0 ? hexToRgba(opts.siteColor, fillAlpha) : '#ffffff', stroke: opts.siteColor, label: 'Study Site (AOI)' },
    ];
    if (opts.hasAdm1) {
      items.push({ kind: 'box', fill: hexToRgba(opts.countryColor, 0.26), stroke: opts.countryColor, label: 'Target State / ADM1' });
    }
    if (opts.hasAdm2) {
      items.push({ kind: 'box', fill: hexToRgba(opts.regionColor, 0.34), stroke: opts.regionColor, label: 'Target District / ADM2' });
    }
    if (opts.hasContextPoints) {
      items.push({ kind: 'dot', fill: '#f59e0b', stroke: '#0f172a', label: 'Context Points' });
    }

    ctx.save();
    const cols = items.length > 2 ? 2 : 1;
    const rows = Math.ceil(items.length / cols);
    const colW = 148;
    const rowH = 18;
    const boxW = cols * colW + 16;
    const boxH = rows * rowH + 26;
    const topY = bottomY - boxH;

    ctx.fillStyle = 'rgba(255, 255, 255, 0.96)';
    ctx.strokeStyle = '#94a3b8';
    ctx.lineWidth = 1;
    ctx.fillRect(x, topY, boxW, boxH);
    ctx.strokeRect(x, topY, boxW, boxH);

    ctx.fillStyle = '#0f172a';
    ctx.font = 'bold 11.5px Segoe UI, Arial';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText('Legend', x + 9, topY + 6);

    items.forEach((it, i) => {
      const c = Math.floor(i / rows);
      const r = i % rows;
      const ix = x + 9 + c * colW;
      const iy = topY + 25 + r * rowH;
      if (it.kind === 'dot') {
        ctx.beginPath();
        ctx.arc(ix + 8, iy + 5, 4, 0, Math.PI * 2);
        ctx.fillStyle = it.fill;
        ctx.fill();
        ctx.strokeStyle = it.stroke;
        ctx.lineWidth = 1.2;
        ctx.stroke();
      } else {
        ctx.fillStyle = it.fill;
        ctx.fillRect(ix, iy, 16, 10);
        ctx.strokeStyle = it.stroke;
        ctx.lineWidth = 1.4;
        ctx.strokeRect(ix, iy, 16, 10);
      }
      ctx.fillStyle = '#1e293b';
      ctx.font = '10.5px Segoe UI, Arial';
      ctx.textBaseline = 'middle';
      ctx.fillText(it.label, ix + 22, iy + 5.5);
    });
    ctx.restore();
  }

  function drawInsetPanel(ctx, box, cfg, helpers) {
    const { x, y, w, h } = box;
    const { projectLonLatToCanvas, latToMercY } = helpers;
    const theme = MAP_THEMES[cfg.mapTheme] || MAP_THEMES.natural;
    const indStyle = cfg.indicatorStyle || 'poly_fill_outline';
    const showPolyHighlight = indStyle !== 'extent_outline';
    const showExtentFrame = indStyle === 'extent_outline' || indStyle === 'poly_and_extent';
    const showSiteOnInset = indStyle === 'poly_pin' || cfg.showAoiAllPanels;
    const useGrid = !cfg.compact && Boolean(cfg.showInsetGrid);
    const activeColor = cfg.kind === 'country' ? cfg.countryColor : cfg.regionColor;

    ctx.save();
    if (cfg.compact) {
      ctx.shadowColor = 'rgba(15, 23, 42, 0.22)';
      ctx.shadowBlur = 8;
      ctx.shadowOffsetX = 0;
      ctx.shadowOffsetY = 2;
    }
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(x, y, w, h);
    ctx.restore();

    ctx.save();
    ctx.strokeStyle = '#1e293b';
    ctx.lineWidth = 1.4;
    ctx.strokeRect(x, y, w, h);

    const headerH = cfg.compact ? 24 : 32;
    ctx.fillStyle = '#0f172a';
    ctx.font = cfg.compact ? 'bold 11.5px Segoe UI, Arial' : 'bold 15px Segoe UI, Arial';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(cfg.title || '', x + w / 2, y + headerH / 2 + 1, Math.max(20, w - 16));

    const padX = cfg.compact ? 8 : (useGrid ? 30 : 14);
    const padTop = cfg.compact ? 2 : (useGrid ? 18 : 2);
    const padBot = cfg.compact ? 8 : (useGrid ? 20 : 12);
    const mapX = x + padX;
    const mapY = y + headerH + padTop;
    const mapW = Math.max(20, w - padX * 2);
    const mapH = Math.max(20, h - headerH - padTop - padBot);

    const fittedBbox = fitBboxToAspect(cfg.bbox, mapW, mapH, latToMercY);

    ctx.save();
    ctx.beginPath();
    ctx.rect(mapX, mapY, mapW, mapH);
    ctx.clip();

    ctx.fillStyle = theme.ocean;
    ctx.fillRect(mapX, mapY, mapW, mapH);

    if (worldCountriesFC) {
      drawFeatureCollection(ctx, worldCountriesFC, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas, {
        fillStyle: theme.worldLand,
        strokeStyle: theme.worldBorder,
        lineWidth: 0.75,
      });
    }

    if (cfg.kind === 'country') {
      if (cfg.countryFeat) {
        drawFeature(ctx, cfg.countryFeat, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas, {
          fillStyle: theme.countryLand,
          strokeStyle: theme.countryBorder,
          lineWidth: 1.05,
        });
      }
      if (cfg.adm1FC) {
        drawFeatureCollection(ctx, cfg.adm1FC, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas, {
          fillStyle: theme.adm1Land,
          strokeStyle: theme.adm1Border,
          lineWidth: 0.65,
        });
      }
      if (cfg.highlightAdm1) {
        drawFeature(ctx, cfg.highlightAdm1, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas, {
          fillStyle: showPolyHighlight ? hexToRgba(activeColor, 0.28) : 'rgba(255,255,255,0.2)',
          strokeStyle: showPolyHighlight ? activeColor : theme.countryBorder,
          lineWidth: showPolyHighlight ? 1.65 : 1.0,
        });
      }
    } else {
      if (cfg.adm1FC) {
        drawFeatureCollection(ctx, cfg.adm1FC, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas, {
          fillStyle: theme.adm1Land,
          strokeStyle: theme.adm1Border,
          lineWidth: 0.85,
        });
      }
      if (cfg.highlightAdm1) {
        drawFeature(ctx, cfg.highlightAdm1, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas, {
          fillStyle: theme.adm2Land,
          strokeStyle: cfg.countryColor,
          lineWidth: 1.2,
        });
      }
      if (cfg.adm2FC) {
        drawFeatureCollection(ctx, cfg.adm2FC, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas, {
          fillStyle: 'rgba(255,255,255,0.28)',
          strokeStyle: theme.adm2Border,
          lineWidth: 0.6,
        });
      }
      if (cfg.highlightAdm2) {
        drawFeature(ctx, cfg.highlightAdm2, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas, {
          fillStyle: showPolyHighlight ? hexToRgba(activeColor, 0.34) : 'rgba(255,255,255,0.2)',
          strokeStyle: showPolyHighlight ? activeColor : theme.adm2Border,
          lineWidth: showPolyHighlight ? 1.65 : 0.9,
        });
      }
    }

    if (showSiteOnInset && cfg.aoiGeometry) {
      drawAoiVectorOverlay(
        ctx, cfg.aoiGeometry, cfg.bufferMeters, fittedBbox, mapX, mapY, mapW, mapH, helpers, cfg.siteColor, 0.25, 1.8
      );
      if (cfg.aoiBbox) {
        const acx = (cfg.aoiBbox[0] + cfg.aoiBbox[2]) / 2;
        const acy = (cfg.aoiBbox[1] + cfg.aoiBbox[3]) / 2;
        drawSiteMarkerSymbol(
          ctx, acx, acy, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas,
          cfg.siteColor, cfg.siteMarkerStyle, (cfg.siteMarkerSize || 1.0) * (cfg.compact ? 0.72 : 0.85)
        );
      }
    }

    if (cfg.oceanLabel) {
      ctx.font = `italic ${cfg.compact ? 9.5 : 11}px ${cfg.labelFont || "'Segoe UI', Arial, sans-serif"}`;
      ctx.fillStyle = '#0369a1';
      ctx.textAlign = 'right';
      ctx.textBaseline = 'bottom';
      ctx.fillText(cfg.oceanLabel, mapX + mapW - 8, mapY + mapH - 6);
    }

    ctx.restore();

    let childRect;
    if (showExtentFrame) {
      childRect = drawExtentFrameClean(
        ctx, cfg.childBbox, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas, activeColor
      );
    } else {
      const anchorBbox = (cfg.kind === 'country' && cfg.highlightAdm1 && bboxOfFeature(cfg.highlightAdm1))
        || cfg.aoiBbox
        || cfg.childBbox;
      childRect = projectChildAnchorRect(anchorBbox, fittedBbox, mapX, mapY, mapW, mapH, projectLonLatToCanvas);
    }

    if (useGrid) {
      drawGraticule(ctx, mapX, mapY, mapW, mapH, fittedBbox, cfg.coordFormat, helpers, {
        ticks: 2,
        fontSize: 8.2,
        showInterior: true,
        gridColor: 'rgba(15, 23, 42, 0.1)',
        borderWidth: 0.95,
      });
    } else {
      ctx.strokeStyle = '#64748b';
      ctx.lineWidth = 0.9;
      ctx.strokeRect(mapX, mapY, mapW, mapH);
    }
    ctx.restore();

    return { panelBox: box, mapBox: { x: mapX, y: mapY, w: mapW, h: mapH }, childRect, fittedBbox };
  }

  function drawZoomedAoiPanel(ctx, box, params, helpers) {
    const { x, y, w, h } = box;
    const { drawBasemapTilesOnPanel, projectLonLatToCanvas, latToMercY } = helpers;
    const theme = MAP_THEMES[params.mapTheme] || MAP_THEMES.natural;
    const hasGrid = params.frameStyle !== 'clean' && params.frameStyle !== 'border';

    ctx.save();
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = '#1e293b';
    ctx.lineWidth = 1.4;
    ctx.strokeRect(x, y, w, h);

    ctx.fillStyle = '#0f172a';
    ctx.font = 'bold 20px Segoe UI, Arial';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.fillText(params.aoiTitle || 'STUDY SITE', x + w / 2, y + 14, Math.max(40, w - 95));

    drawNorthArrowStyled(ctx, x + w - 28, y + 29, params.northStyle, helpers);

    const padX = hasGrid ? 52 : 28;
    const mapTop = y + (hasGrid ? 66 : 54);
    const mapBottom = y + h - 105;
    const availW = Math.max(60, w - padX * 2);
    const availH = Math.max(60, mapBottom - mapTop);

    const paddedAoi = padBbox(params.aoiBbox, Math.max(0.08, params.paddingFrac), 0.002);
    const zoomedBbox = fitBboxToAspect(paddedAoi, availW, availH, latToMercY);

    ctx.save();
    ctx.beginPath();
    ctx.rect(x + padX, mapTop, availW, availH);
    ctx.clip();

    if (params.basemapStyle === 'white') {
      ctx.fillStyle = theme.ocean;
      ctx.fillRect(x + padX, mapTop, availW, availH);
      if (params.adm2FC) {
        drawFeatureCollection(ctx, params.adm2FC, zoomedBbox, x + padX, mapTop, availW, availH, projectLonLatToCanvas, {
          fillStyle: theme.adm1Land,
          strokeStyle: theme.adm1Border,
          lineWidth: 0.9,
        });
      }
      if (params.highlightAdm2) {
        drawFeature(ctx, params.highlightAdm2, zoomedBbox, x + padX, mapTop, availW, availH, projectLonLatToCanvas, {
          fillStyle: theme.adm2Land,
          strokeStyle: params.regionColor || theme.adm2Border,
          lineWidth: 1.2,
        });
      }
    } else {
      drawBasemapTilesOnPanel(params.basemapStyle, zoomedBbox, x + padX, mapTop, availW, availH);
    }

    if (params.overlayDem && params.demRasterImg && params.demState && params.demState.bbox) {
      const db = params.demState.bbox;
      const [dx0, dy0] = projectLonLatToCanvas(db[0], db[3], zoomedBbox, x + padX, mapTop, availW, availH);
      const [dx1, dy1] = projectLonLatToCanvas(db[2], db[1], zoomedBbox, x + padX, mapTop, availW, availH);
      ctx.save();
      ctx.globalAlpha = params.overlayOpacity;
      ctx.drawImage(params.demRasterImg, dx0, dy0, dx1 - dx0, dy1 - dy0);
      ctx.restore();
    }

    ctx.restore();

    const aoiAlpha = params.aoiFillMode === 'outline' ? 0 : (params.aoiFillMode === 'accent' ? 0.22 : 0.1);
    drawAoiVectorOverlay(
      ctx, params.aoiGeometry, params.bufferMeters, zoomedBbox, x + padX, mapTop, availW, availH, helpers, params.siteColor, aoiAlpha, 2.4
    );

    if (params.indicatorStyle === 'extent_outline' || params.indicatorStyle === 'poly_and_extent') {
      drawExtentFrameClean(ctx, params.aoiBbox, zoomedBbox, x + padX, mapTop, availW, availH, projectLonLatToCanvas, params.siteColor);
    }

    drawContextPointsOnPanel(
      ctx, params.contextPoints, zoomedBbox, x + padX, mapTop, availW, availH, projectLonLatToCanvas
    );

    if (params.aoiBbox && params.siteMarkerStyle !== 'none') {
      const acx = (params.aoiBbox[0] + params.aoiBbox[2]) / 2;
      const acy = (params.aoiBbox[1] + params.aoiBbox[3]) / 2;
      drawSiteMarkerSymbol(
        ctx, acx, acy, zoomedBbox, x + padX, mapTop, availW, availH, projectLonLatToCanvas,
        params.siteColor, params.siteMarkerStyle, params.siteMarkerSize
      );
    }

    drawSiteCallout(
      ctx, params.aoiBbox, zoomedBbox, x + padX, mapTop, availW, availH, projectLonLatToCanvas,
      params.siteLabel, params.siteColor, {
        labelFont: params.labelFont,
        labelWeight: params.labelWeight,
        labelSize: params.labelSize,
        labelHaloStyle: params.labelHaloStyle,
        labelPosition: params.labelPosition,
      }
    );

    if (hasGrid) {
      drawGraticule(ctx, x + padX, mapTop, availW, availH, zoomedBbox, params.coordFormat, helpers, {
        ticks: 3,
        fontSize: 9.2,
        showInterior: true,
        borderWidth: 1.25,
      });
    } else {
      ctx.strokeStyle = '#1e293b';
      ctx.lineWidth = params.frameStyle === 'border' ? 1.8 : 1.1;
      ctx.strokeRect(x + padX, mapTop, availW, availH);
    }

    const footerBottom = y + h - 14;
    drawStudyAreaLegendBox(ctx, x + 18, footerBottom, {
      countryColor: params.countryColor,
      regionColor: params.regionColor,
      siteColor: params.siteColor,
      aoiFillMode: params.aoiFillMode,
      hasAdm1: Boolean(params.highlightAdm1),
      hasAdm2: Boolean(params.highlightAdm2),
      hasContextPoints: Boolean(
        params.contextPoints && ((params.contextPoints.points || []).length || (params.contextPoints.lines || []).length)
      ),
    });
    drawScaleBarStyled(ctx, x + w - 18, footerBottom, zoomedBbox, availW, params.scaleUnit, params.scaleStyle, helpers);

    ctx.restore();
    return { mapBox: { x: x + padX, y: mapTop, w: availW, h: availH }, zoomedBbox };
  }

  function strokeWithHalo(ctx, pathPts, color, dashed) {
    ctx.save();
    ctx.beginPath();
    pathPts.forEach((p, idx) => {
      if (idx === 0) ctx.moveTo(p[0], p[1]);
      else ctx.lineTo(p[0], p[1]);
    });
    ctx.strokeStyle = 'rgba(255,255,255,0.88)';
    ctx.lineWidth = 3.0;
    ctx.setLineDash([]);
    ctx.stroke();

    ctx.beginPath();
    pathPts.forEach((p, idx) => {
      if (idx === 0) ctx.moveTo(p[0], p[1]);
      else ctx.lineTo(p[0], p[1]);
    });
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.45;
    ctx.setLineDash(dashed ? [5, 3.5] : []);
    ctx.stroke();
    ctx.restore();
  }

  function drawCalloutArrow(ctx, fromRect, toBox, color) {
    const fcx = fromRect.rx + fromRect.rw / 2;
    const fcy = fromRect.ry + fromRect.rh / 2;
    const tcx = toBox.x + toBox.w / 2;
    const tcy = toBox.y + toBox.h / 2;
    const dx = tcx - fcx;
    const dy = tcy - fcy;

    let p0, p1;
    if (Math.abs(dx) >= Math.abs(dy)) {
      if (dx >= 0) {
        p0 = [fromRect.rx + fromRect.rw, fcy];
        p1 = [toBox.x, Math.max(toBox.y + 18, Math.min(toBox.y + toBox.h - 18, fcy))];
      } else {
        p0 = [fromRect.rx, fcy];
        p1 = [toBox.x + toBox.w, Math.max(toBox.y + 18, Math.min(toBox.y + toBox.h - 18, fcy))];
      }
    } else if (dy >= 0) {
      p0 = [fcx, fromRect.ry + fromRect.rh];
      p1 = [Math.max(toBox.x + 18, Math.min(toBox.x + toBox.w - 18, fcx)), toBox.y];
    } else {
      p0 = [fcx, fromRect.ry];
      p1 = [Math.max(toBox.x + 18, Math.min(toBox.x + toBox.w - 18, fcx)), toBox.y + toBox.h];
    }

    strokeWithHalo(ctx, [p0, p1], color, false);
    const angle = Math.atan2(p1[1] - p0[1], p1[0] - p0[0]);
    ctx.save();
    ctx.translate(p1[0], p1[1]);
    ctx.rotate(angle);
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(-9, -4.5);
    ctx.lineTo(-9, 4.5);
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
    ctx.restore();
  }

  function drawConnectors(ctx, fromRect, toBox, opts) {
    const mode = opts.leaderMode || 'elbow_dashed';
    if (!fromRect || !toBox || mode === 'off') return;
    const color = opts.color;

    if (mode === 'callout_arrow') {
      drawCalloutArrow(ctx, fromRect, toBox, color);
      return;
    }

    const dashed = mode === 'elbow_dashed' || mode === 'direct_dashed';
    const isElbow = mode === 'elbow_dashed' || mode === 'elbow_solid';

    if (isElbow && opts.gutterX != null) {
      const gx = opts.gutterX;
      const yTop = opts.clampTopY != null ? opts.clampTopY : toBox.y + 8;
      const yBot = opts.clampBotY != null ? opts.clampBotY : toBox.y + toBox.h - 8;
      strokeWithHalo(ctx, [[fromRect.rx + fromRect.rw, fromRect.ry], [gx, fromRect.ry], [gx, yTop], [toBox.x, yTop]], color, dashed);
      strokeWithHalo(ctx, [[fromRect.rx + fromRect.rw, fromRect.ry + fromRect.rh], [gx, fromRect.ry + fromRect.rh], [gx, yBot], [toBox.x, yBot]], color, dashed);
      return;
    }

    const fcx = fromRect.rx + fromRect.rw / 2;
    const fcy = fromRect.ry + fromRect.rh / 2;
    const tcx = toBox.x + toBox.w / 2;
    const tcy = toBox.y + toBox.h / 2;
    const dx = tcx - fcx;
    const dy = tcy - fcy;

    let pairs;
    if (Math.abs(dx) >= Math.abs(dy)) {
      const yTop = opts.clampTopY != null ? opts.clampTopY : toBox.y;
      const yBot = opts.clampBotY != null ? opts.clampBotY : toBox.y + toBox.h;
      pairs = dx >= 0
        ? [[[fromRect.rx + fromRect.rw, fromRect.ry], [toBox.x, yTop]], [[fromRect.rx + fromRect.rw, fromRect.ry + fromRect.rh], [toBox.x, yBot]]]
        : [[[fromRect.rx, fromRect.ry], [toBox.x + toBox.w, yTop]], [[fromRect.rx, fromRect.ry + fromRect.rh], [toBox.x + toBox.w, yBot]]];
    } else if (dy >= 0) {
      pairs = [[[fromRect.rx, fromRect.ry + fromRect.rh], [toBox.x, toBox.y]], [[fromRect.rx + fromRect.rw, fromRect.ry + fromRect.rh], [toBox.x + toBox.w, toBox.y]]];
    } else {
      pairs = [[[fromRect.rx, fromRect.ry], [toBox.x, toBox.y + toBox.h]], [[fromRect.rx + fromRect.rw, fromRect.ry], [toBox.x + toBox.w, toBox.y + toBox.h]]];
    }

    pairs.forEach(([p0, p1]) => strokeWithHalo(ctx, [p0, p1], color, dashed));
  }

  function resolveLayerSet(params) {
    const b = params.boundaries || {};
    const layers = b.layers || {};
    const ov = params.customOverrides || {};
    const ovLbl = params.customOverrideLabels || {};
    const centroid = b.centroid || (
      params.aoiBbox ? [(params.aoiBbox[0] + params.aoiBbox[2]) / 2, (params.aoiBbox[1] + params.aoiBbox[3]) / 2] : [0, 0]
    );

    const countryFeat = ov.country && ov.country.features && ov.country.features[0] ? ov.country.features[0] : layers.countryFeature;
    const countryAdm1FC = ov.adm1 ? ov.adm1 : layers.countryAdm1FC;
    const highlightAdm1 = ov.adm1 && ov.adm1.features && ov.adm1.features[0] ? ov.adm1.features[0] : layers.adm1Feature;
    const adm2FC = ov.adm2 ? ov.adm2 : layers.stateAdm2FC;
    const highlightAdm2 = ov.adm2 && ov.adm2.features && ov.adm2.features[0] ? ov.adm2.features[0] : layers.adm2Feature;

    const rawCountryBbox = ov.country
      ? bboxOfFeatureCollection(ov.country)
      : (countryFeat ? computeRegionalCountryBbox(countryFeat, highlightAdm1, centroid) : bboxOfFeatureCollection(countryAdm1FC));
    const countryBbox = padBbox(rawCountryBbox || params.aoiBbox, Math.max(0.06, params.paddingFrac * 0.4), 1.0);

    const rawRegionBbox = (highlightAdm1 && bboxOfFeature(highlightAdm1))
      || bboxOfFeatureCollection(adm2FC)
      || (highlightAdm2 && bboxOfFeature(highlightAdm2))
      || rawCountryBbox
      || params.aoiBbox;
    const regionBbox = padBbox(rawRegionBbox, Math.max(0.08, params.paddingFrac), 0.15);

    const hasCustomOverride = Boolean(ov.country || ov.adm1 || ov.adm2);
    const customNames = [ovLbl.country, ovLbl.adm1, ovLbl.adm2].filter(Boolean);

    return {
      countryFeat,
      countryAdm1FC,
      highlightAdm1,
      adm2FC,
      highlightAdm2,
      countryBbox,
      regionBbox,
      hasCustomOverride,
      customSourceText: customNames.length ? `Custom Boundaries: ${customNames.join(', ')}` : '',
      attribution: b.attribution || { credit: 'geoBoundaries — www.geoboundaries.org' },
    };
  }

  function renderStudyAreaPlate(ctx, params, helpers) {
    if (!worldCountriesFC) {
      ensureWorldAtlasLoaded(helpers.requestRedraw);
    }

    const W = params.plateW;
    const H = params.plateH;
    const sidePad = 18;
    const gap = 14;
    let topY = 18;

    const siteColor = params.highlightColor || '#dc2626';
    const countryColor = params.countryColor || siteColor;
    const regionColor = params.regionColor || siteColor;

    if (params.mainBanner) {
      ctx.fillStyle = '#0f172a';
      ctx.font = 'bold 23px Segoe UI, Arial';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillText(params.mainBanner, W / 2, 15, W - sidePad * 2);
      topY = 52;
    }

    const bottomMargin = 28;
    const panelH = H - topY - bottomMargin;
    const resolved = resolveLayerSet(params);

    const zoomedCfg = {
      ...params,
      countryColor,
      regionColor,
      siteColor,
      adm2FC: resolved.adm2FC,
      highlightAdm1: resolved.highlightAdm1,
      highlightAdm2: resolved.highlightAdm2,
    };

    const sharedInsetOpts = {
      oceanLabel: params.oceanLabel,
      countryColor,
      regionColor,
      siteColor,
      indicatorStyle: params.indicatorStyle,
      siteMarkerStyle: params.siteMarkerStyle,
      siteMarkerSize: params.siteMarkerSize,
      mapTheme: params.mapTheme,
      showAoiAllPanels: params.showAoiAllPanels,
      showInsetGrid: params.showInsetGrid,
      coordFormat: params.coordFormat,
      labelFont: params.labelFont,
      aoiGeometry: params.aoiGeometry,
      aoiBbox: params.aoiBbox,
      bufferMeters: params.bufferMeters,
    };

    const countryPanelCfg = {
      ...sharedInsetOpts,
      kind: 'country',
      title: params.countryTitle || ((params.boundaries && params.boundaries.country && params.boundaries.country.name) || 'COUNTRY').toUpperCase(),
      bbox: resolved.countryBbox,
      childBbox: resolved.regionBbox,
      countryFeat: resolved.countryFeat,
      adm1FC: resolved.countryAdm1FC,
      highlightAdm1: resolved.highlightAdm1,
    };

    const regionPanelCfg = {
      ...sharedInsetOpts,
      kind: 'region',
      title: params.regionTitle || 'STATE / DISTRICT',
      bbox: resolved.regionBbox,
      childBbox: params.aoiBbox,
      adm1FC: resolved.countryAdm1FC,
      highlightAdm1: resolved.highlightAdm1,
      adm2FC: resolved.adm2FC,
      highlightAdm2: resolved.highlightAdm2,
    };

    if (params.preset === 'nested_3panel') {
      const gapX = 18;
      const leftW = Math.round((W - sidePad * 2 - gapX) * 0.41);
      const rightW = W - sidePad * 2 - gapX - leftW;
      const topH = Math.round((panelH - gap) * 0.48);
      const botH = panelH - gap - topH;

      const boxA = { x: sidePad, y: topY, w: leftW, h: topH };
      const boxB = { x: sidePad, y: topY + topH + gap, w: leftW, h: botH };
      const boxC = { x: sidePad + leftW + gapX, y: topY, w: rightW, h: panelH };

      const resA = drawInsetPanel(ctx, boxA, countryPanelCfg, helpers);
      const resB = drawInsetPanel(ctx, boxB, regionPanelCfg, helpers);
      drawZoomedAoiPanel(ctx, boxC, zoomedCfg, helpers);

      drawConnectors(ctx, resA.childRect, { x: resB.mapBox.x, y: boxB.y, w: resB.mapBox.w, h: boxB.h }, {
        leaderMode: params.leaderMode,
        color: countryColor,
      });

      const isDirect = params.leaderMode === 'direct_dashed' || params.leaderMode === 'direct_solid';
      drawConnectors(ctx, resB.childRect, boxC, {
        leaderMode: params.leaderMode,
        color: regionColor,
        gutterX: sidePad + leftW + gapX * 0.5,
        clampTopY: isDirect ? boxB.y + 8 : boxC.y + 8,
        clampBotY: isDirect ? boxB.y + boxB.h - 8 : boxC.y + boxC.h - 8,
      });
    } else if (params.preset === 'side_by_side_2panel') {
      const leftW = Math.round((W - sidePad * 2 - gap) * 0.45);
      const rightW = W - sidePad * 2 - gap - leftW;
      const boxL = { x: sidePad, y: topY, w: leftW, h: panelH };
      const boxR = { x: sidePad + leftW + gap, y: topY, w: rightW, h: panelH };

      const resL = drawInsetPanel(ctx, boxL, regionPanelCfg, helpers);
      drawZoomedAoiPanel(ctx, boxR, zoomedCfg, helpers);
      drawConnectors(ctx, resL.childRect, boxR, {
        leaderMode: params.leaderMode,
        color: regionColor,
        gutterX: sidePad + leftW + gap * 0.5,
      });
    } else {
      const mainBox = { x: sidePad, y: topY, w: W - sidePad * 2, h: panelH };
      const zRes = drawZoomedAoiPanel(ctx, mainBox, zoomedCfg, helpers);
      const mb = zRes.mapBox;

      const levels = params.cornerLevels || 'both';
      const pos = params.cornerPos || 'tl';
      const insetW = levels === 'both' ? 195 : 240;
      const insetH = levels === 'both' ? 152 : 185;
      const padIn = 12;
      const insetGap = 10;
      const bottomLift = (pos === 'bl' || pos === 'br') ? 6 : 0;

      function placeCorner(idx, count) {
        const totalW = count === 2 ? insetW * 2 + insetGap : insetW;
        let ix = mb.x + padIn;
        if (pos === 'tr' || pos === 'br') ix = mb.x + mb.w - totalW - padIn;
        let iy = mb.y + padIn;
        if (pos === 'bl' || pos === 'br') iy = mb.y + mb.h - insetH - padIn - bottomLift;
        return { x: ix + idx * (insetW + insetGap), y: iy, w: insetW, h: insetH };
      }

      if (levels === 'both') {
        const b1 = placeCorner(0, 2);
        const b2 = placeCorner(1, 2);
        const r1 = drawInsetPanel(ctx, b1, { ...countryPanelCfg, compact: true }, helpers);
        drawInsetPanel(ctx, b2, { ...regionPanelCfg, compact: true }, helpers);
        drawConnectors(ctx, r1.childRect, b2, {
          leaderMode: params.leaderMode,
          color: countryColor,
          gutterX: b1.x + b1.w + insetGap * 0.5,
        });
      } else if (levels === 'country') {
        drawInsetPanel(ctx, placeCorner(0, 1), { ...countryPanelCfg, compact: true }, helpers);
      } else {
        drawInsetPanel(ctx, placeCorner(0, 1), { ...regionPanelCfg, compact: true }, helpers);
      }
    }

    const leftParts = [];
    if ((params.footerMode === 'all' || params.footerMode === 'data') && params.demState && params.overlayDem) {
      leftParts.push(`Terrain: ${params.demState.demSource}`);
    }
    if (params.footerMode === 'all' || params.footerMode === 'area') {
      leftParts.push(`AOI Area: ${params.areaStr}`);
    }
    if (resolved.hasCustomOverride) {
      if (resolved.customSourceText) leftParts.push(resolved.customSourceText);
    } else {
      const credit = (resolved.attribution && resolved.attribution.credit) || 'geoBoundaries — www.geoboundaries.org';
      leftParts.push(`Boundaries: ${credit}`);
    }

    if (leftParts.length) {
      ctx.fillStyle = '#475569';
      ctx.font = '10px Segoe UI, Arial';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'bottom';
      ctx.fillText(leftParts.join('   |   '), sidePad + 2, H - 7);
    }

    const orgText = params.organization && params.organization !== 'TerraDrift'
      ? `${params.organization}  ·  © 2026 TerraDrift v2.0`
      : '© 2026 TerraDrift v2.0';
    ctx.fillStyle = '#475569';
    ctx.font = 'bold 10.5px Segoe UI, Arial';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'bottom';
    ctx.fillText(orgText, W - sidePad - 2, H - 7);
  }

  global.StudyAreaMap = {
    ensureWorldAtlasLoaded,
    renderStudyAreaPlate,
  };
})(window);
