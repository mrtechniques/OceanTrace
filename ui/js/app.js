/**
 * OceanTrace Main Application Controller & Router
 */
const App = {
  currentView: 'monitor',

  state: {
    demoMode: false,
    providerStatus: null,
    satelliteScenes: [],
    selectedSceneId: null,
    activePrediction: null,
    activeIncidentId: null,
    incidents: {},
    correlationCandidates: [],
    correlationError: null,
    selectedCandidate: null,
    forensicAnalysis: null,
    forensicError: null
  },

  getActiveIncident() {
    if (this.state.activeIncidentId && this.state.incidents[this.state.activeIncidentId]) {
      return this.state.incidents[this.state.activeIncidentId];
    }
    const keys = Object.keys(this.state.incidents);
    if (keys.length > 0) {
      this.state.activeIncidentId = keys[0];
      return this.state.incidents[keys[0]];
    }
    return null;
  },

  enableDemoMode() {
    this.state.demoMode = true;
    Object.entries(OceanTraceData.incidents).forEach(([id, inc]) => {
      this.state.incidents[id] = {
        ...inc,
        isDemo: true,
        georeferenced: true,
        area_m2: inc.areaM2,
        area_hectares: inc.areaM2 ? inc.areaM2 / 10000 : null,
        perimeter_m: inc.perimeterKm ? inc.perimeterKm * 1000 : null,
        polygon_count: 1,
        timestamp_utc: inc.detectionUtc,
        scene_id: inc.sceneId
      };
    });
    this.state.activeIncidentId = OceanTraceData.activeIncidentId || 'OT-26143-A';
    this.navigateTo(this.currentView);
  },

  disableDemoMode() {
    this.state.demoMode = false;
    Object.keys(this.state.incidents).forEach(id => {
      if (this.state.incidents[id].isDemo) {
        delete this.state.incidents[id];
      }
    });
    const remaining = Object.keys(this.state.incidents);
    this.state.activeIncidentId = remaining.length > 0 ? remaining[0] : null;
    this.navigateTo(this.currentView);
  },

  recordDetection(result, sceneMeta = null) {
    this.state.activePrediction = result;
    if (!result.spill_detected) return null;

    const incId = `INC-${result.prediction_id.substring(0, 8).toUpperCase()}`;
    const hasGeo = Boolean(result.geospatial_measurements_available && result.centroid);
    const covPct = result.spill_coverage_percentage ?? 0;
    const confPct = result.confidence != null ? Math.round(result.confidence * 100) : null;

    const incident = {
      id: incId,
      isDemo: false,
      prediction_id: result.prediction_id,
      scene_id: sceneMeta ? sceneMeta.scene_id : result.file_name,
      sensor: sceneMeta ? sceneMeta.sensor : 'Uploaded SAR / Image',
      timestamp_utc: result.created_at,
      detectionUtc: result.created_at,
      locationName: hasGeo
        ? `${result.centroid.lat.toFixed(4)}° N, ${result.centroid.lon.toFixed(4)}° E`
        : 'Unreferenced Input (No CRS)',
      georeferenced: hasGeo,
      centroid: hasGeo ? [result.centroid.lat, result.centroid.lon] : null,
      area_m2: result.spill_area_m2,
      area_hectares: result.spill_area_hectares,
      areaKm2: result.spill_area_m2 != null ? parseFloat((result.spill_area_m2 / 1e6).toFixed(4)) : null,
      perimeter_m: result.spill_perimeter_m,
      perimeterKm: result.spill_perimeter_m != null ? parseFloat((result.spill_perimeter_m / 1000).toFixed(3)) : null,
      polygon_count: result.polygon_count || 0,
      individual_polygons: result.individual_polygons || [],
      geojson: result.geojson || null,
      geospatial_unavailable_reason: result.geospatial_unavailable_reason || null,
      modelConfidence: confPct,
      severity: covPct > 5 ? 'HIGH COVERAGE' : 'DETECTED SLICK',
      status: hasGeo ? 'Ready for Correlation & Forensics' : 'Pixel-Only Detection (No CRS)',
      urls: result.urls
    };

    this.state.incidents[incId] = incident;
    this.state.activeIncidentId = incId;
    this.state.correlationCandidates = [];
    this.state.selectedCandidate = null;
    this.state.forensicAnalysis = null;
    return incident;
  },

  init() {
    this.renderLayout();
    this.startClock();
    this.navigateTo('monitor');
    this.bindGlobalEvents();
    this.checkBackendHealth();
    this.loadProviderStatus();
  },

  async loadProviderStatus() {
    this.state.providerStatus = await OceanTraceApi.getProviderStatus();
  },

  async checkBackendHealth() {
    const pill = document.getElementById('backend-status-pill');
    if (!pill) return;

    try {
      const health = await OceanTraceApi.checkHealth();
      if (health.status === 'healthy' && health.model_loaded) {
        pill.className = 'status-pill live';
        pill.innerHTML = `<span class="pulse-dot"></span> Online (${health.device.toUpperCase()})`;
      } else if (health.status === 'healthy') {
        pill.className = 'status-pill';
        pill.style.background = 'var(--ivory-400)';
        pill.style.color = 'var(--blue-900)';
        pill.innerHTML = `Model Offline`;
      } else {
        pill.className = 'status-pill coral';
        pill.innerHTML = `Backend Disconnected`;
      }
    } catch (e) {
      pill.className = 'status-pill coral';
      pill.innerHTML = `Offline`;
    }
  },

  renderLayout() {
    const mainEl = document.getElementById('view-viewport');
    mainEl.innerHTML = `
      <div id="view-monitor" class="view-container"></div>
      <div id="view-forensics" class="view-container"></div>
      <div id="view-attribution" class="view-container"></div>
      ${DossierModalComponent.render()}
    `;
    DossierModalComponent.bindEvents();
  },

  navigateTo(viewName) {
    this.currentView = viewName;

    // Update Tab Buttons
    document.querySelectorAll('.nav-tab-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.view === viewName);
    });

    // Hide all view containers
    document.querySelectorAll('.view-container').forEach(v => {
      v.classList.remove('active');
    });

    const activeContainer = document.getElementById(`view-${viewName}`);
    if (activeContainer) {
      activeContainer.classList.add('active');

      if (viewName === 'monitor') {
        activeContainer.innerHTML = MonitorComponent.render();
        MonitorComponent.initMap();
        MonitorComponent.bindEvents();
      } else if (viewName === 'forensics') {
        activeContainer.innerHTML = ForensicsComponent.render();
        ForensicsComponent.initMap();
        ForensicsComponent.bindEvents();
      } else if (viewName === 'attribution') {
        activeContainer.innerHTML = AttributionComponent.render();
        AttributionComponent.initMap();
        AttributionComponent.bindEvents();
      }
    }

    // Refresh Lucide Icons
    if (window.lucide) {
      lucide.createIcons();
    }
  },

  startClock() {
    const updateTime = () => {
      const now = new Date();
      const utcString = now.toUTCString().replace('GMT', 'UTC');
      const timeEl = document.getElementById('utc-clock');
      if (timeEl) {
        timeEl.textContent = utcString.substring(17, 25) + ' UTC';
      }
    };
    updateTime();
    setInterval(updateTime, 1000);
  },

  bindGlobalEvents() {
    document.querySelectorAll('.nav-tab-btn').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const view = e.currentTarget.dataset.view;
        this.navigateTo(view);
      });
    });
  }
};

// Boot application on DOM ready
document.addEventListener('DOMContentLoaded', () => {
  App.init();
});
