/**
 * Drift & Hindcast Forensics Component (Page 2)
 * Dynamically queries POST /api/forensics/analyze for the active incident.
 */
const ForensicsComponent = {
  map: null,
  driftTrackLayer: null,
  driftMarker: null,
  driftCircle: null,
  isPlaying: false,
  playTimer: null,
  currentStepIndex: 0,
  currentDriftData: null,

  render() {
    const inc = App.getActiveIncident();

    if (!inc) {
      return `
        <div style="flex: 1; display: flex; align-items: center; justify-content: center; padding: 2rem;">
          <div class="card" style="max-width: 480px; text-align: center; padding: 2rem;">
            <i data-lucide="compass" style="width: 36px; height: 36px; color: var(--blue-600); margin: 0 auto 0.75rem auto; display: block;"></i>
            <h3 style="font-family: var(--font-serif); font-size: 1.25rem; color: var(--blue-900);">No Active Spill Incident</h3>
            <p style="font-size: 0.82rem; color: var(--blue-700); margin: 0.5rem 0 1.25rem 0;">
              Run a U-Net segmentation on a SAR image or Sentinel-1 catalog scene in the Surveillance Monitor, or load the Demo Case to inspect forensic drift modeling.
            </p>
            <div style="display: flex; gap: 0.75rem; justify-content: center;">
              <button id="btn-forensics-goto-monitor" class="btn btn-primary btn-sm">Go to Surveillance Monitor</button>
              <button id="btn-forensics-load-demo" class="btn btn-secondary btn-sm">Load Demo Case</button>
            </div>
          </div>
        </div>
      `;
    }

    return `
      <div class="split-view">
        <!-- Main Interactive Drift Map -->
        <div class="split-map-pane">
          <!-- Forensics Header Bar inside Map -->
          <div class="map-toolbar" style="width: auto; right: 1rem; justify-content: space-between;">
            <div style="display: flex; align-items: center; gap: 0.75rem;">
              <span style="font-family: var(--font-mono); font-size: 0.8rem; font-weight: 700; color: var(--blue-900);">
                INCIDENT: ${inc.id}
              </span>
              <span id="forensics-sim-badge" class="status-pill coral">Simulated Drift Estimate</span>
            </div>
            <div style="display: flex; align-items: center; gap: 0.5rem;">
              <span id="forensics-env-status" style="font-family: var(--font-mono); font-size: 0.72rem; color: var(--blue-700);">
                Metocean (CMEMS/ERA5): Unavailable
              </span>
            </div>
          </div>

          <!-- Leaflet Map Canvas -->
          <div id="forensics-map" class="map-canvas"></div>

          <!-- Interactive Time-Scrubber Card Overlay -->
          <div class="timeline-scrubber-card" id="forensics-scrubber-card">
            <div class="timeline-header">
              <div style="display: flex; align-items: center; gap: 0.75rem;">
                <button id="btn-play-drift" class="btn btn-secondary btn-sm" style="padding: 0.4rem 0.75rem;" disabled>
                  <i id="play-icon" data-lucide="play" style="width: 14px; height: 14px;"></i>
                  <span id="play-text">Simulate</span>
                </button>
                <div style="display: flex; flex-direction: column;">
                  <span id="current-step-label" style="font-family: var(--font-serif); font-size: 0.95rem; font-weight: 600; color: var(--blue-900);">
                    Loading forensic drift analysis...
                  </span>
                  <span id="current-step-time" style="font-family: var(--font-mono); font-size: 0.76rem; color: var(--coral-600); font-weight: 600;">
                    --
                  </span>
                </div>
              </div>

              <div style="display: flex; align-items: center; gap: 1.5rem;">
                <div style="text-align: right;">
                  <span style="font-size: 0.68rem; text-transform: uppercase; color: var(--blue-700); font-weight: 600;">Dispersion Centroid</span>
                  <div id="step-coordinates" style="font-family: var(--font-mono); font-size: 0.82rem; font-weight: 600; color: var(--blue-900);">
                    --
                  </div>
                </div>
                <div style="text-align: right;">
                  <span style="font-size: 0.68rem; text-transform: uppercase; color: var(--blue-700); font-weight: 600;">Slick Footprint</span>
                  <div id="step-area" style="font-family: var(--font-mono); font-size: 0.82rem; font-weight: 600; color: var(--coral-600);">
                    --
                  </div>
                </div>
              </div>
            </div>

            <!-- Slider Range Control -->
            <div class="timeline-slider-wrapper">
              <span style="font-family: var(--font-mono); font-size: 0.74rem; font-weight: 600; color: var(--coral-600);">T-0h (Detection)</span>
              <input type="range" id="drift-slider" class="timeline-slider" min="0" max="7" step="1" value="0" disabled>
              <span style="font-family: var(--font-mono); font-size: 0.74rem; font-weight: 600; color: var(--blue-700);">T-14h (Origin)</span>
            </div>
          </div>
        </div>

        <!-- Right Forensics Dossier Panel -->
        <div class="split-side-pane">
          <!-- Simulation & Scientific Transparency Notice -->
          <div id="forensics-disclaimer-box" class="card" style="background: var(--coral-50); border-color: rgba(239, 133, 87, 0.45);">
            <div style="font-size: 0.72rem; font-weight: 700; color: var(--coral-600); text-transform: uppercase; margin-bottom: 0.25rem;">
              Forensic Simulation Notice
            </div>
            <p id="forensics-disclaimer-text" style="font-size: 0.76rem; color: var(--blue-900); line-height: 1.45;">
              Querying backend forensic drift engine...
            </p>
          </div>

          <!-- Spill Physical Characteristics Card -->
          <div class="card">
            <div class="card-header">
              <div>
                <h3 class="card-title">Slick Morphometry</h3>
                <p class="card-subtitle">Postprocessed Geospatial Measurements</p>
              </div>
              <span style="font-family: var(--font-mono); font-size: 0.72rem; color: var(--blue-600); font-weight: 600;">
                ${inc.georeferenced ? 'WGS84 / EPSG:4326' : 'No CRS'}
              </span>
            </div>

            <div class="incident-meta-grid" style="border-top: none; padding-top: 0;">
              <div class="meta-field">
                <span class="meta-label">Geodesic Area</span>
                <span class="meta-value" style="color: var(--coral-600);">
                  ${inc.area_m2 != null ? `${inc.area_m2.toLocaleString()} m²` : 'Unavailable'}
                </span>
              </div>
              <div class="meta-field">
                <span class="meta-label">Hectares</span>
                <span class="meta-value">
                  ${inc.area_hectares != null ? `${inc.area_hectares.toFixed(2)} ha` : 'Unavailable'}
                </span>
              </div>
              <div class="meta-field">
                <span class="meta-label">Geodesic Perimeter</span>
                <span class="meta-value">
                  ${inc.perimeter_m != null ? `${inc.perimeter_m.toLocaleString()} m` : 'Unavailable'}
                </span>
              </div>
              <div class="meta-field">
                <span class="meta-label">Regions / Polygons</span>
                <span class="meta-value">${inc.polygon_count != null ? inc.polygon_count : '--'}</span>
              </div>
            </div>
          </div>

          <!-- Environmental / Metocean Card -->
          <div class="card">
            <div class="card-header">
              <div>
                <h3 class="card-title">Environmental & Metocean</h3>
                <p class="card-subtitle">CMEMS Currents & ERA5 Winds</p>
              </div>
              <span id="forensics-env-pill" class="status-pill" style="background: var(--ivory-300); color: var(--blue-800); font-size: 0.68rem;">Unavailable</span>
            </div>
            <div id="forensics-env-body" style="font-size: 0.76rem; color: var(--blue-700); line-height: 1.5;">
              Checking environmental feed availability...
            </div>
          </div>

          <!-- Culprit Attributability CTA -->
          <div class="card" style="background-color: var(--ivory-200); border-color: var(--blue-600);">
            <div style="display: flex; align-items: flex-start; gap: 0.75rem; margin-bottom: 1rem;">
              <div style="background: var(--blue-100); color: var(--blue-600); padding: 0.5rem; border-radius: 6px;">
                <i data-lucide="compass" style="width: 20px; height: 20px;"></i>
              </div>
              <div>
                <h4 style="font-family: var(--font-serif); font-size: 1.05rem; font-weight: 600; color: var(--blue-900);">
                  Estimated Origin Locus
                </h4>
                <p id="forensics-origin-summary" style="font-size: 0.78rem; color: var(--blue-700); margin-top: 0.2rem;">
                  Evaluating spill coordinates...
                </p>
              </div>
            </div>

            <button id="btn-goto-attribution" class="btn btn-primary btn-full">
              Correlate AIS Trajectories
              <i data-lucide="arrow-right" style="width: 16px; height: 16px;"></i>
            </button>
          </div>
        </div>
      </div>
    `;
  },

  async initMap() {
    const inc = App.getActiveIncident();
    if (!inc) return;

    if (this.playTimer) {
      clearInterval(this.playTimer);
      this.isPlaying = false;
    }

    const center = inc.centroid || [24.69, 57.10];

    if (this.map) {
      this.map.remove();
    }

    this.map = L.map('forensics-map', {
      zoomControl: true,
      attributionControl: false
    }).setView(center, 10);

    L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png', {
      maxZoom: 18,
      subdomains: 'abcd'
    }).addTo(this.map);

    if (inc.geojson && inc.geojson.features && inc.geojson.features.length > 0) {
      L.geoJSON(inc.geojson, {
        style: { color: '#EF8557', weight: 2, fillColor: '#EF8557', fillOpacity: 0.35 }
      }).addTo(this.map);
    }

    await this.loadForensicDrift(inc);
  },

  async loadForensicDrift(inc) {
    const disclaimerText = document.getElementById('forensics-disclaimer-text');
    const envBody = document.getElementById('forensics-env-body');
    const originSummary = document.getElementById('forensics-origin-summary');
    const stepLabel = document.getElementById('current-step-label');
    const stepTime = document.getElementById('current-step-time');
    const slider = document.getElementById('drift-slider');
    const playBtn = document.getElementById('btn-play-drift');

    try {
      const drift = await OceanTraceApi.analyzeForensicDrift({
        spill_latitude: inc.centroid ? inc.centroid[0] : null,
        spill_longitude: inc.centroid ? inc.centroid[1] : null,
        detection_timestamp_utc: inc.timestamp_utc || inc.detectionUtc,
        spill_area_m2: inc.area_m2 || null,
        georeferenced: Boolean(inc.georeferenced && inc.centroid),
        hindcast_hours: 14
      });

      this.currentDriftData = drift;
      App.state.forensicAnalysis = drift;

      if (disclaimerText) {
        disclaimerText.textContent = drift.simulation_disclaimer;
      }

      if (envBody) {
        envBody.textContent = drift.environmental_data_available
          ? `Drift Direction: ${drift.estimated_movement_direction_deg}° | Speed: ${drift.estimated_drift_speed_knots} kn`
          : drift.environmental_unavailable_reason;
      }

      if (!drift.drift_available || !drift.timesteps || drift.timesteps.length === 0) {
        if (stepLabel) stepLabel.textContent = 'Drift Modeling Unavailable';
        if (stepTime) stepTime.textContent = drift.unavailable_reason || 'Missing georeferenced coordinates.';
        if (originSummary) originSummary.textContent = drift.unavailable_reason || 'No georeferenced spill coordinates.';
        if (slider) slider.disabled = true;
        if (playBtn) playBtn.disabled = true;
        return;
      }

      if (originSummary) {
        originSummary.innerHTML = `Simulated origin corridor near <strong>${drift.estimated_origin_lat.toFixed(4)}° N, ${drift.estimated_origin_lon.toFixed(4)}° E</strong> (estimated direction ${drift.estimated_movement_direction_deg}°).`;
      }

      // Draw trajectory on Leaflet map
      const pathCoords = drift.timesteps.map(t => [t.latitude, t.longitude]);
      this.driftTrackLayer = L.polyline(pathCoords, {
        color: '#226192',
        weight: 3,
        dashArray: '5, 5',
        opacity: 0.85
      }).addTo(this.map);

      const origin = drift.timesteps[0];
      this.driftMarker = L.circleMarker([origin.latitude, origin.longitude], {
        radius: 8,
        fillColor: '#EF8557',
        color: '#FFFFFF',
        weight: 2,
        opacity: 1,
        fillOpacity: 0.9
      }).addTo(this.map);

      this.driftCircle = L.circle([origin.latitude, origin.longitude], {
        radius: origin.uncertainty_radius_m,
        fillColor: '#EF8557',
        color: '#EF8557',
        weight: 1.5,
        fillOpacity: 0.25,
        dashArray: '4, 4'
      }).addTo(this.map);

      const releaseStep = drift.timesteps[drift.timesteps.length - 1];
      L.circleMarker([releaseStep.latitude, releaseStep.longitude], {
        radius: 6,
        fillColor: '#226192',
        color: '#FFFFFF',
        weight: 2,
        fillOpacity: 1
      }).addTo(this.map).bindTooltip('Simulated Origin Locus', { permanent: true, direction: 'bottom' });

      this.map.fitBounds(this.driftTrackLayer.getBounds(), { padding: [40, 40], maxZoom: 11 });

      if (slider) {
        slider.min = 0;
        slider.max = drift.timesteps.length - 1;
        slider.value = 0;
        slider.disabled = false;
      }
      if (playBtn) playBtn.disabled = false;

      this.updateStep(0);
    } catch (err) {
      if (stepLabel) stepLabel.textContent = 'Forensic Analysis Failed';
      if (stepTime) stepTime.textContent = err.message;
      if (disclaimerText) disclaimerText.textContent = `Backend error: ${err.message}`;
    }
  },

  updateStep(index) {
    const drift = this.currentDriftData;
    if (!drift || !drift.timesteps || !drift.timesteps[index]) return;
    const step = drift.timesteps[index];
    this.currentStepIndex = index;

    const labelEl = document.getElementById('current-step-label');
    const timeEl = document.getElementById('current-step-time');
    const coordEl = document.getElementById('step-coordinates');
    const areaEl = document.getElementById('step-area');
    const sliderEl = document.getElementById('drift-slider');

    if (labelEl) labelEl.textContent = step.label;
    if (timeEl) timeEl.textContent = step.timestamp_utc;
    if (coordEl) coordEl.textContent = `${step.latitude.toFixed(4)}° N, ${step.longitude.toFixed(4)}° E`;
    if (areaEl) areaEl.textContent = step.estimated_area_km2 != null ? `${step.estimated_area_km2} km²` : 'N/A';
    if (sliderEl) sliderEl.value = index;

    if (this.driftMarker && this.driftCircle) {
      this.driftMarker.setLatLng([step.latitude, step.longitude]);
      this.driftCircle.setLatLng([step.latitude, step.longitude]);
      this.driftCircle.setRadius(step.uncertainty_radius_m);
    }
  },

  bindEvents() {
    const gotoMonBtn = document.getElementById('btn-forensics-goto-monitor');
    if (gotoMonBtn) {
      gotoMonBtn.addEventListener('click', () => App.navigateTo('monitor'));
    }

    const loadDemoBtn = document.getElementById('btn-forensics-load-demo');
    if (loadDemoBtn) {
      loadDemoBtn.addEventListener('click', () => App.enableDemoMode());
    }

    const slider = document.getElementById('drift-slider');
    if (slider) {
      slider.addEventListener('input', (e) => {
        this.updateStep(parseInt(e.target.value, 10));
      });
    }

    const playBtn = document.getElementById('btn-play-drift');
    if (playBtn) {
      playBtn.addEventListener('click', () => this.togglePlay());
    }

    const gotoBtn = document.getElementById('btn-goto-attribution');
    if (gotoBtn) {
      gotoBtn.addEventListener('click', () => App.navigateTo('attribution'));
    }
  },

  togglePlay() {
    const drift = this.currentDriftData;
    if (!drift || !drift.timesteps || drift.timesteps.length === 0) return;

    if (this.isPlaying) {
      clearInterval(this.playTimer);
      this.isPlaying = false;
      const playText = document.getElementById('play-text');
      if (playText) playText.textContent = 'Simulate';
    } else {
      this.isPlaying = true;
      const playText = document.getElementById('play-text');
      if (playText) playText.textContent = 'Pause';
      this.playTimer = setInterval(() => {
        let nextIndex = this.currentStepIndex + 1;
        if (nextIndex >= drift.timesteps.length) {
          nextIndex = 0;
        }
        this.updateStep(nextIndex);
      }, 1000);
    }
  }
};
