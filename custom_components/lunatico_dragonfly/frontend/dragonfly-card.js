/**
 * Dragonfly card: one dashboard card for a Lunatico Dragonfly.
 *
 * Shows the roll-off roof (if one is configured) with open, close and stop, a
 * toggle for each relay, and the state of each sensor. It finds the Dragonfly's
 * entities itself, so the only configuration it needs is `type: custom:dragonfly-card`.
 *
 * Plain JavaScript with no build step and no dependencies. The integration
 * serves this file and loads it into every dashboard.
 */

const DOMAIN = "lunatico_dragonfly";
const CARD_TYPE = "dragonfly-card";
/** How long an unanswered "Open the roof?" stays on screen. */
const CONFIRM_TIMEOUT_MS = 10000;
const COVER_SUPPORTS_STOP = 8;

const ROOF_STATES = {
  open: "Open",
  closed: "Closed",
  opening: "Opening",
  closing: "Closing",
  unavailable: "Unavailable",
  unknown: "Unknown",
};

const ROOF_ACTIONS = {
  open: { service: "open_cover", label: "Open", question: "Open the roof?" },
  close: { service: "close_cover", label: "Close", question: "Close the roof?" },
  stop: { service: "stop_cover", label: "Stop" },
};

const STYLES = `
  :host { display: block; }
  ha-card { padding: 16px; }
  .header { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
  .title { font-size: 1.25rem; font-weight: 500; color: var(--primary-text-color); }
  .status { font-size: 0.85rem; color: var(--secondary-text-color); white-space: nowrap; }
  .status.problem { color: var(--error-color, #db4437); }
  h3 {
    margin: 20px 0 8px; font-size: 0.75rem; font-weight: 600; letter-spacing: 0.08em;
    text-transform: uppercase; color: var(--secondary-text-color);
  }
  .empty { color: var(--secondary-text-color); margin: 16px 0 0; }

  .roof { display: flex; align-items: center; gap: 16px; margin-top: 16px; }
  .roof svg { flex: 0 0 auto; width: 132px; height: 84px; }
  .roof .walls { fill: none; stroke: var(--secondary-text-color); stroke-width: 2; stroke-linejoin: round; }
  .roof .rail { stroke: var(--divider-color, #ccc); stroke-width: 2; stroke-linecap: round; }
  .roof .sky { fill: var(--primary-color); opacity: 0; transition: opacity 0.6s; }
  .roof .panel { fill: var(--primary-text-color); transition: transform 1.2s ease-in-out; }
  .roof[data-state="open"] .panel, .roof[data-state="closing"] .panel { transform: translateX(46px); }
  .roof[data-state="open"] .sky, .roof[data-state="opening"] .sky, .roof[data-state="closing"] .sky { opacity: 0.18; }
  .roof[data-state="opening"] .panel { animation: slide-open 2.4s ease-in-out infinite; }
  .roof[data-state="closing"] .panel { animation: slide-closed 2.4s ease-in-out infinite; }
  .roof[data-state="unavailable"] svg, .roof[data-state="unknown"] svg { opacity: 0.35; }
  @keyframes slide-open { from { transform: translateX(0); } to { transform: translateX(46px); } }
  @keyframes slide-closed { from { transform: translateX(46px); } to { transform: translateX(0); } }
  @media (prefers-reduced-motion: reduce) {
    .roof .panel { transition: none; animation: none !important; }
  }
  .roof-text { min-width: 0; }
  .roof-state { font-size: 1.5rem; font-weight: 500; color: var(--primary-text-color); }
  .roof-name { font-size: 0.85rem; color: var(--secondary-text-color); }

  .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 12px; }
  .question { flex: 1 1 100%; font-weight: 500; color: var(--primary-text-color); }
  button {
    font: inherit; font-weight: 500; cursor: pointer; border-radius: 18px; padding: 8px 16px; min-height: 36px;
    border: 1px solid var(--divider-color, #ccc); background: transparent; color: var(--primary-text-color);
  }
  button:hover:not(:disabled) { background: var(--secondary-background-color); }
  button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  button:disabled { opacity: 0.4; cursor: default; }
  button.primary { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
  button.primary:hover:not(:disabled) { background: var(--primary-color); filter: brightness(1.1); }
  .error {
    margin-top: 12px; padding: 8px 12px; border-radius: 8px; font-size: 0.9rem;
    color: var(--error-color, #db4437); background: var(--secondary-background-color);
  }

  .relays { display: flex; flex-wrap: wrap; gap: 8px; }
  .relay { display: inline-flex; align-items: center; gap: 8px; }
  .relay[aria-pressed="true"] {
    background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff);
  }
  .relay[aria-pressed="true"]:hover:not(:disabled) { background: var(--primary-color); filter: brightness(1.1); }
  .dot { width: 10px; height: 10px; border-radius: 50%; box-sizing: border-box; border: 2px solid currentColor; }
  .on > .dot, .relay[aria-pressed="true"] > .dot { background: currentColor; }

  .sensors { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 6px 16px; margin: 0; padding: 0; }
  .sensor { display: flex; align-items: center; gap: 8px; list-style: none; color: var(--secondary-text-color); min-width: 0; }
  .sensor.on { color: var(--primary-text-color); }
  .sensor.unavailable { opacity: 0.45; }
  .sensor span:last-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
`;

const ROOF_DRAWING = `
  <svg viewBox="0 0 132 84" aria-hidden="true">
    <rect class="sky" x="20" y="22" width="60" height="50"></rect>
    <line class="rail" x1="18" y1="22" x2="128" y2="22"></line>
    <path class="walls" d="M20 22 V72 H80 V22"></path>
    <line class="rail" x1="6" y1="72" x2="126" y2="72"></line>
    <rect class="panel" x="16" y="12" width="68" height="9" rx="2"></rect>
  </svg>`;

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

class DragonflyCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = undefined;
    /** What was last drawn, so a state change elsewhere in Home Assistant doesn't redraw the card. */
    this._drawn = "";
    /** The roof action awaiting confirmation: "open", "close" or null. */
    this._asking = null;
    this._askingTimer = undefined;
    this._error = "";
    this.shadowRoot.addEventListener("click", (event) => this._onClick(event));
  }

  static getStubConfig() {
    return {};
  }

  /** The form Home Assistant shows when the card is edited in the dashboard editor. */
  static getConfigForm() {
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "device_id", selector: { device: { integration: DOMAIN } } },
        { name: "confirm_roof", default: true, selector: { boolean: {} } },
        { name: "show_relays", default: true, selector: { boolean: {} } },
        { name: "show_sensors", default: true, selector: { boolean: {} } },
      ],
      computeLabel: (field) =>
        ({
          title: "Title",
          device_id: "Dragonfly (only needed if you have more than one)",
          confirm_roof: "Ask before opening or closing the roof",
          show_relays: "Show relays",
          show_sensors: "Show sensors",
        })[field.name],
    };
  }

  setConfig(config) {
    this._config = { confirm_roof: true, show_relays: true, show_sensors: true, ...config };
    this._drawn = "";
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 5;
  }

  disconnectedCallback() {
    clearTimeout(this._askingTimer);
  }

  /** The Dragonfly's entities, grouped by kind, with the device they belong to. */
  _model() {
    const hass = this._hass;
    const registered = Object.values(hass.entities || {}).filter((entry) => entry.platform === DOMAIN);
    const deviceId = this._config.device_id || (registered[0] && registered[0].device_id);
    const device = (hass.devices || {})[deviceId];
    const deviceName = device ? device.name_by_user || device.name || "" : "";

    const entities = registered
      .filter((entry) => entry.device_id === deviceId && !entry.hidden && hass.states[entry.entity_id])
      .map((entry) => {
        const state = hass.states[entry.entity_id];
        const fullName = state.attributes.friendly_name || entry.entity_id;
        const name = deviceName && fullName.startsWith(deviceName + " ") ? fullName.slice(deviceName.length + 1) : fullName;
        return { id: entry.entity_id, kind: entry.entity_id.split(".")[0], name, state };
      })
      .sort((a, b) => a.id.localeCompare(b.id));

    return {
      found: registered.length > 0,
      deviceName,
      roof: entities.find((entity) => entity.kind === "cover"),
      relays: entities.filter((entity) => entity.kind === "switch"),
      sensors: entities.filter((entity) => entity.kind === "binary_sensor"),
    };
  }

  _render() {
    if (!this._hass) return;
    const model = this._model();
    const signature = JSON.stringify([
      this._config,
      this._asking,
      this._error,
      model.deviceName,
      [model.roof, ...model.relays, ...model.sensors].map(
        (entity) => entity && [entity.id, entity.name, entity.state.state, entity.state.attributes.supported_features],
      ),
    ]);
    if (signature === this._drawn) return;
    this._drawn = signature;

    const everything = [model.roof, ...model.relays, ...model.sensors].filter(Boolean);
    const unreachable = everything.length > 0 && everything.every((entity) => entity.state.state === "unavailable");
    const title = this._config.title || model.deviceName || "Dragonfly";

    let body;
    if (!model.found) {
      body = `<p class="empty">No Dragonfly found. Add the Lunatico Dragonfly integration under Settings, Devices &amp; services.</p>`;
    } else {
      body =
        (model.roof ? this._roofHtml(model.roof) : "") +
        (this._error ? `<div class="error" role="alert">${escapeHtml(this._error)}</div>` : "") +
        (this._config.show_relays && model.relays.length ? `<h3>Relays</h3><div class="relays">${model.relays.map((r) => this._relayHtml(r)).join("")}</div>` : "") +
        (this._config.show_sensors && model.sensors.length ? `<h3>Sensors</h3><ul class="sensors">${model.sensors.map((s) => this._sensorHtml(s)).join("")}</ul>` : "");
    }

    this.shadowRoot.innerHTML = `
      <style>${STYLES}</style>
      <ha-card>
        <div class="header">
          <span class="title">${escapeHtml(title)}</span>
          ${unreachable ? `<span class="status problem">Not responding</span>` : ""}
        </div>
        ${body}
      </ha-card>`;
  }

  _roofHtml(roof) {
    const state = roof.state.state;
    const unavailable = state === "unavailable";
    const canStop = (roof.state.attributes.supported_features & COVER_SUPPORTS_STOP) !== 0;
    const asking = this._asking && ROOF_ACTIONS[this._asking];

    const actions = asking
      ? `<span class="question">${asking.question}</span>
         <button class="primary" data-roof="${this._asking}" data-confirmed>${asking.label} roof</button>
         <button data-cancel>Cancel</button>`
      : `<button data-roof="open" ${unavailable || state === "open" || state === "opening" ? "disabled" : ""}>Open</button>
         ${canStop ? `<button data-roof="stop" ${unavailable ? "disabled" : ""}>Stop</button>` : ""}
         <button data-roof="close" ${unavailable || state === "closed" || state === "closing" ? "disabled" : ""}>Close</button>`;

    return `
      <div class="roof" data-state="${escapeHtml(state)}">
        ${ROOF_DRAWING}
        <div class="roof-text">
          <div class="roof-state" role="status">${escapeHtml(ROOF_STATES[state] || state)}</div>
          <div class="roof-name">${escapeHtml(roof.name)}</div>
        </div>
      </div>
      <div class="actions">${actions}</div>`;
  }

  _relayHtml(relay) {
    const on = relay.state.state === "on";
    const unavailable = relay.state.state === "unavailable";
    return `<button class="relay" data-relay="${escapeHtml(relay.id)}" aria-pressed="${on}" ${unavailable ? "disabled" : ""}>
      <span class="dot"></span><span>${escapeHtml(relay.name)}</span></button>`;
  }

  _sensorHtml(sensor) {
    const state = sensor.state.state;
    const meaning = state === "on" ? "on" : state === "off" ? "off" : "unavailable";
    return `<li class="sensor ${meaning}" title="${escapeHtml(sensor.name)}: ${meaning}">
      <span class="dot"></span><span>${escapeHtml(sensor.name)}</span></li>`;
  }

  _onClick(event) {
    const button = event.target.closest("button");
    if (!button || button.disabled) return;
    if (button.dataset.cancel !== undefined) {
      this._ask(null);
    } else if (button.dataset.relay) {
      const turnOn = button.getAttribute("aria-pressed") !== "true";
      this._call("switch", turnOn ? "turn_on" : "turn_off", button.dataset.relay);
    } else if (button.dataset.roof) {
      this._onRoofButton(button.dataset.roof, button.dataset.confirmed !== undefined);
    }
  }

  _onRoofButton(action, confirmed) {
    const roof = this._model().roof;
    if (!roof) return;
    // Stop is never held up by a question.
    if (action !== "stop" && this._config.confirm_roof && !confirmed) {
      this._ask(action);
      return;
    }
    this._ask(null);
    this._call("cover", ROOF_ACTIONS[action].service, roof.id);
  }

  _ask(action) {
    clearTimeout(this._askingTimer);
    this._asking = action;
    this._error = "";
    if (action) this._askingTimer = setTimeout(() => this._ask(null), CONFIRM_TIMEOUT_MS);
    this._render();
  }

  async _call(domain, service, entityId) {
    this._error = "";
    this._render();
    try {
      await this._hass.callService(domain, service, { entity_id: entityId });
    } catch (error) {
      // For example "Roof not moved: binary_sensor.mount_parked is off, and must be on".
      this._error = (error && error.message) || "The Dragonfly did not do that.";
      this._render();
    }
  }
}

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE, DragonflyCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: CARD_TYPE,
    name: "Dragonfly",
    description: "Roof, relays and sensors of a Lunatico Dragonfly.",
    preview: false,
    documentationURL: "https://github.com/robbrad/lunaticoastro-dragonfly-controller#dashboard-card",
  });
}
