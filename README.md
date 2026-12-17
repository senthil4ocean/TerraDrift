# TerraDrift — Precision Terrain & Relief Mapping

Interactive WebGIS application powered by Python and Google Earth Engine for AOI-based elevation clipping, 1m metric resampling, slope analysis, smoothed contours, and publication-ready map layout exports (PNG, JPG, PDF, GeoTIFF, Shapefile, GeoJSON, KML, CSV).

## Features
- **Flexible AOI Input:** Draw Polygon, Rectangle, Line, or Point (with configurable buffer) directly on the map, jump to region presets/coordinates, or upload `.geojson`, `.kml`, `.kmz`, `.csv`, or `.zip` / `.shp` Shapefiles.
- **Elevation Datasets:**
  - `GEM-15 : Near-Global Terrain Elevation Models (15m) (Experimental)` (`projects/climate-and-sustainability/assets/gem-15_v1_1`, `dtm` band)
  - `Copernicus DEM (GLO-30 2024_1 - 30m)`
  - `ALOS DEM (AW3D30 v4.1 - 30m)`
  - `NASADEM (Global - 30m)`
- **Layout Design & Export:** Dual (`SLOPE | ELEVATION`) or single-panel cartographic layouts with custom titles, vertical legends, north arrow, scale bar (`Meters` / `Feet` / `Kilometers`), outer Lat/Lon grid, Satellite/Topography basemaps, custom overlay opacity, and 1-click **PNG**, **JPG**, **PDF**, and raw GIS exports.

## Local Setup
1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Authenticate Google Earth Engine:
   ```bash
   earthengine authenticate
   ```
3. Run the server:
   ```bash
   python server.py
   ```
4. Open `http://127.0.0.1:8000/` in your browser.

## Cloud Deployment (Render / Railway / Cloud Run)
Set the following environment variables on your hosting service:
- `HOST=0.0.0.0`
- `EE_PROJECT=coastsat-8824`
- `EE_SERVICE_ACCOUNT=<your-service-account>@<project>.iam.gserviceaccount.com`
- `EE_KEY_JSON=<full contents of your Google service account JSON key>`

Start command:
```bash
python server.py
```
