import base64
import csv
import io
import json
import math
import os
import re
import socket
import struct
import threading
import traceback
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import ee
except ImportError:
    ee = None

from study_area_boundaries import (
    parse_boundary_override,
    parse_context_points,
    resolve_study_area_boundaries,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EE_PROJECT = os.environ.get('EE_PROJECT', 'coastsat-8824')
MAX_AOI_SQKM = 500.0

# Prefer IPv4 addresses before IPv6 when resolving hosts to avoid long IPv6
# connect timeouts on networks with broken IPv6 routing, while keeping IPv6 fallback.
_orig_getaddrinfo = socket.getaddrinfo


def _prefer_ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    results = _orig_getaddrinfo(host, port, family, type, proto, flags)
    if family == 0:
        ipv4 = [r for r in results if r[0] == socket.AF_INET]
        other = [r for r in results if r[0] != socket.AF_INET]
        return ipv4 + other
    return results


socket.getaddrinfo = _prefer_ipv4_getaddrinfo

_ee_lock = threading.Lock()
_ee_initialized = False
_ee_init_error = None


def ensure_ee_initialized():
    """Lazily initialize Google Earth Engine once in a thread-safe manner."""
    global _ee_initialized, _ee_init_error
    if ee is None:
        raise RuntimeError(
            'Google Earth Engine support is not installed. '
            'Install dependencies with: pip install -r requirements.txt'
        )
    if _ee_initialized:
        return
    with _ee_lock:
        if _ee_initialized:
            return
        try:
            sa_email = (os.environ.get('EE_SERVICE_ACCOUNT') or '').strip()
            sa_key_raw = (os.environ.get('EE_KEY_JSON') or '').strip()
            if sa_key_raw:
                key_obj = None
                candidates = [sa_key_raw]
                try:
                    candidates.append(base64.b64decode(sa_key_raw).decode('utf-8'))
                except Exception:
                    pass
                for cand in candidates:
                    try:
                        parsed = json.loads(cand)
                        if isinstance(parsed, str):
                            parsed = json.loads(parsed)
                        if isinstance(parsed, dict):
                            key_obj = parsed
                            break
                    except Exception:
                        continue
                if key_obj is None or not key_obj.get('private_key') or not (sa_email or key_obj.get('client_email')):
                    raise RuntimeError(
                        'EE_KEY_JSON is invalid. Paste the FULL contents of your Google Service Account '
                        '.json key file (starting with {"type": "service_account", ... "private_key": ...}), '
                        'not a numeric ID or partial value.'
                    )
                email = sa_email or key_obj['client_email']
                creds = ee.ServiceAccountCredentials(email, key_data=json.dumps(key_obj))
                ee.Initialize(credentials=creds, project=EE_PROJECT)
            else:
                try:
                    ee.Initialize(project=EE_PROJECT)
                except Exception:
                    ee.Initialize()
            _ee_initialized = True
            _ee_init_error = None
        except Exception as exc:
            _ee_init_error = str(exc)
            raise RuntimeError(
                f'Google Earth Engine initialization failed ({exc}). '
                'Run "earthengine authenticate" in your terminal and verify your EE project.'
            ) from exc


ELEV_THEMES = {
    'warm_terrain': ['#fff5b8', '#f5ce62', '#e49b3c', '#c66c22', '#8f3f0f', '#521502'],
    'hypsometric': [
        '#1b4f72', '#2874a6', '#2e86c1', '#48c9b0', '#52be80',
        '#f4d03f', '#eb984e', '#dc7633', '#ba4a00', '#7e5109', '#fdfefe'
    ],
    'viridis': ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'],
    'grayscale': ['#f8fafc', '#cbd5e1', '#64748b', '#1e293b', '#020617']
}

SLOPE_THEMES = {
    'green_yellow_red': ['#00e600', '#8cff00', '#ffff00', '#ff9900', '#ff0000'],
    'natural': [
        '#1a9850', '#66bd63', '#a6d96a', '#d9ef8b',
        '#fee08b', '#fdae61', '#f46d43', '#d73027', '#67001f'
    ],
    'plasma': ['#0d0887', '#7e03a8', '#cc4778', '#f89540', '#f0f921']
}

ELEV_PALETTE = ELEV_THEMES['warm_terrain']
SLOPE_PALETTE = SLOPE_THEMES['green_yellow_red']


def get_selected_dem(dem_choice, analysis_scale, aoi):
    """Load the chosen DEM and resample bilinearly to the target metric grid."""
    if dem_choice.startswith('GEM-15'):
        gem_col = ee.ImageCollection('projects/climate-and-sustainability/assets/gem-15_v1_1').select('dtm').filterBounds(aoi)
        if gem_col.size().getInfo() == 0:
            raise ValueError(
                'The selected AOI is outside GEM-15 (15m) coverage. '
                'Please choose Copernicus DEM, ALOS DEM, or NASADEM for this location.'
            )
        clip_pad = aoi.buffer(120, 1)
        return (
            gem_col.map(
                lambda img: img.clip(clip_pad).toFloat().resample('bilinear').reproject(crs='EPSG:3857', scale=analysis_scale)
            )
            .mosaic()
            .setDefaultProjection(crs='EPSG:3857', scale=analysis_scale)
            .rename('elevation')
        )
    if dem_choice == 'ALOS DEM (AW3D30 v4.1 - 30m)':
        alos_col = ee.ImageCollection('JAXA/ALOS/AW3D30/V4_1').select('DSM')
        alos_proj = alos_col.first().projection()
        base_dem = alos_col.mosaic().setDefaultProjection(alos_proj).unmask(0).rename('elevation')
    elif dem_choice == 'Copernicus DEM (GLO-30 2024_1 - 30m)':
        cop_col = ee.ImageCollection('COPERNICUS/DEM/GLO30_2024_1').select('DEM')
        cop_proj = cop_col.first().projection()
        base_dem = cop_col.mosaic().setDefaultProjection(cop_proj).unmask(0).rename('elevation')
    else:
        base_dem = ee.Image('NASA/NASADEM_HGT/001').select('elevation').unmask(0).rename('elevation')

    return (
        base_dem.toFloat()
        .resample('bilinear')
        .reproject(crs='EPSG:3857', scale=analysis_scale)
        .rename('elevation')
    )


def chaikin_smooth_ring(ring):
    ring = ee.List(ring)
    n = ring.size()

    def smooth_fn():
        p0_list = ring.slice(0, n.subtract(1))
        p1_list = ring.slice(1, n)
        pairs = p0_list.zip(p1_list)

        def interp_pair(pair):
            pair = ee.List(pair)
            p0 = ee.List(pair.get(0))
            p1 = ee.List(pair.get(1))
            x0, y0 = ee.Number(p0.get(0)), ee.Number(p0.get(1))
            x1, y1 = ee.Number(p1.get(0)), ee.Number(p1.get(1))
            q = ee.List([x0.multiply(0.75).add(x1.multiply(0.25)), y0.multiply(0.75).add(y1.multiply(0.25))])
            r = ee.List([x0.multiply(0.25).add(x1.multiply(0.75)), y0.multiply(0.25).add(y1.multiply(0.75))])
            return ee.List([q, r])

        new_pts = pairs.map(interp_pair)
        flat_pts = ee.List(new_pts).iterate(
            lambda qr, acc: ee.List(acc).cat(ee.List(qr)),
            ee.List([])
        )
        flat_pts = ee.List(flat_pts)
        return flat_pts.add(flat_pts.get(0))

    return ee.List(ee.Algorithms.If(n.lt(4), ring, smooth_fn()))


def extract_polygon_rings(geom):
    g_type = geom.type()
    coords = geom.coordinates()
    return ee.List(ee.Algorithms.If(
        g_type.compareTo('Polygon').eq(0),
        coords,
        ee.Algorithms.If(
            g_type.compareTo('MultiPolygon').eq(0),
            coords.iterate(lambda poly, acc: ee.List(acc).cat(ee.List(poly)), ee.List([])),
            ee.List([])
        )
    ))


def generate_smoothed_contours(dem_img, aoi, clean_levels, is_flat, area_sqm):
    """Generate smoothed solid contour lines (>= 50m length) from the resampled DEM."""
    smooth_kernel = ee.Kernel.gaussian(
        radius=30 if is_flat else 50,
        sigma=15 if is_flat else 25,
        units='meters'
    )
    smoothed_dem = dem_img.convolve(smooth_kernel).clip(aoi)

    vector_scale = 40 if area_sqm > 2e8 else (25 if area_sqm > 5e7 else (10 if area_sqm > 5e6 else 5))
    simp_tol = max(2, vector_scale * 0.5)
    interior_clip = aoi.buffer(-max(4, vector_scale * 0.6))

    level_list = ee.List(clean_levels)
    index_list = ee.List.sequence(0, level_list.size().subtract(1))

    def process_level(idx):
        idx = ee.Number(idx)
        level = ee.Number(level_list.get(idx))
        is_index = idx.mod(5).eq(0)

        slice_mask = smoothed_dem.gt(level).selfMask()
        vectors = slice_mask.reduceToVectors(
            geometry=aoi,
            scale=vector_scale,
            geometryType='polygon',
            eightConnected=True,
            bestEffort=True,
            maxPixels=int(1e10)
        ).filter(ee.Filter.gt('count', 3))

        def vector_to_lines(feat):
            simp_geom = feat.geometry().simplify(maxError=simp_tol)
            raw_rings = extract_polygon_rings(simp_geom)

            def ring_to_segments(ring):
                ring = ee.List(ring)
                valid_ring = ring.size().gte(3)
                smoothed = ee.List(ee.Algorithms.If(valid_ring, chaikin_smooth_ring(ring), ring))
                raw_line = ee.Geometry(ee.Algorithms.If(
                    valid_ring,
                    ee.Geometry.LineString(smoothed).intersection(interior_clip, 1),
                    ee.Geometry.Point([0, 0])
                ))

                r_type = raw_line.type()
                part_list = ee.List(ee.Algorithms.If(
                    r_type.compareTo('LineString').eq(0),
                    ee.List([raw_line]),
                    ee.Algorithms.If(
                        r_type.compareTo('MultiLineString').eq(0),
                        raw_line.geometries(),
                        ee.Algorithms.If(
                            r_type.compareTo('GeometryCollection').eq(0),
                            raw_line.geometries().map(
                                lambda g: ee.Algorithms.If(
                                    ee.Geometry(g).type().compareTo('LineString').eq(0),
                                    ee.Geometry(g),
                                    None
                                ),
                                True
                            ),
                            ee.List([])
                        )
                    )
                ))

                def build_seg_feature(part_obj):
                    seg = ee.Geometry(part_obj)
                    return ee.Feature(seg, {
                        'elevation': level,
                        'elev_label': ee.Number(level).format('%.1f').cat(' m'),
                        'is_index': is_index,
                        'length_m': seg.length(1)
                    })

                return part_list.map(build_seg_feature)

            return ee.FeatureCollection(raw_rings.map(ring_to_segments).flatten())

        # Remove contour segments shorter than 50 m
        return vectors.map(vector_to_lines).flatten().filter(ee.Filter.gte('length_m', 50))

    return ee.FeatureCollection(index_list.map(process_level)).flatten()


def render_solid_contour_raster(contours):
    minor_lines = contours.filter(ee.Filter.eq('is_index', 0))
    index_lines = contours.filter(ee.Filter.eq('is_index', 1))

    canvas = ee.Image().byte()
    minor_painted = canvas.paint(featureCollection=minor_lines, color=1, width=1)
    index_painted = canvas.paint(featureCollection=index_lines, color=2, width=2)

    combined = minor_painted.unmask(0).max(index_painted.unmask(0)).selfMask()
    return combined.visualize(min=1, max=2, palette=['#333333', '#000000'])


def _extract_contour_vectors(contours):
    """Extract simplified contour polyline coordinates and midpoints for crisp vector rendering."""
    sampled = contours.sort('length_m', False).limit(180)

    def vec_feat(f):
        geom = f.geometry().simplify(maxError=4)
        coords = geom.coordinates()
        return ee.Feature(None, {
            'elev': f.get('elevation'),
            'is_index': f.get('is_index'),
            'pts': coords
        })

    return sampled.map(vec_feat)


def process_aoi_workflow(payload):
    ensure_ee_initialized()

    geometry = payload.get('geometry')
    if not isinstance(geometry, dict) or not geometry.get('type'):
        raise ValueError('A valid GeoJSON geometry is required.')

    raw_geom = ee.Geometry(geometry)
    geom_type = geometry.get('type')
    if geom_type in ('Point', 'MultiPoint', 'LineString', 'MultiLineString'):
        buffer_m = float(payload.get('bufferMeters') or 500)
        buffer_m = max(50.0, min(25000.0, buffer_m))
        aoi = raw_geom.buffer(buffer_m, 1)
    else:
        aoi = raw_geom

    dem_choice = payload.get('demChoice', 'Copernicus DEM (GLO-30 2024_1 - 30m)')
    int_choice = payload.get('intervalChoice', 'Auto (Smart Terrain Interval)')
    grid_choice = str(payload.get('gridChoice', 'auto')).lower()
    elev_theme = payload.get('elevTheme', 'warm_terrain')
    slope_theme = payload.get('slopeTheme', 'green_yellow_red')

    elev_palette = ELEV_THEMES.get(elev_theme, ELEV_THEMES['warm_terrain'])
    slope_palette = SLOPE_THEMES.get(slope_theme, SLOPE_THEMES['green_yellow_red'])

    area_sqm = aoi.area(1).getInfo() or 0.0
    if area_sqm < 10.0:
        raise ValueError('AOI area is too small or invalid. Please draw a valid polygon, line, or point.')

    area_sqkm = area_sqm / 1e6
    if area_sqkm > MAX_AOI_SQKM:
        raise ValueError(
            f'AOI area is {area_sqkm:.1f} sq.km, which exceeds the {int(MAX_AOI_SQKM)} sq.km '
            'interactive processing limit. Please draw a smaller study area.'
        )

    # Safe minimum grid scale based on area so Earth Engine exports remain fast and bounded.
    min_safe_scale = (
        1 if area_sqm <= 4e6
        else (2 if area_sqm <= 1.2e7
              else (5 if area_sqm <= 4e7
                    else (10 if area_sqm <= 1.5e8 else 30)))
    )
    if grid_choice in ('1', '2', '5', '10', '30'):
        analysis_scale = max(int(grid_choice), min_safe_scale)
    else:
        analysis_scale = min_safe_scale

    dem_grid = get_selected_dem(dem_choice, analysis_scale, aoi)
    clipped_dem = dem_grid.clip(aoi).rename('elevation')
    slope_grid = ee.Terrain.slope(dem_grid).clip(aoi).rename('slope')
    stack_grid = clipped_dem.addBands(slope_grid)

    bounds = aoi.bounds(1)
    stats_info = ee.Dictionary({
        'bCoords': bounds.coordinates().get(0),
        'pStats': stack_grid.reduceRegion(
            reducer=ee.Reducer.percentile([2, 98]).combine(
                reducer2=ee.Reducer.minMax(),
                sharedInputs=True
            ),
            geometry=aoi,
            scale=analysis_scale,
            bestEffort=True,
            maxPixels=int(1e9)
        )
    }).getInfo()

    b_coords = stats_info['bCoords']
    xmin, ymin = b_coords[0][0], b_coords[0][1]
    xmax, ymax = b_coords[2][0], b_coords[2][1]
    s = stats_info['pStats'] or {}
    if s.get('elevation_min') is None or s.get('elevation_max') is None:
        raise ValueError(
            f'No valid elevation pixels found for "{dem_choice}" inside this AOI. '
            'Please try another dataset (e.g., Copernicus DEM) or another location.'
        )

    elev_min = s.get('elevation_min')
    elev_max = s.get('elevation_max')
    if elev_max <= elev_min:
        elev_max = elev_min + 1.0

    slope_min = s.get('slope_min') if s.get('slope_min') is not None else 0.0
    slope_max = s.get('slope_p98') if s.get('slope_p98') is not None else 30.0
    if slope_max <= slope_min:
        slope_max = slope_min + 5.0

    relief = elev_max - elev_min
    if int_choice.startswith('0.5 m'):
        interval = 0.5
    elif int_choice.startswith('1 m'):
        interval = 1.0
    elif int_choice.startswith('2 m'):
        interval = 2.0
    elif int_choice.startswith('5 m'):
        interval = 5.0
    elif int_choice.startswith('10 m'):
        interval = 10.0
    elif int_choice.startswith('20 m'):
        interval = 20.0
    elif int_choice.startswith('50 m'):
        interval = 50.0
    else:
        if relief <= 8:
            interval = 0.5
        elif relief <= 20:
            interval = 1.0
        elif relief <= 50:
            interval = 2.0
        elif relief <= 120:
            interval = 5.0
        elif relief <= 300:
            interval = 10.0
        elif relief <= 800:
            interval = 25.0
        else:
            interval = 50.0

    start_elev = math.ceil(elev_min / interval) * interval
    end_elev = math.floor(elev_max / interval) * interval
    clean_levels = []
    z = start_elev
    while z <= end_elev + 1e-6:
        clean_levels.append(round(z, 2))
        z += interval
    if not clean_levels:
        clean_levels.append(round((elev_min + elev_max) / 2.0, 2))
    if len(clean_levels) > 45:
        step_mult = math.ceil(len(clean_levels) / 45.0)
        clean_levels = [v for i, v in enumerate(clean_levels) if i % step_mult == 0]

    is_flat = (relief <= 15 or interval <= 2)
    contours = generate_smoothed_contours(dem_grid, aoi, clean_levels, is_flat, area_sqm)
    solid_contour_raster = render_solid_contour_raster(contours)

    elev_vis = {'min': elev_min, 'max': elev_max, 'palette': elev_palette}
    slope_vis = {'min': slope_min, 'max': slope_max, 'palette': slope_palette}

    aoi_outline = ee.Image().byte().paint(ee.FeatureCollection([ee.Feature(aoi)]), 1, 2).visualize(palette=['#000000'])
    elev_only_img = clipped_dem.visualize(**elev_vis)
    elev_with_contours = clipped_dem.visualize(**elev_vis).blend(solid_contour_raster)
    slope_only_img = slope_grid.visualize(**slope_vis)
    slope_with_contours = slope_grid.visualize(**slope_vis).blend(solid_contour_raster)
    contours_only_img = solid_contour_raster

    thumb_params = {'region': bounds, 'dimensions': 1200, 'format': 'png', 'crs': 'EPSG:3857'}
    elev_url = elev_with_contours.getThumbURL(thumb_params)
    elev_clean_url = elev_only_img.getThumbURL(thumb_params)
    slope_url = slope_only_img.getThumbURL(thumb_params)
    slope_contours_url = slope_with_contours.getThumbURL(thumb_params)
    contours_only_url = contours_only_img.getThumbURL(thumb_params)
    aoi_outline_url = aoi_outline.getThumbURL(thumb_params)

    contour_meta = ee.Dictionary({
        'count': contours.size(),
        'vectors': _extract_contour_vectors(contours).toList(180).map(
            lambda f: ee.Feature(f).toDictionary(['elev', 'is_index', 'pts'])
        )
    }).getInfo()

    contour_count = int(contour_meta.get('count') or 0)
    raw_vecs = contour_meta.get('vectors') or []
    def _extract_line_parts(coords_obj):
        if not isinstance(coords_obj, list) or not coords_obj:
            return []
        first = coords_obj[0]
        if isinstance(first, (list, tuple)) and first and isinstance(first[0], (int, float)):
            return [coords_obj]
        parts = []
        for sub in coords_obj:
            parts.extend(_extract_line_parts(sub))
        return parts

    contour_vectors = []
    contour_labels = []
    for item in raw_vecs:
        is_idx = item.get('is_index') == 1
        elev_val = item.get('elev')
        for part in _extract_line_parts(item.get('pts') or []):
            if len(part) < 2:
                continue
            rounded_pts = [[round(float(p[0]), 6), round(float(p[1]), 6)] for p in part if len(p) >= 2]
            if len(rounded_pts) < 2:
                continue
            contour_vectors.append({
                'elev': elev_val,
                'isIndex': is_idx,
                'pts': rounded_pts
            })
            if len(contour_labels) < 70:
                mid = rounded_pts[len(rounded_pts) // 2]
                contour_labels.append({
                    'lon': mid[0],
                    'lat': mid[1],
                    'elev': elev_val,
                    'isIndex': is_idx
                })

    export_scale = analysis_scale
    aoi_fc = ee.FeatureCollection([ee.Feature(aoi, {'name': 'AOI', 'area_sqkm': round(area_sqkm, 3)})])

    downloads = {
        'elevPng': elev_url,
        'elevCleanPng': elev_clean_url,
        'slopePng': slope_url,
        'slopeContoursPng': slope_contours_url,
        'contoursOnlyPng': contours_only_url
    }

    def safe_url(fn):
        try:
            return fn()
        except Exception:
            return None

    downloads['demTiff'] = safe_url(lambda: clipped_dem.getDownloadURL({
        'name': f'DEM_{export_scale}m_Grid', 'bands': ['elevation'], 'region': bounds, 'scale': export_scale, 'format': 'GEO_TIFF'
    }))
    downloads['slopeTiff'] = safe_url(lambda: slope_grid.getDownloadURL({
        'name': f'Slope_{export_scale}m_Grid', 'bands': ['slope'], 'region': bounds, 'scale': export_scale, 'format': 'GEO_TIFF'
    }))
    if contour_count > 0:
        downloads['contoursShp'] = safe_url(lambda: contours.getDownloadURL(
            filetype='SHP', selectors=['elevation', 'elev_label', 'is_index', 'length_m'], filename='Solid_Contours_50m'
        ))
        downloads['contoursGeojson'] = safe_url(lambda: contours.getDownloadURL(
            filetype='geojson', selectors=['elevation', 'elev_label', 'is_index', 'length_m'], filename='Solid_Contours_50m'
        ))
        downloads['contoursKml'] = safe_url(lambda: contours.getDownloadURL(
            filetype='kml', selectors=['elevation', 'elev_label', 'is_index', 'length_m'], filename='Solid_Contours_50m'
        ))
        downloads['contoursCsv'] = safe_url(lambda: contours.getDownloadURL(
            filetype='csv', selectors=['elevation', 'elev_label', 'is_index', 'length_m'], filename='Solid_Contours_50m'
        ))
    else:
        downloads['contoursShp'] = None
        downloads['contoursGeojson'] = None
        downloads['contoursKml'] = None
        downloads['contoursCsv'] = None

    downloads['aoiGeojson'] = safe_url(lambda: aoi_fc.getDownloadURL(
        filetype='geojson', selectors=['name', 'area_sqkm'], filename='AOI_Boundary'
    ))

    return {
        'demSource': f'{dem_choice} ({analysis_scale}m Grid)',
        'analysisGridM': analysis_scale,
        'exportGridM': export_scale,
        'bbox': [round(xmin, 6), round(ymin, 6), round(xmax, 6), round(ymax, 6)],
        'areaSqKm': round(area_sqkm, 2),
        'areaSqM': round(area_sqm, 2),
        'zMin': round(elev_min, 2),
        'zMax': round(elev_max, 2),
        'sMin': round(slope_min, 2),
        'sMax': round(slope_max, 2),
        'elevPalette': elev_palette,
        'slopePalette': slope_palette,
        'interval': interval,
        'contourCount': contour_count,
        'elevUrl': elev_url,
        'elevCleanUrl': elev_clean_url,
        'slopeUrl': slope_url,
        'slopeContoursUrl': slope_contours_url,
        'contoursOnlyUrl': contours_only_url,
        'aoiOutlineUrl': aoi_outline_url,
        'contourVectors': contour_vectors,
        'contourLabels': contour_labels,
        'downloads': downloads
    }


def _combine_geometries(geoms):
    geoms = [g for g in geoms if g]
    if not geoms:
        raise ValueError('No supported geometries found in uploaded file.')
    if len(geoms) == 1:
        return geoms[0]
    return {'type': 'GeometryCollection', 'geometries': geoms}


def _validate_lon_lat(lon, lat):
    if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
        raise ValueError(
            f'Coordinates ({lon:.2f}, {lat:.2f}) are outside WGS 84 Lat/Lon bounds. '
            'Please export or reproject your file to EPSG:4326 (WGS 84).'
        )


def _parse_kml_bytes(kml_bytes):
    root = ET.fromstring(kml_bytes)

    def local_tag(el):
        return el.tag.split('}')[-1] if '}' in el.tag else el.tag

    def parse_coords_text(txt):
        pts = []
        for token in (txt or '').strip().split():
            parts = token.split(',')
            if len(parts) >= 2:
                lon, lat = float(parts[0]), float(parts[1])
                _validate_lon_lat(lon, lat)
                pts.append([round(lon, 6), round(lat, 6)])
        return pts

    geoms = []
    for elem in root.iter():
        tag = local_tag(elem)
        if tag == 'Polygon':
            rings = []
            for child in elem.iter():
                ctag = local_tag(child)
                if ctag in ('outerBoundaryIs', 'innerBoundaryIs'):
                    coord_el = next((c for c in child.iter() if local_tag(c) == 'coordinates'), None)
                    if coord_el is not None and coord_el.text:
                        ring = parse_coords_text(coord_el.text)
                        if len(ring) >= 3:
                            if ring[0] != ring[-1]:
                                ring.append(ring[0])
                            if ctag == 'outerBoundaryIs':
                                rings.insert(0, ring)
                            else:
                                rings.append(ring)
            if rings:
                geoms.append({'type': 'Polygon', 'coordinates': rings})
        elif tag == 'LineString':
            coord_el = next((c for c in elem.iter() if local_tag(c) == 'coordinates'), None)
            if coord_el is not None and coord_el.text:
                pts = parse_coords_text(coord_el.text)
                if len(pts) >= 2:
                    geoms.append({'type': 'LineString', 'coordinates': pts})
        elif tag == 'Point':
            coord_el = next((c for c in elem.iter() if local_tag(c) == 'coordinates'), None)
            if coord_el is not None and coord_el.text:
                pts = parse_coords_text(coord_el.text)
                if pts:
                    geoms.append({'type': 'Point', 'coordinates': pts[0]})
    return _combine_geometries(geoms)


def _parse_csv_bytes(csv_bytes, csv_mode='auto'):
    text = csv_bytes.decode('utf-8-sig', errors='replace').strip()
    if not text:
        raise ValueError('CSV file is empty.')

    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if not rows:
        raise ValueError('CSV file contains no coordinate rows.')

    header = [c.strip().lower() for c in rows[0]]
    lat_keys = {'lat', 'latitude', 'y', 'lat_dd', 'northing'}
    lon_keys = {'lon', 'lng', 'long', 'longitude', 'x', 'lon_dd', 'easting'}

    lat_idx = next((i for i, h in enumerate(header) if h in lat_keys), None)
    lon_idx = next((i for i, h in enumerate(header) if h in lon_keys), None)
    data_rows = rows[1:] if (lat_idx is not None and lon_idx is not None) else rows

    if lat_idx is None or lon_idx is None:
        # Try detecting numeric columns automatically (skipping non-numeric header if present)
        try:
            float(rows[0][0])
            float(rows[0][1])
            data_rows = rows
        except (ValueError, IndexError):
            data_rows = rows[1:]
        lon_idx, lat_idx = 0, 1

    pts = []
    for row in data_rows:
        if len(row) <= max(lat_idx, lon_idx):
            continue
        try:
            lat = float(row[lat_idx].strip())
            lon = float(row[lon_idx].strip())
        except ValueError:
            continue
        _validate_lon_lat(lon, lat)
        pts.append([round(lon, 6), round(lat, 6)])

    if not pts:
        raise ValueError('Could not extract valid latitude/longitude coordinates from CSV.')

    if len(pts) == 1 or csv_mode == 'point':
        return {'type': 'Point', 'coordinates': pts[0]} if len(pts) == 1 else {'type': 'MultiPoint', 'coordinates': pts}
    if len(pts) == 2 or csv_mode == 'line':
        return {'type': 'LineString', 'coordinates': pts}
    ring = list(pts)
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return {'type': 'Polygon', 'coordinates': [ring]}


def _ring_signed_area(ring):
    area = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        area += (x1 * y2 - x2 * y1)
    return 0.5 * area


def _parse_shp_bytes(shp_bytes):
    if len(shp_bytes) < 100 or struct.unpack('>i', shp_bytes[0:4])[0] != 9994:
        raise ValueError('Invalid Shapefile (.shp) header.')

    geoms = []
    pos = 100
    total_len = len(shp_bytes)
    while pos + 8 <= total_len:
        _rec_num, content_words = struct.unpack('>2i', shp_bytes[pos:pos + 8])
        pos += 8
        rec_end = pos + content_words * 2
        if rec_end > total_len or content_words < 2:
            break
        shape_type = struct.unpack('<i', shp_bytes[pos:pos + 4])[0]

        if shape_type in (1, 11, 21):  # Point / PointZ / PointM
            x, y = struct.unpack('<2d', shp_bytes[pos + 4:pos + 20])
            _validate_lon_lat(x, y)
            geoms.append({'type': 'Point', 'coordinates': [round(x, 6), round(y, 6)]})
        elif shape_type in (8, 18, 28):  # MultiPoint
            num_pts = struct.unpack('<i', shp_bytes[pos + 36:pos + 40])[0]
            pts = []
            p_off = pos + 40
            for i in range(num_pts):
                x, y = struct.unpack('<2d', shp_bytes[p_off + i * 16:p_off + (i + 1) * 16])
                _validate_lon_lat(x, y)
                pts.append([round(x, 6), round(y, 6)])
            if pts:
                geoms.append({'type': 'MultiPoint', 'coordinates': pts})
        elif shape_type in (3, 5, 13, 15, 23, 25):  # PolyLine / Polygon (+Z/M)
            num_parts, num_pts = struct.unpack('<2i', shp_bytes[pos + 36:pos + 44])
            parts_off = pos + 44
            parts = list(struct.unpack(f'<{num_parts}i', shp_bytes[parts_off:parts_off + 4 * num_parts]))
            pts_off = parts_off + 4 * num_parts
            all_pts = []
            for i in range(num_pts):
                x, y = struct.unpack('<2d', shp_bytes[pts_off + i * 16:pts_off + (i + 1) * 16])
                _validate_lon_lat(x, y)
                all_pts.append([round(x, 6), round(y, 6)])
            rings = []
            for idx_p, start_i in enumerate(parts):
                end_i = parts[idx_p + 1] if idx_p + 1 < num_parts else num_pts
                seg = all_pts[start_i:end_i]
                if seg:
                    rings.append(seg)
            is_poly = shape_type in (5, 15, 25)
            if is_poly and rings:
                # Group clockwise outer rings with subsequent counter-clockwise holes
                polygons = []
                for ring in rings:
                    if len(ring) < 3:
                        continue
                    if ring[0] != ring[-1]:
                        ring.append(ring[0])
                    if _ring_signed_area(ring) < 0 or not polygons:
                        polygons.append([ring])
                    else:
                        polygons[-1].append(ring)
                if len(polygons) == 1:
                    geoms.append({'type': 'Polygon', 'coordinates': polygons[0]})
                elif len(polygons) > 1:
                    geoms.append({'type': 'MultiPolygon', 'coordinates': polygons})
            elif rings:
                if len(rings) == 1:
                    geoms.append({'type': 'LineString', 'coordinates': rings[0]})
                else:
                    geoms.append({'type': 'MultiLineString', 'coordinates': rings})
        pos = rec_end
    return _combine_geometries(geoms)


def parse_uploaded_aoi(payload):
    filename = (payload.get('filename') or '').lower()
    b64 = payload.get('contentBase64') or ''
    csv_mode = payload.get('csvMode') or 'auto'
    if not b64:
        raise ValueError('No file content uploaded.')
    raw_bytes = base64.b64decode(b64)

    if filename.endswith(('.geojson', '.json')):
        gj = json.loads(raw_bytes.decode('utf-8-sig'))
        if gj.get('type') == 'Feature':
            geom = gj.get('geometry')
        elif gj.get('type') == 'FeatureCollection':
            geom = _combine_geometries([f.get('geometry') for f in (gj.get('features') or []) if f])
        else:
            geom = gj
        if not geom or not geom.get('type'):
            raise ValueError('No valid geometry found in GeoJSON.')
        return geom, f'GeoJSON ({os.path.basename(filename)})'

    if filename.endswith('.kml'):
        return _parse_kml_bytes(raw_bytes), f'KML ({os.path.basename(filename)})'

    if filename.endswith('.kmz'):
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            kml_name = next((n for n in zf.namelist() if n.lower().endswith('.kml')), None)
            if not kml_name:
                raise ValueError('KMZ archive does not contain a .kml file.')
            return _parse_kml_bytes(zf.read(kml_name)), f'KMZ ({os.path.basename(filename)})'

    if filename.endswith('.csv'):
        return _parse_csv_bytes(raw_bytes, csv_mode), f'CSV ({os.path.basename(filename)})'

    if filename.endswith('.shp'):
        return _parse_shp_bytes(raw_bytes), f'Shapefile ({os.path.basename(filename)})'

    if filename.endswith('.zip'):
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            shp_name = next((n for n in zf.namelist() if n.lower().endswith('.shp')), None)
            if not shp_name:
                raise ValueError('ZIP archive does not contain a .shp Shapefile.')
            return _parse_shp_bytes(zf.read(shp_name)), f'Shapefile ZIP ({os.path.basename(filename)})'

    raise ValueError('Unsupported file type. Upload GeoJSON, KML/KMZ, CSV, or Shapefile (.zip / .shp).')


TILE_PROVIDERS = {
    'satellite': 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    'esri_places': 'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}',
    'esri_roads': 'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}',
    'google_hybrid': 'https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}',
    'topo': 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}'
}


class WebGISHandler(BaseHTTPRequestHandler):
    def _send_json(self, status_code, obj):
        body = json.dumps(obj).encode('utf-8')
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ('/', '/index.html'):
            html_path = os.path.join(BASE_DIR, 'index.html')
            with open(html_path, 'rb') as f:
                content = f.read()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)
        elif self.path.split('?')[0] == '/study_area_map.js':
            js_path = os.path.join(BASE_DIR, 'study_area_map.js')
            if not os.path.exists(js_path):
                self.send_error(404, 'study_area_map.js not found')
                return
            with open(js_path, 'rb') as f:
                content = f.read()
            self.send_response(200)
            self.send_header('Content-Type', 'application/javascript; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)
        elif self.path == '/assets/terradrift-logo.jpg':
            logo_path = os.path.join(BASE_DIR, 'assets', 'terradrift-logo.jpg')
            if not os.path.exists(logo_path):
                self.send_error(404, 'Logo not found')
                return
            with open(logo_path, 'rb') as f:
                content = f.read()
            self.send_response(200)
            self.send_header('Content-Type', 'image/jpeg')
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'public, max-age=86400')
            self.end_headers()
            self.wfile.write(content)
        elif self.path == '/api/health':
            self._send_json(200, {
                'ok': True,
                'eeAvailable': ee is not None,
                'eeInitialized': _ee_initialized,
                'project': EE_PROJECT,
                'error': _ee_init_error
            })
        elif self.path.startswith('/api/tile/'):
            m = re.match(r'^/api/tile/(satellite|esri_places|esri_roads|google_hybrid|topo)/(\d+)/(\d+)/(\d+)(?:\.\w+)?$', self.path.split('?')[0])
            if not m:
                self.send_error(400, 'Invalid tile path')
                return
            style, z, x, y = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
            max_idx = 1 << z
            if not (0 <= z <= 19 and 0 <= x < max_idx and 0 <= y < max_idx):
                self.send_error(400, 'Tile coordinates out of range')
                return
            tile_url = TILE_PROVIDERS[style].format(z=z, x=x, y=y)
            last_exc = None
            tile_bytes = None
            ctype = 'image/jpeg'
            for attempt in range(2):
                try:
                    req = urllib.request.Request(tile_url, headers={'User-Agent': 'TerraDrift/2.0'})
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        tile_bytes = resp.read()
                        ctype = resp.headers.get('Content-Type', 'image/jpeg')
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
            if tile_bytes is not None:
                self.send_response(200)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(tile_bytes)))
                self.send_header('Cache-Control', 'public, max-age=86400')
                self.end_headers()
                self.wfile.write(tile_bytes)
            else:
                self.send_error(502, f'Tile fetch failed: {last_exc}')
        else:
            self.send_error(404, 'Not Found')

    def do_POST(self):
        if self.path == '/api/process':
            try:
                content_len = int(self.headers.get('Content-Length', 0))
                if content_len <= 0:
                    raise ValueError('Empty request body')
                raw = self.rfile.read(content_len).decode('utf-8')
                payload = json.loads(raw)
                result = process_aoi_workflow(payload)
                self._send_json(200, {'ok': True, 'data': result})
            except ValueError as exc:
                self._send_json(400, {'ok': False, 'error': str(exc)})
            except Exception as exc:
                traceback.print_exc()
                self._send_json(500, {'ok': False, 'error': str(exc)})
        elif self.path == '/api/parse-aoi':
            try:
                content_len = int(self.headers.get('Content-Length', 0))
                if content_len <= 0:
                    raise ValueError('Empty request body')
                raw = self.rfile.read(content_len).decode('utf-8')
                payload = json.loads(raw)
                geometry, summary = parse_uploaded_aoi(payload)
                self._send_json(200, {'ok': True, 'geometry': geometry, 'summary': summary})
            except ValueError as exc:
                self._send_json(400, {'ok': False, 'error': str(exc)})
            except Exception as exc:
                traceback.print_exc()
                self._send_json(500, {'ok': False, 'error': str(exc)})
        elif self.path == '/api/study-area-boundaries':
            try:
                content_len = int(self.headers.get('Content-Length', 0))
                if content_len <= 0:
                    raise ValueError('Empty request body')
                raw = self.rfile.read(content_len).decode('utf-8')
                payload = json.loads(raw)
                data = resolve_study_area_boundaries(
                    payload, ee_module=ee, ee_initialized=_ee_initialized
                )
                self._send_json(200, {'ok': True, 'data': data})
            except ValueError as exc:
                self._send_json(400, {'ok': False, 'error': str(exc)})
            except Exception as exc:
                traceback.print_exc()
                self._send_json(500, {'ok': False, 'error': str(exc)})
        elif self.path == '/api/parse-boundary-override':
            try:
                content_len = int(self.headers.get('Content-Length', 0))
                if content_len <= 0:
                    raise ValueError('Empty request body')
                raw = self.rfile.read(content_len).decode('utf-8')
                payload = json.loads(raw)
                fc, summary = parse_boundary_override(payload)
                self._send_json(200, {'ok': True, 'featureCollection': fc, 'summary': summary})
            except ValueError as exc:
                self._send_json(400, {'ok': False, 'error': str(exc)})
            except Exception as exc:
                traceback.print_exc()
                self._send_json(500, {'ok': False, 'error': str(exc)})
        elif self.path == '/api/parse-context-points':
            try:
                content_len = int(self.headers.get('Content-Length', 0))
                if content_len <= 0:
                    raise ValueError('Empty request body')
                raw = self.rfile.read(content_len).decode('utf-8')
                payload = json.loads(raw)
                parsed, summary = parse_context_points(payload)
                self._send_json(200, {'ok': True, 'data': parsed, 'summary': summary})
            except ValueError as exc:
                self._send_json(400, {'ok': False, 'error': str(exc)})
            except Exception as exc:
                traceback.print_exc()
                self._send_json(500, {'ok': False, 'error': str(exc)})
        else:
            self.send_error(404, 'Not Found')


def _warmup_ee():
    try:
        ensure_ee_initialized()
        print(f'Google Earth Engine ready (project: {EE_PROJECT}).')
    except Exception as exc:
        print(f'Warning: GEE background init failed: {exc}')


if __name__ == '__main__':
    port = int(os.environ.get('PORT', '8000'))
    host = os.environ.get('HOST', '0.0.0.0' if os.environ.get('RENDER') or os.environ.get('RAILWAY_ENVIRONMENT') or os.environ.get('K_SERVICE') else '127.0.0.1')
    server = ThreadingHTTPServer((host, port), WebGISHandler)
    threading.Thread(target=_warmup_ee, daemon=True).start()
    print(f'TerraDrift Server running at: http://{host}:{port}/')
    server.serve_forever()
