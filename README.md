# TerraDrift (Version 1.0)

**Precision Terrain & Relief Mapping** — Interactive WebGIS application powered by Python and Google Earth Engine for AOI-based elevation clipping, 1m metric resampling, slope analysis, smoothed contours, and publication-ready map layout exports (PNG, JPG, PDF, GeoTIFF, Shapefile, GeoJSON, KML, CSV).

## Release
- **Version:** `v1.0`

## Features
- **Flexible AOI Input:** Draw Polygon, Rectangle, Line, or Point (with configurable buffer) directly on the map, jump to region presets/coordinates, or upload `.geojson`, `.kml`, `.kmz`, `.csv`, or `.zip` / `.shp` Shapefiles.
- **Elevation Datasets:**
  - `GEM-15 : Near-Global Terrain Elevation Models (15m) (Experimental)` (`projects/climate-and-sustainability/assets/gem-15_v1_1`, `dtm` band)
  - `Copernicus DEM (GLO-30 2024_1 - 30m)`
  - `ALOS DEM (AW3D30 v4.1 - 30m)`
  - `NASADEM (Global - 30m)`
- **Layout Design & Export:** Dual (`SLOPE | ELEVATION`) or single-panel cartographic layouts with custom titles, vertical legends, top-right north arrow, scale bar (`Meters` / `Feet` / `Kilometers`), outer Lat/Lon grid, Google Earth Satellite / Topography Map backgrounds, custom overlay opacity, and 1-click **PNG**, **JPG**, **PDF**, and raw GIS exports.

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

## Live Cloud Hosting (Render / Railway / Google Cloud Run)
This repository includes both `render.yaml` and `Dockerfile`.

### Option 1: Deploy to Render (Using `render.yaml`)
1. Open [Render Blueprint Deploy](https://render.com/deploy?repo=https://github.com/senthil4ocean/TerraDrift) (or create a New Web Service in Render connected to `senthil4ocean/TerraDrift`).
2. Render automatically reads `render.yaml` (`pip install -r requirements.txt`, `python server.py`).
3. Add your Google Earth Engine Service Account environment variables in Render:
   - `EE_PROJECT` = `coastsat-8824`
   - `EE_SERVICE_ACCOUNT` = `<your-service-account>@coastsat-8824.iam.gserviceaccount.com`
   - `EE_KEY_JSON` = `<contents of your Google service account JSON key>`

### Option 2: Deploy with Docker (Google Cloud Run / Railway)
- Build and deploy directly from `Dockerfile` with `PORT=8080`, `HOST=0.0.0.0`, `EE_PROJECT=coastsat-8824`, `EE_SERVICE_ACCOUNT`, and `EE_KEY_JSON`.
