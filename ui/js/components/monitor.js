/**
 * Surveillance & Detection Monitor Component (Page 1)
 */
const MonitorComponent = {
  map: null,
  spillLayer: null,
  sarLayer: null,
  aisLayerGroup: null,
  geojsonLayer: null,

  ingestionMode: 'upload', // 'upload' | 'catalog'

  render() {
    const scenes = App.state.satelliteScenes || [];
    const activeScene = scenes.find(s => s.scene_id === App.state.selectedSceneId) || scenes[0] || {
      scene_id: 'No Scene Selected',
      orbit: '--',
      resolution: '10 m / pixel',
      polarization: 'VV + VH'
    };
    const incidents = Object.values(App.state.incidents);

    return `
      <div class="split-view">
        <!-- Main GIS Map Viewport -->
        <div class="split-map-pane">
          <!-- Floating Map Toolbar -->
          <div class="map-toolbar">
            <span style="font-family: var(--font-mono); font-size: 0.72rem; font-weight: 700; color: var(--blue-900); padding: 0 0.4rem; text-transform: uppercase;">Layers:</span>
            <button class="map-tool-btn active" id="btn-toggle-sar">SAR Backscatter (σ⁰)</button>
            <button class="map-tool-btn active" id="btn-toggle-slick">Spill Mask (U-Net)</button>
            <button class="map-tool-btn active" id="btn-toggle-ais">Live AIS Vessels</button>
            <button class="map-tool-btn" id="btn-toggle-wind">Wind / Current Vectors</button>
            <div style="width: 1px; height: 18px; background: var(--border-medium); margin: 0 0.2rem;"></div>
            <button class="map-tool-btn" id="btn-reset-map" title="Reset View">
              <i data-lucide="crosshair" style="width: 14px; height: 14px; margin-right: 4px;"></i> Reset Bounds
            </button>
          </div>

          <!-- The Leaflet Map Canvas -->
          <div id="monitor-map" class="map-canvas"></div>

          <!-- Bottom HUD Stats Pill -->
          <div class="map-hud-pill" id="monitor-hud-pill">
            <div><span style="color: var(--blue-300);">SCENE:</span> ${activeScene.scene_id}</div>
            <div><span style="color: var(--blue-300);">ORBIT:</span> ${activeScene.orbit}</div>
            <div><span style="color: var(--blue-300);">RES:</span> ${activeScene.resolution}</div>
            <div><span style="color: var(--blue-300);">POL:</span> ${activeScene.polarization}</div>
          </div>
        </div>

        <!-- Right Side Panel: Ingestion & Incidents -->
        <div class="split-side-pane">
          <!-- Ingestion & Preprocessing Card -->
          <div class="card">
            <div class="card-header">
              <div>
                <h3 class="card-title">SAR Scene Ingestion & Inference</h3>
                <p class="card-subtitle">Sentinel-1 C-Band PyTorch U-Net (ResNet34)</p>
              </div>
              <span class="status-pill live" id="ingestion-status-badge">
                <span class="pulse-dot"></span> Ready
              </span>
            </div>

            <!-- Ingestion Mode Selector (Upload vs Catalog) -->
            <div style="display: flex; gap: 0.5rem; margin-bottom: 0.85rem;">
              <button type="button" class="btn btn-sm btn-full" id="btn-mode-upload" style="background: var(--blue-600); color: white; border-color: var(--blue-600); font-weight: 600;">
                <i data-lucide="upload" style="width: 14px; height: 14px; margin-right: 4px;"></i> Custom Upload
              </button>
              <button type="button" class="btn btn-secondary btn-sm btn-full" id="btn-mode-catalog" style="font-weight: 500;">
                <i data-lucide="database" style="width: 14px; height: 14px; margin-right: 4px;"></i> Catalog Scene
              </button>
            </div>

            <!-- Custom Upload Container -->
            <div id="sar-upload-section">
              <div id="sar-dropzone" style="border: 2px dashed var(--border-strong); border-radius: 6px; padding: 1.25rem 1rem; text-align: center; background: var(--ivory-50); cursor: pointer; transition: all 0.2s ease;">
                <input type="file" id="sar-file-input" accept=".png,.jpg,.jpeg,.tif,.tiff,.geotiff" style="display: none;">
                <i data-lucide="cloud-upload" style="width: 28px; height: 28px; color: var(--blue-600); margin: 0 auto 0.5rem auto; display: block;"></i>
                <div style="font-size: 0.85rem; font-weight: 600; color: var(--blue-900);">Click to browse or drop SAR image</div>
                <div style="font-size: 0.72rem; color: var(--blue-700); margin-top: 0.25rem;">Supported: GeoTIFF (.tif), PNG, JPG (up to 100MB)</div>
              </div>

              <!-- Uploaded File Preview Banner -->
              <div id="sar-file-preview-bar" style="display: none; align-items: center; justify-content: space-between; margin-top: 0.6rem; padding: 0.5rem 0.75rem; background: var(--ivory-200); border-radius: 4px; border: 1px solid var(--border-medium);">
                <div style="display: flex; align-items: center; gap: 0.5rem; overflow: hidden;">
                  <img id="sar-preview-thumb" src="" alt="Thumbnail" style="width: 32px; height: 32px; object-fit: cover; border-radius: 3px; display: none; border: 1px solid var(--border-medium);">
                  <div style="overflow: hidden;">
                    <div id="sar-file-name" style="font-family: var(--font-mono); font-size: 0.78rem; font-weight: 700; color: var(--blue-900); white-space: nowrap; text-overflow: ellipsis; overflow: hidden;">filename.tif</div>
                    <div id="sar-file-size" style="font-size: 0.70rem; color: var(--blue-700);">0.0 MB</div>
                  </div>
                </div>
                <button type="button" id="btn-clear-upload" class="btn btn-secondary btn-sm" style="padding: 0.2rem 0.45rem; font-size: 0.7rem;">Clear</button>
              </div>
            </div>

            <!-- Catalog Scene Container -->
            <div id="sar-catalog-section" style="display: none;">
              <div class="form-group" style="margin-bottom: 0.65rem;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.25rem;">
                  <label class="form-label" style="margin-bottom: 0;">Sentinel-1 Scene Catalog</label>
                  <span id="catalog-source-badge" class="status-pill" style="font-size: 0.65rem; padding: 0.1rem 0.4rem; background: var(--ivory-300); color: var(--blue-800);">Simulator</span>
                </div>
                <select id="select-sar-scene" class="form-select">
                  <option value="">Loading Sentinel-1 scenes...</option>
                </select>
              </div>
              <div id="catalog-scene-meta" style="display: none; padding: 0.55rem; background: var(--ivory-50); border: 1px solid var(--border-subtle); border-radius: 4px; font-size: 0.72rem;">
                <div style="display: flex; gap: 0.6rem; align-items: center;">
                  <img id="catalog-scene-preview" src="" alt="Scene Preview" style="width: 56px; height: 56px; object-fit: cover; border-radius: 4px; border: 1px solid var(--border-medium); background: #091A28;">
                  <div style="flex: 1; font-family: var(--font-mono); font-size: 0.68rem; line-height: 1.45; color: var(--blue-800);">
                    <div id="catalog-meta-sensor">--</div>
                    <div id="catalog-meta-time">--</div>
                    <div id="catalog-meta-compat" style="color: #137333; font-weight: 700;">--</div>
                  </div>
                </div>
              </div>
            </div>

            <!-- Advanced Tuning Controls -->
            <div style="margin-top: 0.75rem; padding-top: 0.75rem; border-top: 1px solid var(--border-subtle);">
              <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.35rem;">
                <label class="form-label" style="margin-bottom: 0;">Segmentation Threshold</label>
                <span id="threshold-val-display" style="font-family: var(--font-mono); font-size: 0.75rem; font-weight: 700; color: var(--coral-600);">0.50</span>
              </div>
              <input type="range" id="input-threshold" min="0.10" max="0.90" step="0.05" value="0.50" style="width: 100%; accent-color: var(--coral-500); cursor: pointer;">
              <div style="display: flex; justify-content: space-between; font-size: 0.68rem; color: var(--blue-700); margin-top: 2px;">
                <span>0.10 (High Sensitivity)</span>
                <span>0.50 (Standard)</span>
                <span>0.90 (High Precision)</span>
              </div>
            </div>

            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0.6rem; margin-top: 0.65rem;">
              <div class="form-group" style="margin-bottom: 0;">
                <label class="form-label">Preprocessing</label>
                <select id="select-norm-method" class="form-select">
                  <option value="percentile" selected>Robust Percentile (2-98%)</option>
                  <option value="minmax">Min-Max Scaling</option>
                  <option value="standard">Standard Z-Score</option>
                </select>
              </div>
              <div class="form-group" style="margin-bottom: 0;">
                <label class="form-label">Inference Mode</label>
                <select id="select-inference-mode" class="form-select">
                  <option value="tiled" selected>Tiled Overlap (512px)</option>
                  <option value="direct">Single Chip (256px)</option>
                </select>
              </div>
            </div>

            <!-- Inference Submission Trigger -->
            <button id="btn-run-inference" class="btn btn-primary btn-full" style="margin-top: 0.85rem;">
              <i data-lucide="satellite" style="width: 16px; height: 16px;"></i>
              Execute U-Net Segmentation
            </button>

            <!-- Loading Progress Indicator -->
            <div id="inference-progress" style="display: none; margin-top: 0.6rem; font-size: 0.76rem; color: var(--blue-700); text-align: center;">
              <div style="height: 4px; background: var(--ivory-300); border-radius: 2px; overflow: hidden; margin-bottom: 4px;">
                <div style="height: 100%; width: 100%; background: var(--coral-500); animation: pulse-ring 1s infinite;"></div>
              </div>
              <span id="inference-progress-label">Executing ResNet34 U-Net neural inference on SAR backscatter...</span>
            </div>

            <!-- Error Notification Banner -->
            <div id="inference-error-banner" style="display: none; margin-top: 0.6rem; padding: 0.5rem 0.75rem; background: var(--coral-100); border-left: 3px solid var(--coral-600); border-radius: 3px; font-size: 0.75rem; color: var(--coral-600);">
              <i data-lucide="alert-triangle" style="width: 14px; height: 14px; display: inline; vertical-align: -2px; margin-right: 4px;"></i>
              <span id="inference-error-msg">Failed to connect to backend server.</span>
            </div>

            <!-- SNAP & Preprocessing Compatibility Status -->
            <div id="snap-compat-banner" style="margin-top: 0.6rem; padding: 0.45rem 0.65rem; background: var(--ivory-50); border: 1px solid var(--border-subtle); border-radius: 4px; font-size: 0.70rem; color: var(--blue-700); display: flex; justify-content: space-between; align-items: center;">
              <span>ESA SNAP GPT: <strong id="snap-status-text">Checking...</strong></span>
              <span id="ais-conn-status-text" style="font-family: var(--font-mono);">AIS: Checking...</span>
            </div>
            <!-- Inference Results & Visualizer Container -->
            <div id="inference-results-card" class="card" style="display: none; margin-top: 1rem; border-color: var(--coral-500); background: var(--ivory-100);">
              <div class="card-header" style="margin-bottom: 0.5rem;">
                <div>
                  <h4 class="card-title" style="color: var(--blue-900); font-size: 0.95rem;">U-Net Segmentation Results</h4>
                  <p class="card-subtitle" id="inference-time-label">Completed in -- ms</p>
                </div>
                <span id="prediction-verdict-badge" class="status-pill coral">
                  Spill Detected
                </span>
              </div>

              <!-- Metrics Summary Grid -->
              <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0.5rem; margin-bottom: 0.75rem;">
                <div class="meta-field" style="background: var(--ivory-50); padding: 0.4rem; border-radius: 4px; border: 1px solid var(--border-subtle);">
                  <span class="meta-label">Spill Coverage</span>
                  <span id="result-coverage-val" class="meta-value" style="color: var(--coral-600); font-size: 0.95rem;">-- %</span>
                </div>
                <div class="meta-field" style="background: var(--ivory-50); padding: 0.4rem; border-radius: 4px; border: 1px solid var(--border-subtle);">
                  <span class="meta-label">Mean Confidence</span>
                  <span id="result-conf-val" class="meta-value" style="color: var(--blue-700); font-size: 0.95rem;">-- %</span>
                </div>
                <div class="meta-field" style="background: var(--ivory-50); padding: 0.4rem; border-radius: 4px; border: 1px solid var(--border-subtle);">
                  <span class="meta-label">Pixel Dimensions</span>
                  <span id="result-dim-val" class="meta-value" style="font-size: 0.8rem;">-- × --</span>
                </div>
                <div class="meta-field" style="background: var(--ivory-50); padding: 0.4rem; border-radius: 4px; border: 1px solid var(--border-subtle);">
                  <span class="meta-label">Inference Mode</span>
                  <span id="result-mode-val" class="meta-value" style="font-size: 0.8rem;">Tiled U-Net</span>
                </div>
              </div>

              <!-- Geospatial Postprocessing Measurements -->
              <div id="result-geo-section" style="margin-bottom: 0.75rem; padding: 0.55rem; background: var(--ivory-50); border-radius: 4px; border: 1px solid var(--border-subtle);">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.4rem;">
                  <span style="font-size: 0.7rem; font-weight: 700; color: var(--blue-900); text-transform: uppercase;">Geospatial Postprocessing (WGS84)</span>
                  <span id="result-poly-count" style="font-family: var(--font-mono); font-size: 0.7rem; color: var(--coral-600); font-weight: 700;">0 regions</span>
                </div>
                <div id="result-geo-available-grid" style="display: none; grid-template-columns: 1fr 1fr; gap: 0.4rem; font-size: 0.75rem;">
                  <div><span style="color: var(--blue-700);">Area:</span> <strong id="result-geo-area" style="font-family: var(--font-mono); color: var(--coral-600);">--</strong></div>
                  <div><span style="color: var(--blue-700);">Perimeter:</span> <strong id="result-geo-perim" style="font-family: var(--font-mono);">--</strong></div>
                  <div style="grid-column: span 2;"><span style="color: var(--blue-700);">Centroid:</span> <strong id="result-geo-centroid" style="font-family: var(--font-mono);">--</strong></div>
                  <div id="result-geo-regions-list" style="grid-column: span 2; margin-top: 0.25rem; font-family: var(--font-mono); font-size: 0.68rem; color: var(--blue-700);"></div>
                </div>
                <div id="result-geo-unavailable-msg" style="display: none; font-size: 0.72rem; color: var(--blue-700); font-style: italic;">
                  Geospatial measurements unavailable (input lacks CRS/geotransform).
                </div>
              </div>

              <!-- Visual View Switcher (Overlay vs Cleaned Mask vs Raw Mask vs Original) -->
              <div style="margin-bottom: 0.5rem;">
                <div style="display: flex; gap: 0.25rem; background: var(--ivory-200); padding: 0.2rem; border-radius: 4px; margin-bottom: 0.4rem;">
                  <button type="button" class="btn btn-sm btn-full active" id="btn-view-overlay" style="padding: 0.2rem 0.35rem; font-size: 0.70rem; background: var(--blue-600); color: white;">3-Panel</button>
                  <button type="button" class="btn btn-secondary btn-sm btn-full" id="btn-view-cleaned-mask" style="padding: 0.2rem 0.35rem; font-size: 0.70rem;">Cleaned</button>
                  <button type="button" class="btn btn-secondary btn-sm btn-full" id="btn-view-mask" style="padding: 0.2rem 0.35rem; font-size: 0.70rem;">Raw Mask</button>
                  <button type="button" class="btn btn-secondary btn-sm btn-full" id="btn-view-original" style="padding: 0.2rem 0.35rem; font-size: 0.70rem;">Original</button>
                </div>
                <div style="position: relative; border-radius: 4px; overflow: hidden; border: 1px solid var(--border-medium); background: #000; min-height: 180px; display: flex; align-items: center; justify-content: center;">
                  <img id="prediction-result-img" src="" alt="Prediction Result" style="width: 100%; height: auto; max-height: 240px; object-fit: contain; display: block;">
                </div>
              </div>
            </div>

            <!-- Model Benchmark Performance Card (Read-Only Established Test Metrics) -->
            <div class="card" style="margin-top: 1rem; background: var(--ivory-50); border: 1px solid var(--border-subtle);">
              <div class="card-header" style="margin-bottom: 0.5rem;">
                <div>
                  <h4 class="card-title" style="font-size: 0.88rem; color: var(--blue-900);">Model Evaluation Benchmark</h4>
                  <p class="card-subtitle" style="font-size: 0.68rem;">Established test set validation metrics (ResNet34 U-Net)</p>
                </div>
                <span class="status-pill" style="background: var(--blue-100); color: var(--blue-700); font-size: 0.68rem; padding: 0.15rem 0.4rem;">
                  Ground Truth
                </span>
              </div>
              <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.35rem; text-align: center;">
                <div style="padding: 0.35rem 0.2rem; background: var(--ivory-200); border-radius: 4px;">
                  <div style="font-size: 0.65rem; color: var(--blue-700); text-transform: uppercase; font-weight: 600;">Precision</div>
                  <div style="font-family: var(--font-mono); font-weight: 700; color: var(--blue-900); font-size: 0.82rem;">87.76%</div>
                </div>
                <div style="padding: 0.35rem 0.2rem; background: var(--ivory-200); border-radius: 4px;">
                  <div style="font-size: 0.65rem; color: var(--blue-700); text-transform: uppercase; font-weight: 600;">Recall</div>
                  <div style="font-family: var(--font-mono); font-weight: 700; color: var(--blue-900); font-size: 0.82rem;">89.40%</div>
                </div>
                <div style="padding: 0.35rem 0.2rem; background: var(--ivory-200); border-radius: 4px;">
                  <div style="font-size: 0.65rem; color: var(--blue-700); text-transform: uppercase; font-weight: 600;">F1-Score</div>
                  <div style="font-family: var(--font-mono); font-weight: 700; color: var(--coral-600); font-size: 0.82rem;">88.57%</div>
                </div>
                <div style="padding: 0.35rem 0.2rem; background: var(--ivory-200); border-radius: 4px;">
                  <div style="font-size: 0.65rem; color: var(--blue-700); text-transform: uppercase; font-weight: 600;">Global Dice</div>
                  <div style="font-family: var(--font-mono); font-weight: 700; color: var(--coral-600); font-size: 0.82rem;">88.57%</div>
                </div>
              </div>
              <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.35rem; text-align: center; margin-top: 0.35rem;">
                <div style="padding: 0.35rem 0.2rem; background: var(--ivory-200); border-radius: 4px;">
                  <div style="font-size: 0.65rem; color: var(--blue-700); text-transform: uppercase; font-weight: 600;">Mean Dice</div>
                  <div style="font-family: var(--font-mono); font-weight: 700; color: var(--blue-900); font-size: 0.82rem;">82.70%</div>
                </div>
                <div style="padding: 0.35rem 0.2rem; background: var(--ivory-200); border-radius: 4px;">
                  <div style="font-size: 0.65rem; color: var(--blue-700); text-transform: uppercase; font-weight: 600;">Global IoU</div>
                  <div style="font-family: var(--font-mono); font-weight: 700; color: var(--blue-900); font-size: 0.82rem;">79.49%</div>
                </div>
                <div style="padding: 0.35rem 0.2rem; background: var(--ivory-200); border-radius: 4px;">
                  <div style="font-size: 0.65rem; color: var(--blue-700); text-transform: uppercase; font-weight: 600;">Mean IoU</div>
                  <div style="font-family: var(--font-mono); font-weight: 700; color: var(--blue-900); font-size: 0.82rem;">73.27%</div>
                </div>
              </div>
            </div>
          </div>

          <!-- Detected Incidents List -->
          <div>
            <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.75rem; gap: 0.5rem;">
              <h4 style="font-family: var(--font-serif); font-size: 1.05rem; font-weight: 600; color: var(--blue-900);">
                Detected Slick Incidents (<span id="incident-count-val">${incidents.length}</span>)
              </h4>
              <button type="button" id="btn-toggle-demo" class="btn btn-secondary btn-sm" style="font-size: 0.68rem; padding: 0.2rem 0.5rem;">
                ${App.state.demoMode ? 'Exit Demo Mode' : 'Load Demo Case'}
              </button>
            </div>

            <div id="incidents-list-container" style="display: flex; flex-direction: column; gap: 0.75rem;">
              ${incidents.length === 0 ? `
                <div class="card" style="background: var(--ivory-50); border: 1px dashed var(--border-medium); text-align: center; padding: 1.25rem 1rem;">
                  <div style="font-size: 0.82rem; font-weight: 600; color: var(--blue-900);">No Active Detections</div>
                  <p style="font-size: 0.74rem; color: var(--blue-700); margin-top: 0.25rem;">
                    Upload a SAR image or select a Sentinel-1 catalog scene above to run U-Net segmentation, or click <strong>Load Demo Case</strong> to inspect sample data.
                  </p>
                </div>
              ` : incidents.map(inc => `
                <div class="incident-card ${inc.id === App.state.activeIncidentId ? 'selected' : ''}" data-incident-id="${inc.id}">
                  <div style="display: flex; align-items: center; justify-content: space-between;">
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                      <span style="font-family: var(--font-mono); font-weight: 700; color: var(--blue-900); font-size: 0.88rem;">${inc.id}</span>
                      <span class="status-pill coral">${inc.severity}</span>
                      ${inc.isDemo ? '<span class="status-pill" style="background: var(--ivory-300); color: var(--blue-800); font-size: 0.65rem;">DEMO</span>' : ''}
                    </div>
                    <span style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--coral-600); font-weight: 700;">
                      ${inc.modelConfidence != null ? `${inc.modelConfidence}% conf` : 'N/A'}
                    </span>
                  </div>

                  <p style="font-size: 0.78rem; color: var(--blue-700); margin-top: 0.35rem;">
                    <i data-lucide="map-pin" style="width: 12px; height: 12px; display: inline; vertical-align: -1px; margin-right: 2px;"></i>
                    ${inc.locationName}
                  </p>

                  <div class="incident-meta-grid">
                    <div class="meta-field">
                      <span class="meta-label">Geodesic Area</span>
                      <span class="meta-value" style="color: var(--coral-600);">${inc.areaKm2 != null ? `${inc.areaKm2} km²` : 'Unavailable'}</span>
                    </div>
                    <div class="meta-field">
                      <span class="meta-label">Perimeter</span>
                      <span class="meta-value">${inc.perimeterKm != null ? `${inc.perimeterKm} km` : 'Unavailable'}</span>
                    </div>
                    <div class="meta-field">
                      <span class="meta-label">Regions</span>
                      <span class="meta-value">${inc.polygon_count != null ? inc.polygon_count : '--'}</span>
                    </div>
                    <div class="meta-field">
                      <span class="meta-label">Status</span>
                      <span class="meta-value" style="font-size: 0.72rem; color: var(--blue-600);">${inc.status}</span>
                    </div>
                  </div>

                  <div style="display: flex; gap: 0.5rem; margin-top: 0.25rem;">
                    <button class="btn btn-secondary btn-sm btn-full btn-inspect-drift" data-incident-id="${inc.id}">
                      Inspect & Model Drift
                      <i data-lucide="arrow-right" style="width: 14px; height: 14px;"></i>
                    </button>
                  </div>
                </div>
              `).join('')}
            </div>
          </div>
        </div>
      </div>
    `;
  },

  initMap() {
    const activeInc = App.getActiveIncident();
    const defaultCenter = activeInc && activeInc.centroid ? activeInc.centroid : [24.812, 57.240];

    if (this.map) {
      this.map.remove();
    }

    this.map = L.map('monitor-map', {
      zoomControl: true,
      attributionControl: false
    }).setView(defaultCenter, 9);

    // Cartographic Maritime Tile Layer (Warm Ivory Tone)
    L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png', {
      maxZoom: 18,
      subdomains: 'abcd'
    }).addTo(this.map);

    // Draw Demo Spill Polygon only when Demo Mode is explicitly active
    if (App.state.demoMode && activeInc && activeInc.isDemo) {
      const spillPolygonCoords = [
        [24.845, 57.210],
        [24.830, 57.265],
        [24.805, 57.285],
        [24.780, 57.250],
        [24.795, 57.215],
        [24.820, 57.195]
      ];
      this.spillLayer = L.polygon(spillPolygonCoords, {
        color: '#EF8557',
        weight: 2.5,
        fillColor: '#EF8557',
        fillOpacity: 0.45,
        dashArray: '4, 2'
      }).addTo(this.map);
      this.spillLayer.bindPopup(`
        <div style="font-family: var(--font-sans); padding: 4px;">
          <div style="font-weight: 700; color: #226192; font-size: 13px; margin-bottom: 4px;">
            Demo Incident ${activeInc.id}
          </div>
          <div style="font-family: var(--font-mono); font-size: 11px; line-height: 1.5;">
            • Area: <strong>${activeInc.areaKm2} km²</strong><br>
            • Perimeter: <strong>${activeInc.perimeterKm} km</strong><br>
            • Status: <strong>Simulated Demo Case</strong>
          </div>
        </div>
      `);
    }

    // Render active prediction GeoJSON if present
    const pred = App.state.activePrediction;
    if (pred && pred.geojson && pred.geojson.features && pred.geojson.features.length > 0) {
      this.renderGeoJsonOnMap(pred.geojson);
    }

    // AIS Vessel Layer Group
    this.aisLayerGroup = L.layerGroup().addTo(this.map);
    this.loadAndRenderAISVessels();
    this.loadSatelliteScenes();
  },

  renderGeoJsonOnMap(geojson) {
    if (!this.map) return;
    if (this.geojsonLayer) {
      this.map.removeLayer(this.geojsonLayer);
      this.geojsonLayer = null;
    }
    if (geojson && geojson.features && geojson.features.length > 0) {
      this.geojsonLayer = L.geoJSON(geojson, {
        style: {
          color: '#EF8557',
          weight: 2.5,
          fillColor: '#EF8557',
          fillOpacity: 0.45
        },
        onEachFeature: (feature, layer) => {
          const props = feature.properties || {};
          layer.bindPopup(`
            <div style="font-family: var(--font-sans); padding: 4px;">
              <div style="font-weight: 700; color: #226192; font-size: 12px;">Detected Spill Region #${props.region_id || ''}</div>
              <div style="font-family: var(--font-mono); font-size: 11px; margin-top: 3px;">
                • Area: <strong>${(props.area_m2 || 0).toLocaleString()} m²</strong> (${props.area_hectares || 0} ha)<br>
                • Perimeter: <strong>${(props.perimeter_m || 0).toLocaleString()} m</strong><br>
                • Centroid: <strong>${props.centroid_lat}, ${props.centroid_lon}</strong>
              </div>
            </div>
          `);
        }
      }).addTo(this.map);
      this.map.fitBounds(this.geojsonLayer.getBounds(), { padding: [30, 30], maxZoom: 13 });
    }
  },

  async loadSatelliteScenes() {
    const selectEl = document.getElementById('select-sar-scene');
    const sourceBadge = document.getElementById('catalog-source-badge');
    const snapText = document.getElementById('snap-status-text');
    const aisText = document.getElementById('ais-conn-status-text');

    if (!App.state.providerStatus) {
      App.state.providerStatus = await OceanTraceApi.getProviderStatus();
    }
    const status = App.state.providerStatus;
    if (snapText && status?.snap_preprocessing) {
      snapText.textContent = status.snap_preprocessing.snap_available ? 'Installed' : 'Unavailable (SNAP not installed)';
      snapText.style.color = status.snap_preprocessing.snap_available ? '#137333' : 'var(--coral-600)';
    }
    if (aisText && status?.ais_provider) {
      const a = status.ais_provider;
      aisText.textContent = a.is_simulated ? 'AIS: Simulator' : (a.connected ? 'AIS: Live Connected' : 'AIS: Disconnected');
      aisText.style.color = a.is_simulated ? 'var(--blue-700)' : (a.connected ? '#137333' : 'var(--coral-600)');
    }
    const prov = status?.satellite_provider;
    if (sourceBadge && prov) {
      sourceBadge.textContent = prov.is_simulated ? 'Simulator' : 'Live CDSE';
      sourceBadge.style.background = prov.is_simulated ? 'var(--ivory-300)' : '#E6F4EA';
      sourceBadge.style.color = prov.is_simulated ? 'var(--blue-800)' : '#137333';
    }
    try {
      const scenes = await OceanTraceApi.searchSatelliteScenes();
      App.state.satelliteScenes = scenes;
      if (!selectEl) return;
      if (!scenes || scenes.length === 0) {
        selectEl.innerHTML = '<option value="">No Sentinel-1 scenes available</option>';
        return;
      }
      if (!App.state.selectedSceneId) {
        App.state.selectedSceneId = scenes[0].scene_id;
      }
      selectEl.innerHTML = scenes.map(s =>
        `<option value="${s.scene_id}" ${s.scene_id === App.state.selectedSceneId ? 'selected' : ''}>${s.scene_name} (${s.scene_id.substring(0, 22)}...)</option>`
      ).join('');
      this.updateSelectedSceneUI(App.state.selectedSceneId);
    } catch (err) {
      if (selectEl) {
        selectEl.innerHTML = '<option value="">Failed to load satellite catalog</option>';
      }
    }
  },

  updateSelectedSceneUI(sceneId) {
    const scene = (App.state.satelliteScenes || []).find(s => s.scene_id === sceneId);
    const metaBox = document.getElementById('catalog-scene-meta');
    if (!scene) {
      if (metaBox) metaBox.style.display = 'none';
      return;
    }
    App.state.selectedSceneId = scene.scene_id;
    if (metaBox) {
      metaBox.style.display = 'block';
      const previewEl = document.getElementById('catalog-scene-preview');
      if (previewEl && scene.preview_url) {
        previewEl.src = OceanTraceApi.resolveAssetUrl(scene.preview_url);
      }
      const sensorEl = document.getElementById('catalog-meta-sensor');
      if (sensorEl) sensorEl.textContent = `${scene.sensor} · ${scene.polarization}`;
      const timeEl = document.getElementById('catalog-meta-time');
      if (timeEl) timeEl.textContent = `${scene.acquisition_utc} · Orbit ${scene.orbit}`;
      const compatEl = document.getElementById('catalog-meta-compat');
      if (compatEl) {
        compatEl.textContent = scene.is_compatible_unet ? 'U-Net Compatible SAR Raster' : 'Incompatible Format';
        compatEl.style.color = scene.is_compatible_unet ? '#137333' : 'var(--coral-600)';
      }
    }

    // Update HUD pill
    const hud = document.getElementById('monitor-hud-pill');
    if (hud) {
      hud.innerHTML = `
        <div><span style="color: var(--blue-300);">SCENE:</span> ${scene.scene_id}</div>
        <div><span style="color: var(--blue-300);">ORBIT:</span> ${scene.orbit}</div>
        <div><span style="color: var(--blue-300);">RES:</span> ${scene.resolution}</div>
        <div><span style="color: var(--blue-300);">POL:</span> ${scene.polarization}</div>
      `;
    }

    // Update SAR footprint rectangle on map
    if (this.map && scene.bounds) {
      if (this.sarLayer) {
        this.map.removeLayer(this.sarLayer);
      }
      this.sarLayer = L.rectangle(scene.bounds, {
        color: '#226192',
        weight: 1.5,
        dashArray: '6, 6',
        fillColor: '#226192',
        fillOpacity: 0.05
      }).addTo(this.map);
      this.sarLayer.bindTooltip(`${scene.sensor} Footprint [${scene.orbit}]`, { permanent: false, direction: 'top' });
    }
  },

  async loadAndRenderAISVessels() {
    if (!this.aisLayerGroup) return;
    this.aisLayerGroup.clearLayers();

    try {
      const vessels = await OceanTraceApi.getAISVessels();
      vessels.forEach(v => {
        const isDark = v.ais_status && v.ais_status.includes('Dark');
        const isStale = Boolean(v.is_stale);
        const isLive = v.data_source === 'live_aisstream';
        const markerColor = (isDark || isStale) ? '#EF8557' : '#226192';

        // Render vessel position marker
        const shipIcon = L.divIcon({
          className: 'custom-ship-marker',
          html: `
            <div style="width: 14px; height: 14px; border-radius: 3px; background: ${markerColor}; border: 1.5px solid white; transform: rotate(${v.heading_deg}deg); box-shadow: 0 1px 4px rgba(0,0,0,0.3);">
            </div>
          `,
          iconSize: [14, 14],
          iconAnchor: [7, 7]
        });

        const marker = L.marker([v.latitude, v.longitude], { icon: shipIcon });
        marker.bindPopup(`
          <div style="font-family: var(--font-sans); padding: 4px; min-width: 190px;">
            <div style="display: flex; justify-content: space-between; align-items: center; gap: 0.4rem;">
              <span style="font-weight: 700; color: var(--blue-900); font-size: 13px;">${v.vessel_name}</span>
              <span style="font-size: 9px; padding: 1px 4px; border-radius: 3px; background: ${isLive ? '#E6F4EA' : '#EAE6DE'}; color: ${isLive ? '#137333' : '#0F293F'}; font-family: var(--font-mono);">${isLive ? 'LIVE AIS' : 'SIMULATOR'}</span>
            </div>
            <div style="font-size: 11px; color: var(--blue-700);">${v.vessel_type} · ${v.flag}</div>
            <div style="font-family: var(--font-mono); font-size: 10px; margin-top: 4px; line-height: 1.4;">
              • MMSI: <strong>${v.mmsi}</strong><br>
              • Speed: <strong>${v.speed_knots} kn</strong> @ ${v.heading_deg}°<br>
              • Updated: <strong>${v.timestamp_utc}</strong><br>
              • Status: <strong style="color: ${(isDark || isStale) ? 'var(--coral-600)' : '#137333'};">${v.ais_status}</strong>
            </div>
          </div>
        `);
        this.aisLayerGroup.addLayer(marker);

        // Render historical movement tracks if available
        if (v.trajectory && v.trajectory.length > 1) {
          const trackCoords = v.trajectory.map(pt => [pt.latitude, pt.longitude]);
          const trackLine = L.polyline(trackCoords, {
            color: markerColor,
            weight: 1.5,
            opacity: 0.65,
            dashArray: isDark ? '4, 4' : null
          });
          trackLine.bindTooltip(`${v.vessel_name} Track`, { permanent: false });
          this.aisLayerGroup.addLayer(trackLine);
        }
      });
    } catch (e) {
      console.warn("Failed to load AIS vessels on map:", e);
    }
  },

  uploadedFile: null,
  currentResult: null,

  bindEvents() {
    // Mode toggling (Upload vs Catalog)
    const btnUploadMode = document.getElementById('btn-mode-upload');
    const btnCatalogMode = document.getElementById('btn-mode-catalog');
    const uploadSec = document.getElementById('sar-upload-section');
    const catalogSec = document.getElementById('sar-catalog-section');

    if (btnUploadMode && btnCatalogMode) {
      btnUploadMode.addEventListener('click', () => {
        this.ingestionMode = 'upload';
        btnUploadMode.style.background = 'var(--blue-600)';
        btnUploadMode.style.color = 'white';
        btnUploadMode.style.borderColor = 'var(--blue-600)';
        btnCatalogMode.style.background = '';
        btnCatalogMode.style.color = '';
        btnCatalogMode.style.borderColor = '';
        uploadSec.style.display = 'block';
        catalogSec.style.display = 'none';
      });

      btnCatalogMode.addEventListener('click', () => {
        this.ingestionMode = 'catalog';
        btnCatalogMode.style.background = 'var(--blue-600)';
        btnCatalogMode.style.color = 'white';
        btnCatalogMode.style.borderColor = 'var(--blue-600)';
        btnUploadMode.style.background = '';
        btnUploadMode.style.color = '';
        btnUploadMode.style.borderColor = '';
        uploadSec.style.display = 'none';
        catalogSec.style.display = 'block';
        if (App.state.satelliteScenes.length === 0) {
          this.loadSatelliteScenes();
        }
      });
    }

    const sceneSelect = document.getElementById('select-sar-scene');
    if (sceneSelect) {
      sceneSelect.addEventListener('change', (e) => {
        this.updateSelectedSceneUI(e.target.value);
      });
    }

    const demoBtn = document.getElementById('btn-toggle-demo');
    if (demoBtn) {
      demoBtn.addEventListener('click', () => {
        if (App.state.demoMode) {
          App.disableDemoMode();
        } else {
          App.enableDemoMode();
        }
      });
    }

    // Drag and drop & file selection
    const dropzone = document.getElementById('sar-dropzone');
    const fileInput = document.getElementById('sar-file-input');
    const previewBar = document.getElementById('sar-file-preview-bar');
    const previewThumb = document.getElementById('sar-preview-thumb');
    const fileNameEl = document.getElementById('sar-file-name');
    const fileSizeEl = document.getElementById('sar-file-size');
    const clearBtn = document.getElementById('btn-clear-upload');

    if (dropzone && fileInput) {
      dropzone.addEventListener('click', () => fileInput.click());

      dropzone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropzone.style.borderColor = 'var(--coral-500)';
        dropzone.style.background = 'var(--coral-50)';
      });

      dropzone.addEventListener('dragleave', (e) => {
        e.preventDefault();
        dropzone.style.borderColor = 'var(--border-strong)';
        dropzone.style.background = 'var(--ivory-50)';
      });

      dropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropzone.style.borderColor = 'var(--border-strong)';
        dropzone.style.background = 'var(--ivory-50)';
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          this.handleFileSelected(e.dataTransfer.files[0]);
        }
      });

      fileInput.addEventListener('change', (e) => {
        if (e.target.files && e.target.files.length > 0) {
          this.handleFileSelected(e.target.files[0]);
        }
      });
    }

    if (clearBtn) {
      clearBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        this.uploadedFile = null;
        if (fileInput) fileInput.value = '';
        if (previewBar) previewBar.style.display = 'none';
        if (dropzone) dropzone.style.display = 'block';
        if (previewThumb) { previewThumb.src = ''; previewThumb.style.display = 'none'; }
      });
    }

    // Threshold slider
    const threshInput = document.getElementById('input-threshold');
    const threshDisplay = document.getElementById('threshold-val-display');
    if (threshInput && threshDisplay) {
      threshInput.addEventListener('input', (e) => {
        threshDisplay.textContent = parseFloat(e.target.value).toFixed(2);
      });
    }

    // Result view tabs (Overlay / Cleaned Mask / Raw Mask / Original)
    const btnViewOverlay = document.getElementById('btn-view-overlay');
    const btnViewCleaned = document.getElementById('btn-view-cleaned-mask');
    const btnViewMask = document.getElementById('btn-view-mask');
    const btnViewOrig = document.getElementById('btn-view-original');
    const resultImg = document.getElementById('prediction-result-img');

    const updateViewTabs = (activeBtn, url) => {
      [btnViewOverlay, btnViewCleaned, btnViewMask, btnViewOrig].forEach(btn => {
        if (!btn) return;
        btn.classList.remove('active');
        btn.style.background = '';
        btn.style.color = '';
      });
      activeBtn.classList.add('active');
      activeBtn.style.background = 'var(--blue-600)';
      activeBtn.style.color = 'white';
      if (resultImg && url) {
        resultImg.src = url;
      }
    };

    if (btnViewOverlay && btnViewMask && btnViewOrig) {
      btnViewOverlay.addEventListener('click', () => {
        if (this.currentResult) {
          updateViewTabs(btnViewOverlay, OceanTraceApi.resolveAssetUrl(this.currentResult.overlay_url));
        }
      });
      if (btnViewCleaned) {
        btnViewCleaned.addEventListener('click', () => {
          if (this.currentResult && this.currentResult.cleaned_mask_url) {
            updateViewTabs(btnViewCleaned, OceanTraceApi.resolveAssetUrl(this.currentResult.cleaned_mask_url));
          }
        });
      }
      btnViewMask.addEventListener('click', () => {
        if (this.currentResult) {
          updateViewTabs(btnViewMask, OceanTraceApi.resolveAssetUrl(this.currentResult.mask_url));
        }
      });
      btnViewOrig.addEventListener('click', () => {
        if (this.currentResult) {
          updateViewTabs(btnViewOrig, OceanTraceApi.resolveAssetUrl(this.currentResult.original_url || this.currentResult.original_image_url));
        }
      });
    }

    // Inspect and Model Drift buttons
    document.querySelectorAll('.btn-inspect-drift').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const incId = e.currentTarget.dataset.incidentId;
        App.state.activeIncidentId = incId;
        App.navigateTo('forensics');
      });
    });

    // Run inference button
    const runBtn = document.getElementById('btn-run-inference');
    if (runBtn) {
      runBtn.addEventListener('click', async () => {
        await this.executeInference();
      });
    }

    // AIS toggle button
    const btnToggleAis = document.getElementById('btn-toggle-ais');
    if (btnToggleAis) {
      btnToggleAis.addEventListener('click', () => {
        if (!this.map || !this.aisLayerGroup) return;
        if (this.map.hasLayer(this.aisLayerGroup)) {
          this.map.removeLayer(this.aisLayerGroup);
          btnToggleAis.classList.remove('active');
        } else {
          this.map.addLayer(this.aisLayerGroup);
          btnToggleAis.classList.add('active');
        }
      });
    }

    // SAR footprint toggle button
    const btnToggleSar = document.getElementById('btn-toggle-sar');
    if (btnToggleSar) {
      btnToggleSar.addEventListener('click', () => {
        if (!this.map || !this.sarLayer) return;
        if (this.map.hasLayer(this.sarLayer)) {
          this.map.removeLayer(this.sarLayer);
          btnToggleSar.classList.remove('active');
        } else {
          this.map.addLayer(this.sarLayer);
          btnToggleSar.classList.add('active');
        }
      });
    }

    // Slick toggle button
    const btnToggleSlick = document.getElementById('btn-toggle-slick');
    if (btnToggleSlick) {
      btnToggleSlick.addEventListener('click', () => {
        if (!this.map || !this.spillLayer) return;
        if (this.map.hasLayer(this.spillLayer)) {
          this.map.removeLayer(this.spillLayer);
          btnToggleSlick.classList.remove('active');
        } else {
          this.map.addLayer(this.spillLayer);
          btnToggleSlick.classList.add('active');
        }
      });
    }

    // Reset view
    const resetBtn = document.getElementById('btn-reset-map');
    if (resetBtn) {
      resetBtn.addEventListener('click', () => {
        const incident = App.getActiveIncident();
        const center = incident && incident.centroid ? incident.centroid : [24.812, 57.240];
        this.map.setView(center, 10);
      });
    }
  },

  handleFileSelected(file) {
    const validExtensions = ['.png', '.jpg', '.jpeg', '.tif', '.tiff', '.geotiff'];
    const fileName = file.name.toLowerCase();
    const isValid = validExtensions.some(ext => fileName.endsWith(ext));

    const errBanner = document.getElementById('inference-error-banner');
    const errMsg = document.getElementById('inference-error-msg');

    if (!isValid) {
      if (errBanner && errMsg) {
        errMsg.textContent = `Unsupported file type: ${file.name}. Please select a PNG, JPG, or GeoTIFF.`;
        errBanner.style.display = 'block';
      }
      return;
    }

    // Check size limit (100MB)
    if (file.size > 100 * 1024 * 1024) {
      if (errBanner && errMsg) {
        errMsg.textContent = `File size exceeds 100MB limit (${(file.size / (1024*1024)).toFixed(1)} MB).`;
        errBanner.style.display = 'block';
      }
      return;
    }

    if (errBanner) errBanner.style.display = 'none';
    this.uploadedFile = file;

    const previewBar = document.getElementById('sar-file-preview-bar');
    const dropzone = document.getElementById('sar-dropzone');
    const fileNameEl = document.getElementById('sar-file-name');
    const fileSizeEl = document.getElementById('sar-file-size');
    const previewThumb = document.getElementById('sar-preview-thumb');

    if (fileNameEl) fileNameEl.textContent = file.name;
    if (fileSizeEl) fileSizeEl.textContent = `${(file.size / (1024 * 1024)).toFixed(2)} MB · ${file.type || 'image/sar'}`;
    if (dropzone) dropzone.style.display = 'none';
    if (previewBar) previewBar.style.display = 'flex';

    // Show image preview thumbnail if browser-renderable
    if (file.type.startsWith('image/') && !fileName.endsWith('.tif') && !fileName.endsWith('.tiff') && !fileName.endsWith('.geotiff')) {
      const reader = new FileReader();
      reader.onload = (e) => {
        if (previewThumb) {
          previewThumb.src = e.target.result;
          previewThumb.style.display = 'block';
        }
      };
      reader.readAsDataURL(file);
    } else {
      if (previewThumb) previewThumb.style.display = 'none';
    }
  },

  async executeInference() {
    const runBtn = document.getElementById('btn-run-inference');
    const prog = document.getElementById('inference-progress');
    const errBanner = document.getElementById('inference-error-banner');
    const errMsg = document.getElementById('inference-error-msg');
    const resultsCard = document.getElementById('inference-results-card');

    if (errBanner) errBanner.style.display = 'none';

    // Collect parameters
    const thresholdInput = document.getElementById('input-threshold');
    const threshold = thresholdInput ? parseFloat(thresholdInput.value) : 0.5;
    const normSelect = document.getElementById('select-norm-method');
    const normMethod = normSelect ? normSelect.value : 'percentile';
    const modeSelect = document.getElementById('select-inference-mode');
    const inferenceMode = modeSelect ? modeSelect.value : 'tiled';

    let fileToAnalyze = null;
    let selectedScene = null;

    if (this.ingestionMode === 'catalog') {
      const sceneId = App.state.selectedSceneId || (document.getElementById('select-sar-scene')?.value);
      selectedScene = (App.state.satelliteScenes || []).find(s => s.scene_id === sceneId) || null;
      if (!sceneId) {
        if (errBanner && errMsg) {
          errMsg.textContent = 'Please select a Sentinel-1 catalog scene first.';
          errBanner.style.display = 'block';
        }
        return;
      }
      try {
        runBtn.disabled = true;
        if (prog) prog.style.display = 'block';
        const progLabel = document.getElementById('inference-progress-label');
        if (progLabel) progLabel.textContent = `Downloading Sentinel-1 scene ${sceneId}...`;
        fileToAnalyze = await OceanTraceApi.downloadSatelliteSceneFile(sceneId);
        if (progLabel) progLabel.textContent = 'Executing ResNet34 U-Net neural inference on downloaded SAR scene...';
      } catch (dlErr) {
        runBtn.disabled = false;
        if (prog) prog.style.display = 'none';
        if (errBanner && errMsg) {
          errMsg.textContent = dlErr.message || 'Failed to download Sentinel-1 scene.';
          errBanner.style.display = 'block';
        }
        return;
      }
    } else {
      fileToAnalyze = this.uploadedFile;
      if (!fileToAnalyze) {
        if (errBanner && errMsg) {
          errMsg.textContent = 'Please upload a PNG, JPG, or GeoTIFF SAR image, or switch to Catalog Scene mode.';
          errBanner.style.display = 'block';
        }
        return;
      }
    }

    try {
      runBtn.disabled = true;
      if (prog) prog.style.display = 'block';

      const options = {
        threshold: threshold,
        normMethod: normMethod,
        tileSize: inferenceMode === 'tiled' ? 512 : 256,
        overlap: 64
      };

      const result = await OceanTraceApi.predictSpill(fileToAnalyze, options);
      this.currentResult = result;

      const covPct = result.spill_coverage_percentage ?? result.oil_spill_coverage_pct ?? 0;
      const confPct = result.confidence != null
        ? result.confidence * 100
        : (result.mean_confidence_pct ?? null);
      const dims = Array.isArray(result.input_dimensions)
        ? { height: result.input_dimensions[0], width: result.input_dimensions[1] }
        : (result.dimensions || { width: 0, height: 0 });

      // Populate results card
      if (resultsCard) {
        resultsCard.style.display = 'block';

        const timeLabel = document.getElementById('inference-time-label');
        if (timeLabel) timeLabel.textContent = `Completed in ${result.processing_time_ms.toFixed(1)} ms · ID: ${result.prediction_id.substring(0, 8)}`;

        const verdictBadge = document.getElementById('prediction-verdict-badge');
        if (verdictBadge) {
          verdictBadge.textContent = result.spill_detected ? 'Spill Detected' : 'No Spill Detected';
          verdictBadge.className = result.spill_detected ? 'status-pill coral' : 'status-pill live';
        }

        const covVal = document.getElementById('result-coverage-val');
        if (covVal) covVal.textContent = `${covPct.toFixed(2)} %`;

        const confVal = document.getElementById('result-conf-val');
        if (confVal) {
          confVal.textContent = confPct != null ? `${confPct.toFixed(1)} %` : 'N/A';
        }

        const dimVal = document.getElementById('result-dim-val');
        if (dimVal) dimVal.textContent = `${dims.width} × ${dims.height} px`;

        const modeVal = document.getElementById('result-mode-val');
        if (modeVal) modeVal.textContent = result.tiled_inference ? 'Tiled U-Net' : 'Direct U-Net';

        // Populate Geospatial Postprocessing Measurements
        const polyCountEl = document.getElementById('result-poly-count');
        const geoGrid = document.getElementById('result-geo-available-grid');
        const geoUnavail = document.getElementById('result-geo-unavailable-msg');
        const geoAreaEl = document.getElementById('result-geo-area');
        const geoPerimEl = document.getElementById('result-geo-perim');
        const geoCentroidEl = document.getElementById('result-geo-centroid');
        const geoRegionsList = document.getElementById('result-geo-regions-list');

        if (polyCountEl) {
          polyCountEl.textContent = `${result.polygon_count || 0} region${result.polygon_count === 1 ? '' : 's'}`;
        }

        if (result.geospatial_measurements_available) {
          if (geoGrid) geoGrid.style.display = 'grid';
          if (geoUnavail) geoUnavail.style.display = 'none';
          if (geoAreaEl) {
            const m2 = result.spill_area_m2 || 0;
            const ha = result.spill_area_hectares || 0;
            geoAreaEl.textContent = `${m2.toLocaleString()} m² (${ha.toFixed(2)} ha)`;
          }
          if (geoPerimEl) {
            const perim = result.spill_perimeter_m || 0;
            geoPerimEl.textContent = `${perim.toLocaleString()} m`;
          }
          if (geoCentroidEl) {
            geoCentroidEl.textContent = result.centroid
              ? `${result.centroid.lat.toFixed(5)}°, ${result.centroid.lon.toFixed(5)}°`
              : 'None (no slick polygons)';
          }
          if (geoRegionsList) {
            const polys = result.individual_polygons || [];
            geoRegionsList.innerHTML = polys.length > 0
              ? polys.slice(0, 4).map(p =>
                  `• Region #${p.region_id}: ${p.area_m2.toLocaleString()} m² | Perim: ${p.perimeter_m.toLocaleString()} m`
                ).join('<br>') + (polys.length > 4 ? `<br>+ ${polys.length - 4} more regions` : '')
              : '';
          }
        } else {
          if (geoGrid) geoGrid.style.display = 'none';
          if (geoUnavail) {
            geoUnavail.style.display = 'block';
            geoUnavail.textContent = result.geospatial_unavailable_reason ||
              'Geospatial measurements unavailable (input lacks CRS/geotransform).';
          }
        }

        // Render GeoJSON polygons on Leaflet map if available
        if (this.map) {
          if (this.geojsonLayer) {
            this.map.removeLayer(this.geojsonLayer);
            this.geojsonLayer = null;
          }
          if (result.geojson && result.geojson.features && result.geojson.features.length > 0) {
            this.geojsonLayer = L.geoJSON(result.geojson, {
              style: {
                color: '#EF8557',
                weight: 2.5,
                fillColor: '#EF8557',
                fillOpacity: 0.45
              },
              onEachFeature: (feature, layer) => {
                const props = feature.properties || {};
                layer.bindPopup(`
                  <div style="font-family: var(--font-sans); padding: 4px;">
                    <div style="font-weight: 700; color: #226192; font-size: 12px;">Detected Spill Region #${props.region_id || ''}</div>
                    <div style="font-family: var(--font-mono); font-size: 11px; margin-top: 3px;">
                      • Area: <strong>${(props.area_m2 || 0).toLocaleString()} m²</strong> (${props.area_hectares || 0} ha)<br>
                      • Perimeter: <strong>${(props.perimeter_m || 0).toLocaleString()} m</strong><br>
                      • Centroid: <strong>${props.centroid_lat}, ${props.centroid_lon}</strong>
                    </div>
                  </div>
                `);
              }
            }).addTo(this.map);
            this.map.fitBounds(this.geojsonLayer.getBounds(), { padding: [30, 30], maxZoom: 13 });
          }
        }

        // Set default image to overlay
        const resultImg = document.getElementById('prediction-result-img');
        if (resultImg) {
          resultImg.src = OceanTraceApi.resolveAssetUrl(result.overlay_url);
        }

        // Reset visual tabs
        const btnViewOverlay = document.getElementById('btn-view-overlay');
        const btnViewCleaned = document.getElementById('btn-view-cleaned-mask');
        const btnViewMask = document.getElementById('btn-view-mask');
        const btnViewOrig = document.getElementById('btn-view-original');
        if (btnViewOverlay && btnViewMask && btnViewOrig) {
          [btnViewCleaned, btnViewMask, btnViewOrig].forEach(b => {
            if (!b) return;
            b.classList.remove('active');
            b.style.background = '';
            b.style.color = '';
          });
          btnViewOverlay.classList.add('active');
          btnViewOverlay.style.background = 'var(--blue-600)';
          btnViewOverlay.style.color = 'white';
        }
      }

      // Record unified detection result & create incident if spill detected
      const newIncident = App.recordDetection(result, selectedScene);
      if (newIncident) {
        this.refreshIncidentsListDOM();

        // Query backend spatial-temporal correlation engine if georeferenced
        if (newIncident.georeferenced && newIncident.centroid) {
          try {
            const candidates = await OceanTraceApi.correlateVesselsWithSpill(
              newIncident.centroid[0],
              newIncident.centroid[1],
              newIncident.timestamp_utc,
              50.0
            );
            App.state.correlationCandidates = candidates || [];
            if (candidates && candidates.length > 0) {
              App.state.selectedCandidate = candidates[0];
            }
          } catch (corrErr) {
            console.warn("[OceanTrace] Correlation query error:", corrErr);
          }
        }
      }

    } catch (err) {
      console.error('[OceanTrace] Inference failed:', err);
      if (errBanner && errMsg) {
        errMsg.textContent = err.message || 'Inference execution failed.';
        errBanner.style.display = 'block';
      }
    } finally {
      runBtn.disabled = false;
      if (prog) prog.style.display = 'none';
      if (window.lucide) lucide.createIcons();
    }
  },

  refreshIncidentsListDOM() {
    const incidents = Object.values(App.state.incidents);
    const countEl = document.getElementById('incident-count-val');
    if (countEl) countEl.textContent = incidents.length;

    const listEl = document.getElementById('incidents-list-container');
    if (!listEl) return;

    listEl.innerHTML = incidents.map(inc => `
      <div class="incident-card ${inc.id === App.state.activeIncidentId ? 'selected' : ''}" data-incident-id="${inc.id}">
        <div style="display: flex; align-items: center; justify-content: space-between;">
          <div style="display: flex; align-items: center; gap: 0.5rem;">
            <span style="font-family: var(--font-mono); font-weight: 700; color: var(--blue-900); font-size: 0.88rem;">${inc.id}</span>
            <span class="status-pill coral">${inc.severity}</span>
            ${inc.isDemo ? '<span class="status-pill" style="background: var(--ivory-300); color: var(--blue-800); font-size: 0.65rem;">DEMO</span>' : ''}
          </div>
          <span style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--coral-600); font-weight: 700;">
            ${inc.modelConfidence != null ? `${inc.modelConfidence}% conf` : 'N/A'}
          </span>
        </div>

        <p style="font-size: 0.78rem; color: var(--blue-700); margin-top: 0.35rem;">
          <i data-lucide="map-pin" style="width: 12px; height: 12px; display: inline; vertical-align: -1px; margin-right: 2px;"></i>
          ${inc.locationName}
        </p>

        <div class="incident-meta-grid">
          <div class="meta-field">
            <span class="meta-label">Geodesic Area</span>
            <span class="meta-value" style="color: var(--coral-600);">${inc.areaKm2 != null ? `${inc.areaKm2} km²` : 'Unavailable'}</span>
          </div>
          <div class="meta-field">
            <span class="meta-label">Perimeter</span>
            <span class="meta-value">${inc.perimeterKm != null ? `${inc.perimeterKm} km` : 'Unavailable'}</span>
          </div>
          <div class="meta-field">
            <span class="meta-label">Regions</span>
            <span class="meta-value">${inc.polygon_count != null ? inc.polygon_count : '--'}</span>
          </div>
          <div class="meta-field">
            <span class="meta-label">Status</span>
            <span class="meta-value" style="font-size: 0.72rem; color: var(--blue-600);">${inc.status}</span>
          </div>
        </div>

        <div style="display: flex; gap: 0.5rem; margin-top: 0.25rem;">
          <button class="btn btn-secondary btn-sm btn-full btn-inspect-drift" data-incident-id="${inc.id}">
            Inspect & Model Drift
            <i data-lucide="arrow-right" style="width: 14px; height: 14px;"></i>
          </button>
        </div>
      </div>
    `).join('');

    document.querySelectorAll('.btn-inspect-drift').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const incId = e.currentTarget.dataset.incidentId;
        App.state.activeIncidentId = incId;
        App.navigateTo('forensics');
      });
    });
  }
};
