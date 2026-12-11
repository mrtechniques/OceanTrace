/**
 * Vessel Attribution Dossier Component (Page 3)
 * Dynamically queries POST /api/correlation/correlate and GET /api/ais/vessels.
 */
const AttributionComponent = {
  map: null,
  vesselLayerGroup: null,
  candidates: [],
  selectedMmsi: null,

  render() {
    const inc = App.getActiveIncident();

    if (!inc) {
      return `
        <div style="flex: 1; display: flex; align-items: center; justify-content: center; padding: 2rem;">
          <div class="card" style="max-width: 480px; text-align: center; padding: 2rem;">
            <i data-lucide="ship" style="width: 36px; height: 36px; color: var(--blue-600); margin: 0 auto 0.75rem auto; display: block;"></i>
            <h3 style="font-family: var(--font-serif); font-size: 1.25rem; color: var(--blue-900);">No Active Spill Incident</h3>
            <p style="font-size: 0.82rem; color: var(--blue-700); margin: 0.5rem 0 1.25rem 0;">
              Detect an oil spill in the Surveillance Monitor first, or load the Demo Case to inspect AIS vessel correlation.
            </p>
            <div style="display: flex; gap: 0.75rem; justify-content: center;">
              <button id="btn-attr-goto-monitor" class="btn btn-primary btn-sm">Go to Surveillance Monitor</button>
              <button id="btn-attr-load-demo" class="btn btn-secondary btn-sm">Load Demo Case</button>
            </div>
          </div>
        </div>
      `;
    }

    const aisSim = !(App.state.providerStatus?.ais_provider && !App.state.providerStatus.ais_provider.is_simulated);

    return `
      <div style="flex: 1; display: flex; flex-direction: column; overflow-y: auto; padding: 1.5rem; gap: 1.5rem;">
        <!-- Top Banner / Incident Attribution Context -->
        <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 1rem; background: var(--ivory-100); border: 1px solid var(--border-medium); border-radius: 8px; padding: 1.25rem 1.5rem; box-shadow: var(--shadow-sm);">
          <div>
            <div style="display: flex; align-items: center; gap: 0.6rem; flex-wrap: wrap;">
              <span style="font-family: var(--font-mono); font-size: 0.85rem; font-weight: 700; color: var(--blue-900);">
                INCIDENT ${inc.id}
              </span>
              <span id="attr-status-badge" class="status-pill ${inc.georeferenced ? 'live' : 'coral'}">
                ${inc.georeferenced ? 'Correlating AIS Tracks...' : 'Georeferencing Unavailable'}
              </span>
              <span class="status-pill" style="background: var(--ivory-300); color: var(--blue-800); font-size: 0.68rem;">
                ${aisSim ? 'AIS: Simulator Mode' : 'AIS: Live Feed'}
              </span>
              <span style="font-size: 0.78rem; color: var(--blue-700); font-family: var(--font-mono);">
                ${inc.locationName}
              </span>
            </div>
            <h2 style="font-family: var(--font-serif); font-size: 1.45rem; font-weight: 600; color: var(--blue-900); margin-top: 0.35rem;">
              Spatio-Temporal AIS Vessel Correlation
            </h2>
            <p id="attr-subtitle-text" style="font-size: 0.82rem; color: var(--blue-700); margin-top: 0.2rem;">
              Correlation scores are <strong>investigative indicators</strong> based on spatial-temporal proximity and AIS behavior—not proof of responsibility.
            </p>
          </div>

          <div style="display: flex; align-items: center; gap: 0.75rem;">
            <button id="btn-open-dossier" class="btn btn-primary btn-lg">
              <i data-lucide="file-check" style="width: 18px; height: 18px;"></i>
              Export Evidence Dossier (PDF)
            </button>
            <button id="btn-download-geojson" class="btn btn-outline btn-lg" ${inc.geojson ? '' : 'title="GeoJSON available only for georeferenced detections"'}>
              <i data-lucide="download" style="width: 18px; height: 18px;"></i>
              GeoJSON Package
            </button>
          </div>
        </div>

        <!-- 2-Column Split: Table on Left, Spatio-Temporal Map on Right -->
        <div style="display: grid; grid-template-columns: 1.15fr 0.85fr; gap: 1.5rem; min-height: 520px;">
          <!-- Left: Candidate Vessels Table -->
          <div style="display: flex; flex-direction: column; gap: 1rem;">
            <div style="display: flex; align-items: center; justify-content: space-between;">
              <h3 style="font-family: var(--font-serif); font-size: 1.15rem; font-weight: 600; color: var(--blue-900);">
                Candidate Vessel Correlation Ranking
              </h3>
              <span style="font-size: 0.75rem; color: var(--blue-700); font-family: var(--font-mono);">
                Search Radius ≤ 50.0 km (Investigative)
              </span>
            </div>

            <div class="table-wrapper">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>Rank</th>
                    <th>Vessel Name & Type</th>
                    <th>MMSI / Flag</th>
                    <th>CPA & ΔTime</th>
                    <th>AIS Status</th>
                    <th>Indicator Score</th>
                  </tr>
                </thead>
                <tbody id="attr-candidates-tbody">
                  <tr>
                    <td colspan="6" style="text-align: center; padding: 2rem; color: var(--blue-700);">
                      Loading candidate vessels from backend correlation engine...
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <!-- Selected Candidate Evidence Card -->
            <div id="attr-evidence-card" class="card" style="background-color: var(--ivory-50); border-color: var(--border-medium); display: none;">
              <div style="display: flex; align-items: flex-start; gap: 0.85rem;">
                <div style="background-color: var(--coral-100); color: var(--coral-600); padding: 0.6rem; border-radius: 6px;">
                  <i data-lucide="shield-alert" style="width: 22px; height: 22px;"></i>
                </div>
                <div style="flex: 1;">
                  <h4 id="attr-evidence-title" style="font-family: var(--font-serif); font-size: 1.1rem; font-weight: 600; color: var(--blue-900);">
                    Selected Candidate Evidence
                  </h4>
                  <p id="attr-evidence-summary" style="font-size: 0.82rem; color: var(--blue-800); margin-top: 0.3rem; line-height: 1.55;"></p>
                  <div id="attr-evidence-meta" style="display: flex; gap: 1.5rem; flex-wrap: wrap; margin-top: 0.75rem; font-family: var(--font-mono); font-size: 0.75rem; color: var(--blue-700);"></div>
                </div>
              </div>
            </div>
          </div>

          <!-- Right: Spatio-Temporal Trajectory Map -->
          <div style="display: flex; flex-direction: column; gap: 1rem;">
            <div style="display: flex; align-items: center; justify-content: space-between;">
              <h3 style="font-family: var(--font-serif); font-size: 1.15rem; font-weight: 600; color: var(--blue-900);">
                AIS Trajectory & Spill Map
              </h3>
              <span class="status-pill live">
                <span class="pulse-dot"></span> Spatial Overlay
              </span>
            </div>

            <div class="card" style="padding: 0; overflow: hidden; height: 100%; min-height: 440px; display: flex; flex-direction: column;">
              <div id="attribution-map" style="width: 100%; flex: 1; min-height: 380px;"></div>
              <div style="padding: 0.75rem 1rem; background-color: var(--ivory-100); border-top: 1px solid var(--border-subtle); display: flex; align-items: center; justify-content: space-between; font-family: var(--font-mono); font-size: 0.75rem;">
                <div style="display: flex; align-items: center; gap: 0.85rem;">
                  <span style="display: flex; align-items: center; gap: 0.35rem;">
                    <span style="width: 12px; height: 3px; background-color: var(--coral-500); display: inline-block;"></span>
                    High-Score / Dark AIS
                  </span>
                  <span style="display: flex; align-items: center; gap: 0.35rem;">
                    <span style="width: 12px; height: 3px; background-color: var(--blue-600); display: inline-block;"></span>
                    Standard AIS Track
                  </span>
                </div>
                <span id="attr-map-coords" style="color: var(--blue-800); font-weight: 700;">${inc.locationName}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  },

  async initMap() {
    const inc = App.getActiveIncident();
    if (!inc) return;

    const center = inc.centroid || [24.68, 57.10];

    if (this.map) {
      this.map.remove();
    }

    this.map = L.map('attribution-map', {
      zoomControl: true,
      attributionControl: false
    }).setView(center, 10);

    L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png', {
      maxZoom: 18,
      subdomains: 'abcd'
    }).addTo(this.map);

    this.vesselLayerGroup = L.layerGroup().addTo(this.map);

    // Draw spill polygon or centroid marker
    if (inc.geojson && inc.geojson.features && inc.geojson.features.length > 0) {
      L.geoJSON(inc.geojson, {
        style: { color: '#EF8557', weight: 2.5, fillColor: '#EF8557', fillOpacity: 0.45 }
      }).addTo(this.map);
    }
    if (inc.centroid) {
      L.circleMarker(inc.centroid, {
        radius: 8,
        fillColor: '#EF8557',
        color: '#FFFFFF',
        weight: 2.5,
        fillOpacity: 1
      }).addTo(this.map).bindTooltip(`Spill Detection (${inc.id})`, { permanent: false });
    }

    await this.loadCorrelationAndTracks(inc);
  },

  async loadCorrelationAndTracks(inc) {
    const tbody = document.getElementById('attr-candidates-tbody');
    const badge = document.getElementById('attr-status-badge');

    if (!inc.georeferenced || !inc.centroid) {
      if (tbody) {
        tbody.innerHTML = `
          <tr>
            <td colspan="6" style="text-align: center; padding: 2rem; color: var(--blue-700);">
              <strong>Correlation Unavailable:</strong> This detection lacks geographic coordinates (CRS/geotransform). Upload a georeferenced GeoTIFF or select a Sentinel-1 catalog scene to correlate AIS tracks.
            </td>
          </tr>
        `;
      }
      return;
    }

    try {
      const candidates = await OceanTraceApi.correlateVesselsWithSpill(
        inc.centroid[0],
        inc.centroid[1],
        inc.timestamp_utc || inc.detectionUtc || new Date().toISOString(),
        50.0
      );

      this.candidates = candidates || [];
      App.state.correlationCandidates = this.candidates;

      if (badge) {
        badge.textContent = `${this.candidates.length} Candidate${this.candidates.length === 1 ? '' : 's'} Ranked`;
        badge.className = this.candidates.length > 0 ? 'status-pill live' : 'status-pill coral';
      }

      if (this.candidates.length === 0) {
        if (tbody) {
          tbody.innerHTML = `
            <tr>
              <td colspan="6" style="text-align: center; padding: 2rem; color: var(--blue-700);">
                No AIS vessels found within 50.0 km of ${inc.centroid[0].toFixed(3)}°, ${inc.centroid[1].toFixed(3)}°.
              </td>
            </tr>
          `;
        }
        App.state.selectedCandidate = null;
      } else {
        this.selectedMmsi = this.candidates[0].mmsi;
        App.state.selectedCandidate = this.candidates[0];
        this.renderCandidatesTable();
        this.renderEvidenceCard(this.candidates[0]);
      }

      // Load AIS tracks onto map
      const vessels = await OceanTraceApi.getAISVessels();
      if (this.vesselLayerGroup) {
        this.vesselLayerGroup.clearLayers();
        const boundsPts = inc.centroid ? [inc.centroid] : [];

        vessels.forEach(v => {
          const isHigh = this.candidates.some(c => c.mmsi === v.mmsi && c.risk_level === 'High');
          const color = isHigh ? '#EF8557' : '#226192';
          if (v.trajectory && v.trajectory.length > 1) {
            const coords = v.trajectory.map(pt => [pt.latitude, pt.longitude]);
            coords.forEach(c => boundsPts.push(c));
            L.polyline(coords, {
              color: color,
              weight: isHigh ? 3 : 2,
              dashArray: isHigh ? '6, 4' : null,
              opacity: isHigh ? 0.95 : 0.65
            }).addTo(this.vesselLayerGroup).bindTooltip(`${v.vessel_name} (${v.mmsi})`, { permanent: false });
          }
          L.circleMarker([v.latitude, v.longitude], {
            radius: 5,
            fillColor: color,
            color: '#FFFFFF',
            weight: 1.5,
            fillOpacity: 1
          }).addTo(this.vesselLayerGroup).bindPopup(`<strong>${v.vessel_name}</strong><br>MMSI: ${v.mmsi}<br>Status: ${v.ais_status}`);
        });

        if (boundsPts.length > 1) {
          this.map.fitBounds(boundsPts, { padding: [30, 30], maxZoom: 11 });
        }
      }
    } catch (err) {
      if (badge) {
        badge.textContent = 'Correlation Error';
        badge.className = 'status-pill coral';
      }
      if (tbody) {
        tbody.innerHTML = `
          <tr>
            <td colspan="6" style="text-align: center; padding: 2rem; color: var(--coral-600);">
              Failed to query backend correlation engine: ${err.message}
            </td>
          </tr>
        `;
      }
    }
  },

  renderCandidatesTable() {
    const tbody = document.getElementById('attr-candidates-tbody');
    if (!tbody) return;

    tbody.innerHTML = this.candidates.map((v, idx) => {
      const isSelected = v.mmsi === this.selectedMmsi;
      const isHigh = v.risk_level === 'High';
      return `
        <tr class="candidate-row ${isHigh ? 'culprit-row' : ''}" data-mmsi="${v.mmsi}" style="cursor: pointer; ${isSelected ? 'outline: 2px solid var(--blue-600);' : ''}">
          <td style="font-family: var(--font-mono); font-weight: 700; color: ${isHigh ? 'var(--coral-600)' : 'var(--blue-900)'};">
            #${idx + 1}
          </td>
          <td>
            <div style="font-weight: 600; font-size: 0.85rem; color: var(--blue-900);">${v.vessel_name}</div>
            <div style="font-size: 0.72rem; color: var(--blue-700);">${v.vessel_type}</div>
          </td>
          <td>
            <div style="font-family: var(--font-mono); font-size: 0.78rem;">${v.mmsi}</div>
            <div style="font-size: 0.72rem; color: var(--blue-700);">${v.flag}</div>
          </td>
          <td>
            <div style="font-family: var(--font-mono); font-weight: 600; color: ${isHigh ? 'var(--coral-600)' : 'var(--blue-900)'};">
              ${v.cpa_distance_nm} nm (${v.cpa_distance_km} km)
            </div>
            <div style="font-size: 0.72rem; color: var(--blue-700); font-family: var(--font-mono);">Δ ${v.time_difference_hours}h</div>
          </td>
          <td>
            <div style="font-size: 0.78rem; font-weight: 600; color: ${isHigh ? 'var(--coral-600)' : '#137333'};">
              ${v.ais_status}
            </div>
            <div style="font-size: 0.70rem; color: var(--blue-700); font-family: var(--font-mono);">${v.speed_profile}</div>
          </td>
          <td>
            <div style="display: flex; align-items: center;">
              <div class="confidence-bar-bg">
                <div class="confidence-bar-fill ${isHigh ? 'coral' : ''}" style="width: ${v.correlation_score}%;"></div>
              </div>
              <span style="font-family: var(--font-mono); font-weight: 700; font-size: 0.82rem; color: ${isHigh ? 'var(--coral-600)' : 'var(--blue-900)'};">
                ${v.correlation_score}%
              </span>
            </div>
            <div style="margin-top: 0.25rem;">
              <span class="status-pill ${isHigh ? 'coral' : 'live'}" style="font-size: 0.65rem; padding: 0.1rem 0.35rem;">
                ${v.risk_level} Indicator
              </span>
            </div>
          </td>
        </tr>
      `;
    }).join('');

    document.querySelectorAll('.candidate-row').forEach(row => {
      row.addEventListener('click', (e) => {
        const mmsi = e.currentTarget.dataset.mmsi;
        const cand = this.candidates.find(c => c.mmsi === mmsi);
        if (cand) {
          this.selectedMmsi = mmsi;
          App.state.selectedCandidate = cand;
          this.renderCandidatesTable();
          this.renderEvidenceCard(cand);
        }
      });
    });
  },

  renderEvidenceCard(cand) {
    const card = document.getElementById('attr-evidence-card');
    const title = document.getElementById('attr-evidence-title');
    const summary = document.getElementById('attr-evidence-summary');
    const meta = document.getElementById('attr-evidence-meta');

    if (!card || !cand) return;
    card.style.display = 'block';
    if (title) title.textContent = `Investigative Evidence: ${cand.vessel_name} (MMSI: ${cand.mmsi})`;
    if (summary) summary.textContent = cand.evidence_summary;
    if (meta) {
      meta.innerHTML = `
        <span>• CPA Distance: <strong style="color: var(--coral-600);">${cand.cpa_distance_nm} nm</strong></span>
        <span>• CPA Time: <strong>${cand.cpa_timestamp_utc}</strong></span>
        <span>• Time Delta: <strong>${cand.time_difference_hours} hrs</strong></span>
        <span>• AIS Gap: <strong>${cand.ais_gap_details || 'None'}</strong></span>
      `;
    }
    if (window.lucide) lucide.createIcons();
  },

  bindEvents() {
    const gotoMon = document.getElementById('btn-attr-goto-monitor');
    if (gotoMon) gotoMon.addEventListener('click', () => App.navigateTo('monitor'));

    const loadDemo = document.getElementById('btn-attr-load-demo');
    if (loadDemo) loadDemo.addEventListener('click', () => App.enableDemoMode());

    const dossierBtn = document.getElementById('btn-open-dossier');
    if (dossierBtn) {
      dossierBtn.addEventListener('click', () => {
        DossierModalComponent.open();
      });
    }

    const geojsonBtn = document.getElementById('btn-download-geojson');
    if (geojsonBtn) {
      geojsonBtn.addEventListener('click', () => {
        const inc = App.getActiveIncident();
        const payload = (inc && inc.geojson) ? inc.geojson : { error: 'No GeoJSON polygons available for this incident', incident: inc };
        const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(JSON.stringify(payload, null, 2));
        const downloadAnchor = document.createElement('a');
        downloadAnchor.setAttribute("href", dataStr);
        downloadAnchor.setAttribute("download", `OceanTrace_${inc ? inc.id : 'export'}.geojson`);
        document.body.appendChild(downloadAnchor);
        downloadAnchor.click();
        downloadAnchor.remove();
      });
    }
  }
};
