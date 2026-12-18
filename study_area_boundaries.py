"""
Backend boundary resolution, simplification, caching, and file parsing
for TerraDrift's Study Area Map generator.

Uses Python standard library only so Render deployments remain lightweight and
"Generate Study Area Map Only (Skip DEM)" works without requiring Earth Engine.
"""

from collections import OrderedDict
import csv
import gc
import gzip
import io
import json
import math
import os
import struct
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile

CACHE_DIR = os.path.join(tempfile.gettempdir(), 'terradrift_boundaries_cache')
WORLD_ATLAS_110M_URL = 'https://cdn.jsdelivr.net/npm/world-atlas@2/countries-110m.json'
GEOBOUNDARIES_API_TMPL = 'https://www.geoboundaries.org/api/current/gbOpen/{iso3}/{level}/'
GEOBOUNDARIES_CREDIT = 'geoBoundaries — www.geoboundaries.org'

_MEMORY_CACHE_MAX = 8
_MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024  # 25 MB cap keeps Render free tier (512 MB RAM) safe from OOM 502s
_memory_cache = OrderedDict()
_cache_lock = threading.Lock()

# ISO 3166-1 numeric (3-digit string) -> ISO 3166-1 alpha-3
ISO_NUM_TO_ALPHA3 = {
    '004': 'AFG', '008': 'ALB', '012': 'DZA', '016': 'ASM', '020': 'AND',
    '024': 'AGO', '028': 'ATG', '031': 'AZE', '032': 'ARG', '036': 'AUS',
    '040': 'AUT', '044': 'BHS', '048': 'BHR', '050': 'BGD', '051': 'ARM',
    '052': 'BRB', '056': 'BEL', '060': 'BMU', '064': 'BTN', '068': 'BOL',
    '070': 'BIH', '072': 'BWA', '076': 'BRA', '084': 'BLZ', '090': 'SLB',
    '092': 'VGB', '096': 'BRN', '100': 'BGR', '104': 'MMR', '108': 'BDI',
    '112': 'BLR', '116': 'KHM', '120': 'CMR', '124': 'CAN', '132': 'CPV',
    '136': 'CYM', '140': 'CAF', '144': 'LKA', '148': 'TCD', '152': 'CHL',
    '156': 'CHN', '158': 'TWN', '170': 'COL', '174': 'COM', '178': 'COG',
    '180': 'COD', '184': 'COK', '188': 'CRI', '191': 'HRV', '192': 'CUB',
    '196': 'CYP', '203': 'CZE', '204': 'BEN', '208': 'DNK', '212': 'DMA',
    '214': 'DOM', '218': 'ECU', '222': 'SLV', '226': 'GNQ', '231': 'ETH',
    '232': 'ERI', '233': 'EST', '234': 'FRO', '238': 'FLK', '242': 'FJI',
    '246': 'FIN', '250': 'FRA', '254': 'GUF', '258': 'PYF', '260': 'ATF',
    '262': 'DJI', '266': 'GAB', '268': 'GEO', '270': 'GMB', '275': 'PSE',
    '276': 'DEU', '288': 'GHA', '296': 'KIR', '300': 'GRC', '304': 'GRL',
    '308': 'GRD', '316': 'GUM', '320': 'GTM', '324': 'GIN', '328': 'GUY',
    '332': 'HTI', '340': 'HND', '344': 'HKG', '348': 'HUN', '352': 'ISL',
    '356': 'IND', '360': 'IDN', '364': 'IRN', '368': 'IRQ', '372': 'IRL',
    '376': 'ISR', '380': 'ITA', '384': 'CIV', '388': 'JAM', '392': 'JPN',
    '398': 'KAZ', '400': 'JOR', '404': 'KEN', '408': 'PRK', '410': 'KOR',
    '414': 'KWT', '417': 'KGZ', '418': 'LAO', '422': 'LBN', '426': 'LSO',
    '428': 'LVA', '430': 'LBR', '434': 'LBY', '438': 'LIE', '440': 'LTU',
    '442': 'LUX', '450': 'MDG', '454': 'MWI', '458': 'MYS', '462': 'MDV',
    '466': 'MLI', '470': 'MLT', '478': 'MRT', '480': 'MUS', '484': 'MEX',
    '492': 'MCO', '496': 'MNG', '498': 'MDA', '499': 'MNE', '504': 'MAR',
    '508': 'MOZ', '512': 'OMN', '516': 'NAM', '520': 'NRU', '524': 'NPL',
    '528': 'NLD', '531': 'CUW', '533': 'ABW', '540': 'NCL', '548': 'VUT',
    '554': 'NZL', '558': 'NIC', '562': 'NER', '566': 'NGA', '578': 'NOR',
    '580': 'MNP', '583': 'FSM', '584': 'MHL', '585': 'PLW', '586': 'PAK',
    '591': 'PAN', '598': 'PNG', '600': 'PRY', '604': 'PER', '608': 'PHL',
    '616': 'POL', '620': 'PRT', '624': 'GNB', '626': 'TLS', '630': 'PRI',
    '634': 'QAT', '642': 'ROU', '643': 'RUS', '646': 'RWA', '659': 'KNA',
    '662': 'LCA', '670': 'VCT', '674': 'SMR', '678': 'STP', '682': 'SAU',
    '686': 'SEN', '688': 'SRB', '690': 'SYC', '694': 'SLE', '702': 'SGP',
    '703': 'SVK', '704': 'VNM', '705': 'SVN', '706': 'SOM', '710': 'ZAF',
    '716': 'ZWE', '724': 'ESP', '728': 'SSD', '729': 'SDN', '732': 'ESH',
    '740': 'SUR', '748': 'SWZ', '752': 'SWE', '756': 'CHE', '760': 'SYR',
    '762': 'TJK', '764': 'THA', '768': 'TGO', '776': 'TON', '780': 'TTO',
    '784': 'ARE', '788': 'TUN', '792': 'TUR', '795': 'TKM', '798': 'TUV',
    '800': 'UGA', '804': 'UKR', '807': 'MKD', '818': 'EGY', '826': 'GBR',
    '834': 'TZA', '840': 'USA', '854': 'BFA', '858': 'URY', '860': 'UZB',
    '862': 'VEN', '876': 'WLF', '882': 'WSM', '887': 'YEM', '894': 'ZMB',
    '-99': 'UNK',
}

COUNTRY_NAME_FALLBACK_ISO3 = {
    'kosovo': 'XKX',
    'somaliland': 'SOM',
    'n. cyprus': 'CYP',
    'taiwan': 'TWN',
    'united states of america': 'USA',
    'united kingdom': 'GBR',
    'india': 'IND',
    'switzerland': 'CHE',
}


def _ensure_cache_dir():
    os.makedirs(CACHE_DIR, exist_ok=True)


def _mem_get(key):
    with _cache_lock:
        if key in _memory_cache:
            _memory_cache.move_to_end(key)
            return _memory_cache[key]
    return None


def _mem_set(key, value):
    with _cache_lock:
        _memory_cache[key] = value
        _memory_cache.move_to_end(key)
        while len(_memory_cache) > _MEMORY_CACHE_MAX:
            _memory_cache.popitem(last=False)


def _http_get_json(url, timeout=25, max_bytes=_MAX_DOWNLOAD_BYTES):
    req = urllib.request.Request(
        url,
        headers={
            'User-Agent': 'TerraDrift/2.0',
            'Accept-Encoding': 'gzip',
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        cl = resp.headers.get('Content-Length')
        if max_bytes and cl and cl.isdigit() and int(cl) > max_bytes:
            raise RuntimeError(
                f'Boundary GeoJSON too large ({int(cl) / 1048576:.1f} MB > {max_bytes / 1048576:.0f} MB limit); skipping to avoid server memory timeout.'
            )
        chunks = []
        total = 0
        while True:
            chunk = resp.read(262144)
            if not chunk:
                break
            total += len(chunk)
            if max_bytes and total > max_bytes:
                raise RuntimeError(
                    f'Boundary GeoJSON exceeded {max_bytes / 1048576:.0f} MB limit; skipping to avoid server memory timeout.'
                )
            chunks.append(chunk)
        data = b''.join(chunks)
        del chunks
        if (resp.headers.get('Content-Encoding') or '').lower() == 'gzip':
            data = gzip.decompress(data)
    text = data.decode('utf-8', errors='replace')
    del data
    return json.loads(text)


def _iter_coords(geom):
    if not isinstance(geom, dict):
        return
    gtype = geom.get('type')
    if gtype == 'GeometryCollection':
        for g in geom.get('geometries') or []:
            yield from _iter_coords(g)
        return
    coords = geom.get('coordinates')
    if coords is None:
        return

    def walk(obj):
        if isinstance(obj, (list, tuple)) and obj:
            if isinstance(obj[0], (int, float)) and len(obj) >= 2:
                yield (float(obj[0]), float(obj[1]))
            else:
                for item in obj:
                    yield from walk(item)

    yield from walk(coords)


def compute_geometry_bbox_and_centroid(geom, buffer_m=500.0):
    pts = list(_iter_coords(geom))
    if not pts:
        raise ValueError('AOI geometry contains no valid coordinates.')

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    cx = (xmin + xmax) / 2.0
    cy = (ymin + ymax) / 2.0

    gtype = (geom or {}).get('type')
    if gtype in ('Point', 'MultiPoint', 'LineString', 'MultiLineString') or (xmax - xmin < 1e-6 and ymax - ymin < 1e-6):
        buf = max(50.0, min(25000.0, float(buffer_m or 500.0)))
        lat_deg = buf / 111320.0
        lon_deg = buf / (111320.0 * max(0.2, math.cos(math.radians(cy))))
        xmin -= lon_deg
        xmax += lon_deg
        ymin -= lat_deg
        ymax += lat_deg

    return [round(xmin, 6), round(ymin, 6), round(xmax, 6), round(ymax, 6)], (round(cx, 6), round(cy, 6))


def _bbox_of_coords_rings(geom):
    pts = list(_iter_coords(geom))
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def _bboxes_intersect(b1, b2):
    if not b1 or not b2:
        return False
    return not (b1[2] < b2[0] or b1[0] > b2[2] or b1[3] < b2[1] or b1[1] > b2[3])


def _point_in_ring(x, y, ring):
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-18) + xi):
            inside = not inside
        j = i
    return inside


def _point_in_polygon_coords(x, y, poly_coords):
    if not poly_coords or not _point_in_ring(x, y, poly_coords[0]):
        return False
    for hole in poly_coords[1:]:
        if _point_in_ring(x, y, hole):
            return False
    return True


def _point_in_geom(x, y, geom):
    if not geom:
        return False
    gtype = geom.get('type')
    coords = geom.get('coordinates') or []
    if gtype == 'Polygon':
        return _point_in_polygon_coords(x, y, coords)
    if gtype == 'MultiPolygon':
        return any(_point_in_polygon_coords(x, y, poly) for poly in coords)
    return False


def _dist_sq_point_to_segment(px, py, ax, ay, bx, by):
    dx = bx - ax
    dy = by - ay
    if dx == 0.0 and dy == 0.0:
        return (px - ax) ** 2 + (py - ay) ** 2
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return (px - proj_x) ** 2 + (py - proj_y) ** 2


def _min_dist_deg_to_geom(x, y, geom):
    gtype = (geom or {}).get('type')
    coords = (geom or {}).get('coordinates') or []
    polys = [coords] if gtype == 'Polygon' else (coords if gtype == 'MultiPolygon' else [])
    best_sq = float('inf')
    for poly in polys:
        if not poly:
            continue
        ring = poly[0]
        for i in range(len(ring) - 1):
            d2 = _dist_sq_point_to_segment(x, y, ring[i][0], ring[i][1], ring[i + 1][0], ring[i + 1][1])
            if d2 < best_sq:
                best_sq = d2
    return math.sqrt(best_sq) if best_sq < float('inf') else float('inf')


def _perp_dist_sq(pt, a, b):
    return _dist_sq_point_to_segment(pt[0], pt[1], a[0], a[1], b[0], b[1])


def _douglas_peucker(pts, tol):
    n = len(pts)
    if n <= 2 or tol <= 0:
        return pts
    tol_sq = tol * tol
    keep = [False] * n
    keep[0] = True
    keep[n - 1] = True
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        a = pts[start]
        b = pts[end]
        max_d2 = -1.0
        max_idx = -1
        for i in range(start + 1, end):
            d2 = _perp_dist_sq(pts[i], a, b)
            if d2 > max_d2:
                max_d2 = d2
                max_idx = i
        if max_d2 > tol_sq and max_idx != -1:
            keep[max_idx] = True
            stack.append((start, max_idx))
            stack.append((max_idx, end))
    return [pts[i] for i in range(n) if keep[i]]


def _radial_prefilter(pts, tol):
    if tol <= 0 or len(pts) <= 12:
        return pts
    min_d2 = (tol * 0.45) ** 2
    out = [pts[0]]
    last_x, last_y = pts[0][0], pts[0][1]
    for p in pts[1:-1]:
        dx = p[0] - last_x
        dy = p[1] - last_y
        if dx * dx + dy * dy >= min_d2:
            out.append(p)
            last_x, last_y = p[0], p[1]
    out.append(pts[-1])
    return out


def _simplify_ring(ring, tol, decimals=4):
    if not ring or len(ring) < 4:
        return None
    closed = ring[0] == ring[-1]
    pts = ring[:-1] if closed else list(ring)
    if len(pts) < 3:
        return None
    if tol > 0 and len(pts) > 12:
        pts = _radial_prefilter(pts, tol)
    if tol > 0 and len(pts) > 6:
        # Split closed ring at farthest point from start so DP preserves shape
        p0 = pts[0]
        far_i = max(range(1, len(pts)), key=lambda i: (pts[i][0] - p0[0]) ** 2 + (pts[i][1] - p0[1]) ** 2)
        first_half = _douglas_peucker(pts[:far_i + 1], tol)
        second_half = _douglas_peucker(pts[far_i:] + [p0], tol)
        pts = first_half[:-1] + second_half[:-1]
    if len(pts) < 3:
        # Keep simplified triangle of original ring if still non-degenerate
        step = max(1, len(ring) // 4)
        pts = [ring[0], ring[step], ring[min(len(ring) - 1, 2 * step)]]
    out = [[round(float(p[0]), decimals), round(float(p[1]), decimals)] for p in pts]
    if out[0] != out[-1]:
        out.append(out[0])
    if len(out) < 4:
        return None
    return out


def simplify_geojson_geometry(geom, tol=0.01, decimals=4):
    if not isinstance(geom, dict):
        return None
    gtype = geom.get('type')
    coords = geom.get('coordinates') or []
    if gtype == 'Polygon':
        rings = []
        for idx, ring in enumerate(coords):
            sr = _simplify_ring(ring, tol, decimals)
            if sr:
                rings.append(sr)
            elif idx == 0:
                return None
        return {'type': 'Polygon', 'coordinates': rings} if rings else None
    if gtype == 'MultiPolygon':
        polys = []
        for poly in coords:
            rings = []
            for idx, ring in enumerate(poly):
                # Keep main ring with slightly gentler drop check if small island
                sr = _simplify_ring(ring, tol, decimals)
                if sr:
                    rings.append(sr)
                elif idx == 0:
                    rings = []
                    break
            if rings:
                polys.append(rings)
        if not polys:
            return None
        if len(polys) == 1:
            return {'type': 'Polygon', 'coordinates': polys[0]}
        return {'type': 'MultiPolygon', 'coordinates': polys}
    return geom


def _decode_topojson_countries(topo):
    transform = topo.get('transform') or {}
    scale = transform.get('scale') or [1.0, 1.0]
    translate = transform.get('translate') or [0.0, 0.0]
    sx, sy = float(scale[0]), float(scale[1])
    tx, ty = float(translate[0]), float(translate[1])

    decoded_arcs = []
    for arc in topo.get('arcs') or []:
        pts = []
        x = 0
        y = 0
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append([round(x * sx + tx, 5), round(y * sy + ty, 5)])
        decoded_arcs.append(pts)

    def stitch_ring(arc_indices):
        ring = []
        for idx in arc_indices:
            if idx < 0:
                seg = list(reversed(decoded_arcs[~idx]))
            else:
                seg = decoded_arcs[idx]
            if ring:
                ring.extend(seg[1:])
            else:
                ring.extend(seg)
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        return ring

    countries_obj = (topo.get('objects') or {}).get('countries') or {}
    features = []
    for g in countries_obj.get('geometries') or []:
        gtype = g.get('type')
        arcs = g.get('arcs') or []
        geom = None
        if gtype == 'Polygon':
            rings = [stitch_ring(r) for r in arcs]
            geom = {'type': 'Polygon', 'coordinates': [r for r in rings if len(r) >= 4]}
        elif gtype == 'MultiPolygon':
            polys = []
            for poly_arcs in arcs:
                rings = [stitch_ring(r) for r in poly_arcs]
                rings = [r for r in rings if len(r) >= 4]
                if rings:
                    polys.append(rings)
            geom = {'type': 'MultiPolygon', 'coordinates': polys}
        if not geom or not geom.get('coordinates'):
            continue

        props = dict(g.get('properties') or {})
        raw_id = g.get('id')
        id_str = str(raw_id).zfill(3) if raw_id is not None and str(raw_id).isdigit() else str(raw_id or '')
        name = (props.get('name') or '').strip()
        iso3 = ISO_NUM_TO_ALPHA3.get(id_str)
        if not iso3 and name:
            iso3 = COUNTRY_NAME_FALLBACK_ISO3.get(name.lower())
        if not iso3 or iso3 == 'UNK':
            continue

        bbox = _bbox_of_coords_rings(geom)
        if not bbox:
            continue
        features.append({
            'type': 'Feature',
            'properties': {
                'name': name or iso3,
                'iso3': iso3,
                'isoNumeric': id_str,
            },
            'bbox': bbox,
            'geometry': geom,
        })
    return features


def _load_world_countries():
    mem_key = 'world_countries_110m'
    cached = _mem_get(mem_key)
    if cached is not None:
        return cached

    _ensure_cache_dir()
    disk_path = os.path.join(CACHE_DIR, 'world_countries_110m.json')
    if os.path.exists(disk_path):
        try:
            with open(disk_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            _mem_set(mem_key, data)
            return data
        except Exception:
            pass

    topo = _http_get_json(WORLD_ATLAS_110M_URL, timeout=20)
    features = _decode_topojson_countries(topo)
    with open(disk_path, 'w', encoding='utf-8') as f:
        json.dump(features, f)
    _mem_set(mem_key, features)
    return features


def _find_containing_feature(features, cx, cy, aoi_bbox=None, coastal_tol_deg=1.0):
    sample_pts = [(cx, cy)]
    if aoi_bbox:
        xmin, ymin, xmax, ymax = aoi_bbox
        sample_pts.extend([
            (xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax),
        ])

    for px, py in sample_pts:
        for feat in features:
            fb = feat.get('bbox')
            if fb and (px < fb[0] or px > fb[2] or py < fb[1] or py > fb[3]):
                continue
            if _point_in_geom(px, py, feat.get('geometry')):
                return feat, False

    # Coastal fallback: find closest polygon within tolerance
    best_feat = None
    best_dist = coastal_tol_deg
    for feat in features:
        fb = feat.get('bbox')
        if fb:
            if (cx < fb[0] - coastal_tol_deg or cx > fb[2] + coastal_tol_deg or
                    cy < fb[1] - coastal_tol_deg or cy > fb[3] + coastal_tol_deg):
                continue
        d = _min_dist_deg_to_geom(cx, cy, feat.get('geometry'))
        if d < best_dist:
            best_dist = d
            best_feat = feat
    return best_feat, (best_feat is not None)


def resolve_country_iso3(cx, cy, aoi_bbox=None, ee_module=None, ee_initialized=False):
    """Resolve containing country {iso3, name, feature} using world-atlas (or GEE ADM0 fallback)."""
    try:
        countries = _load_world_countries()
        feat, is_coastal = _find_containing_feature(countries, cx, cy, aoi_bbox=aoi_bbox, coastal_tol_deg=2.0)
        if feat:
            props = feat['properties']
            return {
                'iso3': props['iso3'],
                'name': props['name'],
                'feature': feat,
                'coastalFallback': is_coastal,
            }
    except Exception:
        pass

    if ee_module is not None and ee_initialized:
        try:
            pt = ee_module.Geometry.Point([cx, cy])
            col = ee_module.FeatureCollection('WM/geoLab/geoBoundaries/600/ADM0').filterBounds(pt).limit(1)
            info = col.getInfo()
            feats = (info or {}).get('features') or []
            if feats:
                p = feats[0].get('properties') or {}
                iso3 = (p.get('shapeGroup') or '').strip().upper()
                name = (p.get('shapeName') or iso3).strip()
                if len(iso3) == 3:
                    return {'iso3': iso3, 'name': name, 'feature': feats[0], 'coastalFallback': False}
        except Exception:
            pass

    return None


def _load_geoboundaries_level(iso3, level):
    """Fetch, simplify, and cache country ADM0/ADM1/ADM2 GeoJSON + attribution."""
    iso3 = iso3.upper()
    mem_key = f'gb_{iso3}_{level}'
    cached = _mem_get(mem_key)
    if cached is not None:
        return cached

    _ensure_cache_dir()
    disk_path = os.path.join(CACHE_DIR, f'gb_{iso3}_{level}.json')
    if os.path.exists(disk_path):
        try:
            with open(disk_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            _mem_set(mem_key, data)
            return data
        except Exception:
            pass

    meta_url = GEOBOUNDARIES_API_TMPL.format(iso3=iso3, level=level)
    meta = _http_get_json(meta_url, timeout=15, max_bytes=2 * 1024 * 1024)
    if isinstance(meta, list):
        meta = meta[0] if meta else {}
    # Prefer simplifiedGeometryGeoJSON (6x-19x smaller -> fast & Render 512MB RAM safe)
    # Fall back to gjDownloadURL only if simplifiedGeometryGeoJSON is missing or fails.
    candidate_urls = []
    for key in ('simplifiedGeometryGeoJSON', 'gjDownloadURL'):
        u = meta.get(key)
        if u and u not in candidate_urls:
            candidate_urls.append(u)
    if not candidate_urls:
        raise RuntimeError(f'geoBoundaries returned no download URL for {iso3}/{level}')

    raw_gj = None
    used_presimplified = False
    last_err = None
    for idx_u, gj_url in enumerate(candidate_urls):
        try:
            raw_gj = _http_get_json(gj_url, timeout=20, max_bytes=_MAX_DOWNLOAD_BYTES)
            used_presimplified = (idx_u == 0 and gj_url == meta.get('simplifiedGeometryGeoJSON'))
            break
        except Exception as exc:
            last_err = exc
    if raw_gj is None:
        raise RuntimeError(f'Could not fetch {iso3}/{level}: {last_err}')

    raw_feats = raw_gj.get('features') or []
    # Skip heavy Douglas-Peucker when geoBoundaries already provides simplifiedGeometryGeoJSON
    tol = 0.0 if used_presimplified else (0.015 if level == 'ADM0' else (0.012 if level == 'ADM1' else 0.005))
    decimals = 4 if level in ('ADM0', 'ADM1') else 5

    simplified_feats = []
    for f in raw_feats:
        geom = f.get('geometry') if used_presimplified else simplify_geojson_geometry(f.get('geometry'), tol=tol, decimals=decimals)
        if not geom:
            continue
        if used_presimplified:
            # Fast coordinate rounding only (20x faster than Douglas-Peucker on Render Free CPU)
            geom = simplify_geojson_geometry(geom, tol=0.0, decimals=decimals)
            if not geom:
                continue
        bbox = _bbox_of_coords_rings(geom)
        if not bbox:
            continue
        props = f.get('properties') or {}
        clean_props = {
            'shapeName': props.get('shapeName') or props.get('name') or '',
            'shapeISO': props.get('shapeISO') or '',
            'shapeID': props.get('shapeID') or '',
            'shapeGroup': props.get('shapeGroup') or iso3,
            'shapeType': props.get('shapeType') or level,
        }
        simplified_feats.append({
            'type': 'Feature',
            'properties': clean_props,
            'bbox': bbox,
            'geometry': geom,
        })
    del raw_feats, raw_gj
    gc.collect()

    payload = {
        'iso3': iso3,
        'level': level,
        'boundarySource': meta.get('boundarySource') or 'geoBoundaries',
        'boundaryLicense': meta.get('boundaryLicense') or 'CC BY 4.0',
        'boundaryYear': meta.get('boundaryYearRepresented') or '',
        'credit': GEOBOUNDARIES_CREDIT,
        'features': simplified_feats,
    }
    with open(disk_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f)
    _mem_set(mem_key, payload)
    return payload


def _pad_bbox(bbox, frac=0.25):
    dx = max(0.05, bbox[2] - bbox[0])
    dy = max(0.05, bbox[3] - bbox[1])
    return [
        bbox[0] - dx * frac,
        bbox[1] - dy * frac,
        bbox[2] + dx * frac,
        bbox[3] + dy * frac,
    ]


def resolve_study_area_boundaries(payload, ee_module=None, ee_initialized=False):
    geometry = (payload or {}).get('geometry')
    if not isinstance(geometry, dict) or not geometry.get('type'):
        raise ValueError('A valid GeoJSON geometry is required.')

    buffer_m = float(payload.get('bufferMeters') or 500.0)
    aoi_bbox, (cx, cy) = compute_geometry_bbox_and_centroid(geometry, buffer_m=buffer_m)
    warnings = []

    country_info = resolve_country_iso3(cx, cy, aoi_bbox=aoi_bbox, ee_module=ee_module, ee_initialized=ee_initialized)
    if not country_info:
        warnings.append('Could not resolve country from global boundaries; showing AOI extent only.')
        return {
            'centroid': [cx, cy],
            'aoiBbox': aoi_bbox,
            'country': {'iso3': '', 'name': 'Study Region'},
            'adm1': None,
            'adm2': None,
            'layers': {
                'countryAdm1FC': None,
                'stateAdm2FC': None,
                'countryFeature': None,
                'adm1Feature': None,
                'adm2Feature': None,
            },
            'attribution': {
                'boundarySource': 'Natural Earth / world-atlas',
                'boundaryLicense': 'Public Domain',
                'credit': GEOBOUNDARIES_CREDIT,
            },
            'warnings': warnings,
        }

    iso3 = country_info['iso3']
    country_name = country_info['name']
    country_feature = country_info.get('feature')
    if country_info.get('coastalFallback'):
        warnings.append(f'AOI centroid sits offshore/coastal; matched nearest country ({country_name}).')

    # Fetch ADM1 and ADM2 sequentially (not concurrently) to halve peak memory on Render free tier (512 MB RAM).
    adm1_data = None
    adm2_data = None
    adm1_feat = None
    adm2_feat = None

    try:
        adm1_data = _load_geoboundaries_level(iso3, 'ADM1')
        adm1_feat, adm1_coastal = _find_containing_feature(
            adm1_data['features'], cx, cy, aoi_bbox=aoi_bbox, coastal_tol_deg=0.75
        )
        if adm1_coastal and adm1_feat:
            warnings.append(f'Matched nearest coastal ADM1 ({adm1_feat["properties"]["shapeName"]}).')
    except Exception as exc:
        warnings.append(f'ADM1 boundaries unavailable for {iso3}: {exc}')

    try:
        adm2_data = _load_geoboundaries_level(iso3, 'ADM2')
        adm2_feat, adm2_coastal = _find_containing_feature(
            adm2_data['features'], cx, cy, aoi_bbox=aoi_bbox, coastal_tol_deg=0.5
        )
        if adm2_coastal and adm2_feat:
            warnings.append(f'Matched nearest coastal ADM2 ({adm2_feat["properties"]["shapeName"]}).')
    except Exception as exc:
        warnings.append(f'ADM2 boundaries unavailable for {iso3}; falling back to ADM1/country.')

    country_adm1_fc = None
    if adm1_data and adm1_data.get('features'):
        country_adm1_fc = {
            'type': 'FeatureCollection',
            'features': adm1_data['features'],
        }

    state_adm2_fc = None
    if adm2_data and adm2_data.get('features'):
        if adm1_feat and adm1_feat.get('bbox'):
            filter_box = _pad_bbox(adm1_feat['bbox'], 0.15)
        else:
            filter_box = [cx - 2.5, cy - 2.5, cx + 2.5, cy + 2.5]
        nearby_adm2 = [f for f in adm2_data['features'] if _bboxes_intersect(f.get('bbox'), filter_box)]
        if adm2_feat and adm2_feat not in nearby_adm2:
            nearby_adm2.append(adm2_feat)
        state_adm2_fc = {
            'type': 'FeatureCollection',
            'features': nearby_adm2,
        }

    # Prefer ADM1/ADM2 attribution when available
    src_parts = []
    lic_parts = []
    for d in (adm1_data, adm2_data):
        if d:
            if d.get('boundarySource') and d['boundarySource'] not in src_parts:
                src_parts.append(d['boundarySource'])
            if d.get('boundaryLicense') and d['boundaryLicense'] not in lic_parts:
                lic_parts.append(d['boundaryLicense'])

    return {
        'centroid': [cx, cy],
        'aoiBbox': aoi_bbox,
        'country': {
            'iso3': iso3,
            'name': country_name,
        },
        'adm1': {
            'name': adm1_feat['properties']['shapeName'],
            'shapeID': adm1_feat['properties'].get('shapeID', ''),
            'bbox': adm1_feat.get('bbox'),
        } if adm1_feat else None,
        'adm2': {
            'name': adm2_feat['properties']['shapeName'],
            'shapeID': adm2_feat['properties'].get('shapeID', ''),
            'bbox': adm2_feat.get('bbox'),
        } if adm2_feat else None,
        'layers': {
            'countryAdm1FC': country_adm1_fc,
            'stateAdm2FC': state_adm2_fc,
            'countryFeature': country_feature,
            'adm1Feature': adm1_feat,
            'adm2Feature': adm2_feat,
        },
        'attribution': {
            'boundarySource': '; '.join(src_parts) if src_parts else 'geoBoundaries',
            'boundaryLicense': '; '.join(lic_parts) if lic_parts else 'CC BY 4.0',
            'credit': GEOBOUNDARIES_CREDIT,
        },
        'warnings': warnings,
    }


def _parse_dbf_records(dbf_bytes):
    """Parse attribute dicts from a dBASE (.dbf) file using pure Python stdlib."""
    if not dbf_bytes or len(dbf_bytes) < 33:
        return []
    num_records, header_len, rec_len = struct.unpack('<IHH', dbf_bytes[4:12])
    fields = []
    pos = 32
    while pos + 32 <= header_len and dbf_bytes[pos] != 0x0D:
        raw_name = dbf_bytes[pos:pos + 11].split(b'\x00', 1)[0]
        fname = raw_name.decode('utf-8', errors='replace').strip()
        ftype = chr(dbf_bytes[pos + 11])
        flen = dbf_bytes[pos + 16]
        fields.append((fname, ftype, flen))
        pos += 32

    records = []
    rec_start = header_len
    for i in range(num_records):
        off = rec_start + i * rec_len
        if off + rec_len > len(dbf_bytes):
            break
        rec_bytes = dbf_bytes[off:off + rec_len]
        if rec_bytes[0:1] == b'*':  # Deleted record
            continue
        cursor = 1
        row = {}
        for fname, _ftype, flen in fields:
            val_bytes = rec_bytes[cursor:cursor + flen]
            cursor += flen
            row[fname] = val_bytes.decode('utf-8', errors='replace').strip()
        records.append(row)
    return records


def _parse_shp_features(shp_bytes, dbf_bytes=None):
    """Parse Shapefile (.shp + optional .dbf) into a GeoJSON FeatureCollection."""
    if len(shp_bytes) < 100 or struct.unpack('>i', shp_bytes[0:4])[0] != 9994:
        raise ValueError('Invalid Shapefile (.shp) header.')

    dbf_rows = _parse_dbf_records(dbf_bytes) if dbf_bytes else []
    features = []
    pos = 100
    total_len = len(shp_bytes)
    rec_idx = 0

    def signed_area(ring):
        a = 0.0
        for k in range(len(ring) - 1):
            a += ring[k][0] * ring[k + 1][1] - ring[k + 1][0] * ring[k][1]
        return 0.5 * a

    while pos + 8 <= total_len:
        _rec_num, content_words = struct.unpack('>2i', shp_bytes[pos:pos + 8])
        pos += 8
        rec_end = pos + content_words * 2
        if rec_end > total_len or content_words < 2:
            break
        shape_type = struct.unpack('<i', shp_bytes[pos:pos + 4])[0]
        geom = None

        if shape_type in (3, 5, 13, 15, 23, 25):
            num_parts, num_pts = struct.unpack('<2i', shp_bytes[pos + 36:pos + 44])
            parts_off = pos + 44
            parts = list(struct.unpack(f'<{num_parts}i', shp_bytes[parts_off:parts_off + 4 * num_parts]))
            pts_off = parts_off + 4 * num_parts
            all_pts = []
            for i in range(num_pts):
                x, y = struct.unpack('<2d', shp_bytes[pts_off + i * 16:pts_off + (i + 1) * 16])
                if not (-180.0 <= x <= 180.0 and -90.0 <= y <= 90.0):
                    raise ValueError(
                        f'Coordinates ({x:.2f}, {y:.2f}) are outside WGS 84 Lat/Lon bounds. '
                        'Please reproject your shapefile to EPSG:4326.'
                    )
                all_pts.append([round(x, 5), round(y, 5)])

            rings = []
            for idx_p, start_i in enumerate(parts):
                end_i = parts[idx_p + 1] if idx_p + 1 < num_parts else num_pts
                seg = all_pts[start_i:end_i]
                if seg:
                    rings.append(seg)

            is_poly = shape_type in (5, 15, 25)
            if is_poly and rings:
                polygons = []
                for ring in rings:
                    if len(ring) < 3:
                        continue
                    if ring[0] != ring[-1]:
                        ring.append(ring[0])
                    if signed_area(ring) < 0 or not polygons:
                        polygons.append([ring])
                    else:
                        polygons[-1].append(ring)
                if len(polygons) == 1:
                    geom = {'type': 'Polygon', 'coordinates': polygons[0]}
                elif len(polygons) > 1:
                    geom = {'type': 'MultiPolygon', 'coordinates': polygons}

        if geom:
            props = dict(dbf_rows[rec_idx]) if rec_idx < len(dbf_rows) else {}
            name_val = (
                props.get('shapeName') or props.get('NAME') or props.get('name') or
                props.get('NAME_2') or props.get('NAME_1') or props.get('DISTRICT') or
                props.get('STATE') or props.get('ADMIN') or f'Feature {rec_idx + 1}'
            )
            props['shapeName'] = str(name_val)
            simp = simplify_geojson_geometry(geom, tol=0.004, decimals=5) or geom
            bbox = _bbox_of_coords_rings(simp)
            features.append({
                'type': 'Feature',
                'properties': props,
                'bbox': bbox,
                'geometry': simp,
            })

        rec_idx += 1
        pos = rec_end

    if not features:
        raise ValueError('No valid polygon features found in uploaded Shapefile.')
    return {'type': 'FeatureCollection', 'features': features}


def parse_boundary_override(payload):
    """Parse an uploaded .geojson/.json or .zip/.shp file into a normalized FeatureCollection."""
    import base64
    filename = (payload.get('filename') or '').lower()
    b64 = payload.get('contentBase64') or ''
    if not b64:
        raise ValueError('No boundary file content uploaded.')
    raw_bytes = base64.b64decode(b64)

    if filename.endswith(('.geojson', '.json')):
        gj = json.loads(raw_bytes.decode('utf-8-sig'))
        gtype = gj.get('type')
        if gtype == 'FeatureCollection':
            raw_feats = gj.get('features') or []
        elif gtype == 'Feature':
            raw_feats = [gj]
        elif gtype in ('Polygon', 'MultiPolygon'):
            raw_feats = [{'type': 'Feature', 'properties': {'shapeName': 'Custom Boundary'}, 'geometry': gj}]
        else:
            raise ValueError('Unsupported GeoJSON structure for boundary override.')

        feats = []
        for idx, f in enumerate(raw_feats):
            geom = f.get('geometry')
            if not geom or geom.get('type') not in ('Polygon', 'MultiPolygon'):
                continue
            props = dict(f.get('properties') or {})
            name_val = (
                props.get('shapeName') or props.get('name') or props.get('NAME') or
                props.get('NAME_2') or props.get('NAME_1') or props.get('DISTRICT') or
                props.get('STATE') or props.get('ADMIN') or f'Boundary {idx + 1}'
            )
            props['shapeName'] = str(name_val)
            simp = simplify_geojson_geometry(geom, tol=0.004, decimals=5) or geom
            bbox = _bbox_of_coords_rings(simp)
            if bbox:
                feats.append({'type': 'Feature', 'properties': props, 'bbox': bbox, 'geometry': simp})
        if not feats:
            raise ValueError('No Polygon/MultiPolygon features found in uploaded GeoJSON.')
        return {'type': 'FeatureCollection', 'features': feats}, os.path.basename(payload.get('filename') or 'custom.geojson')

    if filename.endswith('.shp'):
        fc = _parse_shp_features(raw_bytes)
        return fc, os.path.basename(payload.get('filename') or 'custom.shp')

    if filename.endswith('.zip'):
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            shp_name = next((n for n in zf.namelist() if n.lower().endswith('.shp')), None)
            if not shp_name:
                raise ValueError('ZIP archive does not contain a .shp Shapefile.')
            dbf_name = next((n for n in zf.namelist() if n.lower().endswith('.dbf')), None)
            dbf_bytes = zf.read(dbf_name) if dbf_name else None
            fc = _parse_shp_features(zf.read(shp_name), dbf_bytes=dbf_bytes)
        return fc, os.path.basename(payload.get('filename') or 'custom.zip')

    raise ValueError('Unsupported boundary format. Upload .geojson, .json, .zip (Shapefile), or .shp.')


def parse_context_points(payload):
    """Parse optional Context Points / Transects from .csv or .geojson."""
    import base64
    filename = (payload.get('filename') or '').lower()
    b64 = payload.get('contentBase64') or ''
    if not b64:
        raise ValueError('No context points file uploaded.')
    raw_bytes = base64.b64decode(b64)

    points = []
    lines = []

    if filename.endswith(('.geojson', '.json')):
        gj = json.loads(raw_bytes.decode('utf-8-sig'))
        feats = []
        if gj.get('type') == 'FeatureCollection':
            feats = gj.get('features') or []
        elif gj.get('type') == 'Feature':
            feats = [gj]
        elif gj.get('type'):
            feats = [{'type': 'Feature', 'properties': {}, 'geometry': gj}]

        for idx, f in enumerate(feats):
            geom = f.get('geometry') or {}
            props = f.get('properties') or {}
            lbl = str(
                props.get('name') or props.get('label') or props.get('station') or
                props.get('title') or props.get('id') or f'Pt {idx + 1}'
            )
            cat = str(props.get('category') or props.get('type') or 'station')
            gtype = geom.get('type')
            coords = geom.get('coordinates') or []
            if gtype == 'Point' and len(coords) >= 2:
                points.append({'lon': float(coords[0]), 'lat': float(coords[1]), 'name': lbl, 'category': cat})
            elif gtype == 'MultiPoint':
                for pt in coords:
                    if len(pt) >= 2:
                        points.append({'lon': float(pt[0]), 'lat': float(pt[1]), 'name': lbl, 'category': cat})
            elif gtype == 'LineString' and len(coords) >= 2:
                lines.append({'coords': [[float(p[0]), float(p[1])] for p in coords], 'name': lbl, 'category': cat})
            elif gtype == 'MultiLineString':
                for seg in coords:
                    if len(seg) >= 2:
                        lines.append({'coords': [[float(p[0]), float(p[1])] for p in seg], 'name': lbl, 'category': cat})
        if not points and not lines:
            raise ValueError('No Point or LineString features found in GeoJSON.')
        return {'points': points, 'lines': lines}, os.path.basename(payload.get('filename') or 'points.geojson')

    if filename.endswith('.csv'):
        text = raw_bytes.decode('utf-8-sig', errors='replace').strip()
        if not text:
            raise ValueError('CSV file is empty.')
        rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
        if not rows:
            raise ValueError('CSV contains no rows.')

        header = [c.strip().lower() for c in rows[0]]
        lat_keys = {'lat', 'latitude', 'y', 'lat_dd', 'northing'}
        lon_keys = {'lon', 'lng', 'long', 'longitude', 'x', 'lon_dd', 'easting'}
        name_keys = {'name', 'label', 'station', 'site', 'town', 'id', 'title'}
        cat_keys = {'type', 'category', 'kind', 'class'}

        lat_idx = next((i for i, h in enumerate(header) if h in lat_keys), None)
        lon_idx = next((i for i, h in enumerate(header) if h in lon_keys), None)
        name_idx = next((i for i, h in enumerate(header) if h in name_keys), None)
        cat_idx = next((i for i, h in enumerate(header) if h in cat_keys), None)

        has_header = (lat_idx is not None and lon_idx is not None)
        data_rows = rows[1:] if has_header else rows
        if not has_header:
            try:
                float(rows[0][0])
                float(rows[0][1])
            except (ValueError, IndexError):
                data_rows = rows[1:]
            lon_idx, lat_idx = 0, 1

        for idx, row in enumerate(data_rows):
            if len(row) <= max(lat_idx, lon_idx):
                continue
            try:
                lat = float(row[lat_idx].strip())
                lon = float(row[lon_idx].strip())
            except ValueError:
                continue
            if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
                continue
            lbl = row[name_idx].strip() if (name_idx is not None and name_idx < len(row) and row[name_idx].strip()) else f'Pt {idx + 1}'
            cat = row[cat_idx].strip() if (cat_idx is not None and cat_idx < len(row) and row[cat_idx].strip()) else 'station'
            points.append({'lon': round(lon, 6), 'lat': round(lat, 6), 'name': lbl, 'category': cat})

        if not points:
            raise ValueError('Could not extract valid lat/lon context points from CSV.')
        return {'points': points, 'lines': lines}, os.path.basename(payload.get('filename') or 'points.csv')

    raise ValueError('Unsupported context points format. Upload .csv or .geojson.')
