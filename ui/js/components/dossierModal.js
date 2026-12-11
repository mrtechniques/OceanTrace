/**
 * Dossier Modal Component (Investigative Evidence Dossier Export)
 * Dynamically populates from App.getActiveIncident() and App.state.selectedCandidate.
 */
const DossierModalComponent = {
  render() {
    return `
      <div id="dossier-modal" class="modal-backdrop">
        <div class="modal-dialog">
          <div class="modal-header">
            <div style="display: flex; align-items: center; gap: 0.75rem;">
              <div style="background-color: var(--blue-100); color: var(--blue-600); padding: 0.4rem; border-radius: 5px;">
                <i data-lucide="shield-check" style="width: 20px; height: 20px;"></i>
              </div>
              <div>
                <h3 style="font-family: var(--font-serif); font-size: 1.25rem; font-weight: 600; color: var(--blue-900);">
                  Investigative Evidence Dossier
                </h3>
                <p id="dossier-ref-label" style="font-size: 0.75rem; color: var(--blue-700); font-family: var(--font-mono);">
                  Document Ref: OT-DOSSIER
                </p>
              </div>
            </div>
            <button id="btn-close-modal" class="btn btn-ghost" style="padding: 0.35rem 0.6rem;">
              <i data-lucide="x" style="width: 20px; height: 20px;"></i>
            </button>
          </div>

          <div class="modal-body" id="dossier-dynamic-body">
            <!-- Populated dynamically on open() -->
          </div>

          <div class="modal-footer">
            <button id="btn-modal-cancel" class="btn btn-outline btn-sm">Close</button>
            <button id="btn-modal-print" class="btn btn-primary btn-sm">
              <i data-lucide="printer" style="width: 14px; height: 14px;"></i>
              Print / Save as PDF
            </button>
          </div>
        </div>
      </div>
    `;
  },

  populateContent() {
    const inc = App.getActiveIncident();
    const cand = App.state.selectedCandidate;
    const bodyEl = document.getElementById('dossier-dynamic-body');
    const refEl = document.getElementById('dossier-ref-label');
    if (!bodyEl) return;

    const incId = inc ? inc.id : 'NONE';
    if (refEl) {
      refEl.textContent = `Document Ref: OT-DOSSIER-${incId} · ${inc && inc.isDemo ? 'DEMO RECORD' : 'GENERATED RECORD'}`;
    }

    const areaDisplay = inc && inc.area_m2 != null
      ? `${inc.areaKm2} km² (${inc.area_m2.toLocaleString()} m²)`
      : 'Unavailable (No CRS)';
    const perimDisplay = inc && inc.perimeter_m != null
      ? `${inc.perimeter_m.toLocaleString()} m`
      : 'Unavailable (No CRS)';

    const candSection = cand ? `
      <table style="width: 100%; font-size: 0.78rem; font-family: var(--font-mono); line-height: 1.7;">
        <tr><td style="color: var(--blue-700);">Vessel Name:</td><td><strong>${cand.vessel_name}</strong></td></tr>
        <tr><td style="color: var(--blue-700);">MMSI / Flag:</td><td>${cand.mmsi} / ${cand.flag}</td></tr>
        <tr><td style="color: var(--blue-700);">Vessel Type:</td><td>${cand.vessel_type}</td></tr>
        <tr><td style="color: var(--blue-700);">CPA Distance:</td><td><strong style="color: var(--coral-600);">${cand.cpa_distance_nm} nm (${cand.cpa_distance_km} km)</strong></td></tr>
        <tr><td style="color: var(--blue-700);">Time Delta:</td><td>${cand.time_difference_hours} hours</td></tr>
        <tr><td style="color: var(--blue-700);">AIS Status:</td><td>${cand.ais_status}</td></tr>
        <tr><td style="color: var(--blue-700);">Indicator Score:</td><td><strong>${cand.correlation_score}% (${cand.risk_level})</strong></td></tr>
      </table>
    ` : `
      <p style="font-size: 0.78rem; color: var(--blue-700);">
        No candidate vessel selected or available for this incident.
      </p>
    `;

    const summaryText = cand
      ? `Spill detection ${incId} at ${inc ? inc.locationName : 'Unknown'} was correlated against AIS vessel tracks. Candidate vessel <strong>${cand.vessel_name} (MMSI: ${cand.mmsi})</strong> recorded a Closest Point of Approach of ${cand.cpa_distance_nm} nm with an investigative correlation indicator of ${cand.correlation_score}%. ${cand.evidence_summary}`
      : `Spill detection ${incId} recorded at ${inc ? inc.locationName : 'Unknown'}. No AIS vessel correlation candidate has been selected.`;

    bodyEl.innerHTML = `
      <div class="dossier-paper" id="dossier-print-content">
        <div style="display: flex; justify-content: space-between; border-bottom: 2px solid var(--blue-900); padding-bottom: 1rem; margin-bottom: 1.25rem;">
          <div>
            <h1 style="font-family: var(--font-serif); font-size: 1.35rem; font-weight: 700; color: var(--blue-900); text-transform: uppercase; letter-spacing: 0.04em;">
              OceanTrace Maritime Intelligence
            </h1>
            <p style="font-size: 0.75rem; color: var(--blue-700); text-transform: uppercase; letter-spacing: 0.08em; margin-top: 0.2rem;">
              Sentinel-1 U-Net Segmentation & AIS Investigative Correlation Report
            </p>
          </div>
          <div style="text-align: right; font-family: var(--font-mono); font-size: 0.72rem; color: var(--blue-800);">
            <div>Generated: <strong>${new Date().toISOString().substring(0, 10)}</strong></div>
            <div>Data Mode: <strong>${inc && inc.isDemo ? 'DEMO' : 'SIMULATOR / LOCAL'}</strong></div>
          </div>
        </div>

        <div style="background-color: var(--ivory-100); border: 1px solid var(--border-medium); border-radius: 6px; padding: 1rem; margin-bottom: 1.25rem;">
          <div style="font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--coral-600); font-weight: 700; margin-bottom: 0.25rem;">
            Investigative Summary (Proximity Indicator — Not Legal Proof)
          </div>
          <p style="font-size: 0.84rem; color: var(--blue-900); line-height: 1.5;">
            ${summaryText}
          </p>
        </div>

        <div class="dossier-grid">
          <div>
            <h4 style="font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--blue-700); font-weight: 700; margin-bottom: 0.5rem;">
              1. Satellite & Segmentation Observation
            </h4>
            <table style="width: 100%; font-size: 0.78rem; font-family: var(--font-mono); line-height: 1.7;">
              <tr><td style="color: var(--blue-700);">Model:</td><td>ResNet34 U-Net</td></tr>
              <tr><td style="color: var(--blue-700);">Prediction ID:</td><td>${inc && inc.prediction_id ? inc.prediction_id.substring(0, 12) : incId}</td></tr>
              <tr><td style="color: var(--blue-700);">Source Scene:</td><td>${inc && inc.scene_id ? inc.scene_id : 'N/A'}</td></tr>
              <tr><td style="color: var(--blue-700);">Timestamp:</td><td>${inc ? (inc.timestamp_utc || inc.detectionUtc) : 'N/A'}</td></tr>
              <tr><td style="color: var(--blue-700);">Geodesic Area:</td><td><strong>${areaDisplay}</strong></td></tr>
              <tr><td style="color: var(--blue-700);">Perimeter:</td><td>${perimDisplay}</td></tr>
            </table>
          </div>

          <div>
            <h4 style="font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--blue-700); font-weight: 700; margin-bottom: 0.5rem;">
              2. Selected Candidate Vessel
            </h4>
            ${candSection}
          </div>
        </div>
      </div>
    `;
  },

  open() {
    this.populateContent();
    const modal = document.getElementById('dossier-modal');
    if (modal) {
      modal.classList.add('open');
      if (window.lucide) lucide.createIcons();
    }
  },

  close() {
    const modal = document.getElementById('dossier-modal');
    if (modal) {
      modal.classList.remove('open');
    }
  },

  bindEvents() {
    const closeBtn = document.getElementById('btn-close-modal');
    const cancelBtn = document.getElementById('btn-modal-cancel');
    const printBtn = document.getElementById('btn-modal-print');
    const modal = document.getElementById('dossier-modal');

    if (closeBtn) closeBtn.addEventListener('click', () => this.close());
    if (cancelBtn) cancelBtn.addEventListener('click', () => this.close());
    if (modal) {
      modal.addEventListener('click', (e) => {
        if (e.target === modal) this.close();
      });
    }

    if (printBtn) {
      printBtn.addEventListener('click', () => {
        window.print();
      });
    }
  }
};
