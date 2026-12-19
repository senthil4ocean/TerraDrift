# TerraDrift (Version 2.0)

**Precision Terrain & Publication Cartography** — Interactive WebGIS application powered by Python and Google Earth Engine for AOI-based elevation clipping, metric resampling, slope analysis, smoothed contours, multi-panel **Study Area Location Maps**, and true **300 DPI** publication exports (`PNG`, `JPG`, `WebP`, `PDF`, plus raw `GeoTIFF`, `Shapefile`, `GeoJSON`, `KML`, and `CSV`).

## Release
- **Version:** `v2.0`

## Features
- **Streamlined 3-Stage Sidebar Workflow:** Organized into `1. Study Area`, `2. Engine`, and `3. Cartography` (with `Layout`, `Symbology`, and `Labels & Export` sub-tabs) to keep terrain analysis and publication cartography cleanly separated.
- **Flexible AOI & Context Data Input:**
  - Draw Polygon, Rectangle, Line, or Point (with configurable buffer) directly on the map.
  - Enter custom coordinates / bounding boxes (`minLat, minLon, maxLat, maxLon` or `lat, lon`), jump to global region presets, or upload `.geojson`, `.kml`, `.kmz`, `.csv`, or `.zip` / `.shp` Shapefiles.
  - Optional **Context Points & Transects** (`.csv` / `.geojson`) overlay on both Tab 1 and zoomed Study Area panels.
  - Optional **Custom Boundary Override** (`.geojson` / `.zip` Shapefile with `.dbf` attributes) to replace Country, State/Region, or District/County polygons.
- **Elevation Datasets (Google Earth Engine):**
  - `GEM-15 : Near-Global Terrain Elevation Models (15m) (Experimental)` (`projects/climate-and-sustainability/assets/gem-15_v1_1`, `dtm` band)
  - `Copernicus DEM (GLO-30 2024_1 - 30m)`
  - `ALOS DEM (AW3D30 v4.1 - 30m)`
  - `NASADEM (Global - 30m)`
- **Publication-Grade Study Area Map Generator (With or Without DEM):**
  - **Generate Study Area Map Only (Skip DEM)** resolves Country (`ISO-3`), State/Province (`ADM1`), and District/County (`ADM2`) boundaries on demand without waiting for Earth Engine DEM processing.
  - **3 Layout Compositions:** `Nested 3-Panel` (`Country → Region → Study Site` with gutter-routed elbow connectors), `Main Map + Corner Locator Inset` (`TL`/`TR`/`BL`/`BR`, Country / Regional / Both), and `2-Panel Side-by-Side` (`Regional | Study Site`).
  - **Rich Symbology & Indicators:** Administrative polygon highlight (or extent frame / marker), independent per-frame color harmonies (`Country`, `State/District`, `Study Site`), 9 site marker symbols (`Target Ring`, `Location Pin`, `5-Point Star`, `Survey Diamond`, `Crosshair`, `Elevation Triangle`, `Field Flag`, `Solid Dot`, `None`), 6 connector/leader styles (`Gutter Elbow`, `Direct Corner`, `Pointer Arrow`, `None`), 4 atlas color themes, optional **Clipped DEM / Slope Overlay** inside the zoomed AOI panel, and full **Site Callout Typography** controls (font family, regular/bold/italic, halo/ribbon/stem-tag styles, and placement).
  - **Global Coordinates & 300 DPI Exports:** Accurate `°N`/`°S` and `°E`/`°W` coordinate grids (`Decimal Degrees`, `DDM`, `DMS`) on zoomed and inset frames, customizable north arrow & scale bar styles, CORS-safe basemap tile proxy (`/api/tile/...`), and true **150 / 300 / 450 DPI** export (`PNG` with `pHYs` DPI metadata, `JPG` with JFIF DPI metadata, `WebP`, and A4 Landscape `PDF`).
- **Dual & Single Terrain Layouts:** Preserves `Dual (Slope | Elevation)` and single-panel (`Elevation & Contours`, `Slope`, `Contours Only`) layouts with vertical legends, custom contour styling/labels, overlay opacity, and raw GIS exports.

## Data Sources & Attribution
- **Administrative Boundaries:** On-demand country `ADM1` / `ADM2` polygons fetched via [geoBoundaries](https://www.geoboundaries.org) (`gbOpen` API, simplified and cached in temp storage) with `world-atlas@2` / `topojson-client@3` regional background coastlines. Footer credit (`geoBoundaries — www.geoboundaries.org`) is included automatically unless overridden with custom uploaded boundaries.
- **Zero Extra Python Dependencies:** `study_area_boundaries.py` uses Python's standard library only (`requirements.txt` remains `earthengine-api>=1.0`).


