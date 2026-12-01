/* Aquarius dashboard. All custom controls are bundled with the integration. */
class AquariusDashboardStrategy extends HTMLElement {
  static async generate(config, hass) {
    const [registry, devices] = await Promise.all([
      hass.callWS({ type: "config/entity_registry/list" }),
      hass.callWS({ type: "config/device_registry/list" }),
    ]);
    const byDevice = new Map();
    for (const entity of registry) {
      if (entity.platform !== "aquarius" || entity.disabled_by || entity.hidden_by) continue;
      const match = /^([0-9A-F]{3})_(.+)$/.exec(entity.unique_id);
      if (!match) continue;
      if (!byDevice.has(match[1])) byDevice.set(match[1], { deviceId: entity.device_id, entities: new Map() });
      byDevice.get(match[1]).entities.set(match[2], entity);
    }
    const views = [];
    for (const [id, controller] of [...byDevice].sort(([a], [b]) => a.localeCompare(b))) {
      const device = devices.find(item => item.id === controller.deviceId);
      const title = device?.name_by_user || device?.name || `Aquarius ${id}`;
      const get = key => controller.entities.get(key)?.entity_id;
      const cards = [];
      const status = ["online", "paused", "problem", "alarm", "clock", "pump"].map(get).filter(Boolean);
      if (status.length) cards.push({ type: "entities", title: "Состояние контроллера", show_header_toggle: false, entities: status });
      const controls = [["stop_all", "Остановить все · пауза 1 мин", "mdi:stop-circle-outline"], ["resume", "Снять паузу", "mdi:play-circle-outline"]]
        .filter(([key]) => get(key))
        .map(([key, name, icon]) => ({ type: "button", entity: get(key), name, icon, tap_action: { action: "perform-action", perform_action: "button.press", target: { entity_id: get(key) } } }));
      if (controls.length) cards.push({ type: "horizontal-stack", cards: controls });
      const measurements = ["pressure", "temperature_1", "temperature_2", "rain", "flow", "moisture_1", "moisture_2", "voltage", "current"].map(get).filter(Boolean);
      if (measurements.length) cards.push({ type: "entities", title: "Датчики", show_header_toggle: false, entities: measurements });
      const temperatures = ["temperature_1", "temperature_2"].map(get).filter(Boolean);
      if (temperatures.length) cards.push({ type: "history-graph", title: "Температура за сутки", hours_to_show: 24, min_y_axis: 0, fit_y_data: true, entities: temperatures });
      const channels = [...controller.entities.keys()].map(key => /^channel_(\d+)$/.exec(key)).filter(Boolean).map(match => Number(match[1])).sort((a, b) => a - b);
      for (let start = 0; start < channels.length; start += 5) {
        const group = channels.slice(start, start + 5);
        const rows = [];
        for (const channel of group) {
          const entityId = get(`channel_${channel}`);
          const durationId = get(`channel_${channel}_duration`);
          const originalName = hass.states[entityId]?.attributes.friendly_name || `Канал ${channel}`;
          const name = originalName.startsWith(`${device?.name} `) ? originalName.slice(device.name.length + 1) : originalName;
          rows.push({ entity: entityId, name, duration: durationId });
        }
        cards.push({ type: "custom:aquarius-channels-card", title: `Каналы ${group[0]}–${group.at(-1)}`, entities: rows });
      }
      if (channels.length) cards.push({ type: "custom:aquarius-activity-card",
        entities: channels.map(channel => ({entity: get(`channel_${channel}`), name: `${channel}`})) });
      const diagnostic = ["rssi", "avr_version", "esp_version"].map(get).filter(Boolean);
      if (diagnostic.length) cards.push({ type: "entities", title: "Диагностика", show_header_toggle: false, entities: diagnostic });
      views.push({ title, path: `aquarius-${id.toLowerCase()}`, cards });
    }
    if (!views.length) {
      views.push({ title: "Aquarius", path: "aquarius", cards: [{ type: "markdown", content: "Добавьте контроллер: **Настройки → Устройства и службы → Добавить интеграцию → Aquarius**. Затем обновите страницу панели." }] });
    }
    views.push({ title: "Расписание HA", path: "schedule", type: "panel", cards: [{ type: "custom:aquarius-schedule-card" }] });
    return { title: config.title || "Aquarius", views };
  }
}

/* A single accessible row: name, minutes, switch. State remains SENSOR-owned. */
class AquariusChannelsCard extends HTMLElement {
  constructor() { super(); this.attachShadow({mode:"open"}); this._rows = []; }
  getCardSize() { return 1 + this._rows.length; }
  setConfig(config) {
    this._config = config;
    this.shadowRoot.innerHTML = `<style>
      :host{display:block} ha-card{padding:16px} h2{font-size:20px;font-weight:400;margin:0 0 8px}
      .row{display:flex;align-items:center;gap:8px;min-height:48px} .name{display:flex;align-items:center;gap:10px;flex:1;min-width:0;background:none;border:0;color:var(--primary-text-color);font:inherit;text-align:left;padding:8px 0;cursor:pointer}
      .name span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap} ha-icon{color:var(--state-icon-color);--mdc-icon-size:20px;flex:none}
      input[type=number]{box-sizing:border-box;width:64px;min-height:38px;border:1px solid var(--divider-color);border-radius:8px;color:var(--primary-text-color);background:var(--card-background-color);font:inherit;text-align:center;padding:5px}
      .unit{font-size:12px;color:var(--secondary-text-color)} .toggle{appearance:none;flex:none;width:36px;height:22px;border-radius:12px;background:var(--disabled-text-color,#999);position:relative;cursor:pointer;margin:0 0 0 6px}
      .toggle::before{content:"";position:absolute;top:3px;left:3px;width:16px;height:16px;border-radius:50%;background:var(--card-background-color,white)}
      .toggle:checked{background:var(--primary-color)} .toggle:checked::before{transform:translateX(14px)} input:disabled{opacity:.5;cursor:default}
      input:focus-visible,button:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px} .error{font-size:13px;color:var(--error-color);margin:8px 0 0} .error:empty{display:none}
    </style><ha-card><h2></h2><div class="rows"></div><p class="error" role="alert"></p></ha-card>`;
    this.shadowRoot.querySelector("h2").textContent = config.title || "Каналы";
    this._rows = config.entities.map(item => {
      const row = document.createElement("div"); row.className = "row";
      const name = document.createElement("button"); name.className = "name";
      const icon = document.createElement("ha-icon"); icon.setAttribute("icon", "mdi:water");
      const label = document.createElement("span"); label.textContent = item.name;
      name.append(icon, label);
      name.onclick = () => this.dispatchEvent(new CustomEvent("hass-more-info", {detail:{entityId:item.entity},bubbles:true,composed:true}));
      row.append(name);
      let minutes;
      if (item.duration) {
        minutes = document.createElement("input"); minutes.type="number"; minutes.min="1"; minutes.max="999"; minutes.step="1";
        minutes.setAttribute("aria-label", `${item.name}: длительность, мин`); minutes.title="Длительность следующего ручного включения, мин";
        minutes.onchange = () => this._saveDuration(record).catch(error => this._error(error));
        const unit = document.createElement("span"); unit.className="unit"; unit.textContent="мин";
        row.append(minutes, unit);
      }
      const toggle=document.createElement("input"); toggle.type="checkbox"; toggle.className="toggle"; toggle.role="switch"; toggle.setAttribute("aria-label", item.name);
      const record={...item, row, icon, minutes, toggle, busy:false, saving:undefined};
      toggle.onchange=() => this._toggle(record, toggle.checked);
      row.append(toggle); this.shadowRoot.querySelector(".rows").append(row);
      return record;
    });
    this._update();
  }
  set hass(value) { this._hass=value; this._update(); }
  _error(error) { this.shadowRoot.querySelector(".error").textContent=error?.message || String(error || ""); }
  _update() {
    if (!this._hass) return;
    for (const row of this._rows) {
      const state=this._hass.states[row.entity];
      row.toggle.checked=state?.state==="on";
      row.toggle.disabled=row.busy || !["on","off"].includes(state?.state);
      row.icon.style.color=state?.state==="on" ? "var(--primary-color)" : "";
      if (row.minutes) {
        const duration=this._hass.states[row.duration];
        const valid=Number.isFinite(Number(duration?.state)) && !["unknown","unavailable",undefined].includes(duration?.state);
        row.minutes.disabled=row.busy || !valid;
        if (this.shadowRoot.activeElement!==row.minutes && !row.saving) row.minutes.value=valid ? duration.state : "";
      }
    }
  }
  async _saveDuration(row, value = Number(row.minutes?.value)) {
    if (!row.minutes) return;
    if (row.saving) await row.saving;
    if (!Number.isInteger(value) || value<1 || value>999) { row.minutes.reportValidity(); throw new Error("Укажите целое число минут от 1 до 999."); }
    if (Number(this._hass.states[row.duration]?.state)===value) return;
    row.saving=this._hass.callService("number","set_value",{entity_id:row.duration,value});
    try { await row.saving; } finally { row.saving=undefined; }
  }
  async _toggle(row, on) {
    if (row.busy) return;
    const minutes=Number(row.minutes?.value);
    row.busy=true; this._error(); this._update();
    try {
      if (on) await this._saveDuration(row, minutes);
      await this._hass.callService("switch", on ? "turn_on" : "turn_off", {entity_id:row.entity});
    } catch (error) { this._error(error); }
    finally { row.busy=false; this._update(); }
  }
}
if (!customElements.get("aquarius-channels-card")) customElements.define("aquarius-channels-card", AquariusChannelsCard);

function aquariusOnIntervals(history, start, end, current) {
  const timestamp = value => typeof value === "number" ? value * 1000 : Date.parse(value);
  const points = history.map(point => ({state:point.s ?? point.state,
    at:timestamp(point.lu ?? point.last_updated ?? point.last_changed)}));
  if (current) points.push({state:current.state, at:Date.parse(current.last_changed)});
  const ordered=points.filter(point => Number.isFinite(point.at) && point.at<=end).sort((a,b)=>a.at-b.at);
  const intervals=[];
  for (let index=0; index<ordered.length; index++) {
    const point=ordered[index], until=ordered[index+1]?.at ?? end;
    if (point.state === "on" && until>Math.max(start,point.at)) intervals.push([Math.max(start,point.at), until]);
  }
  return intervals;
}

/* Small read-only recorder timeline. Refreshes HA history, never the controller. */
class AquariusActivityCard extends HTMLElement {
  constructor() { super(); this.attachShadow({mode:"open"}); }
  setConfig(config) { this._config=config; this._render(); }
  getCardSize() { return Math.ceil(1 + (this._config?.entities.length || 0)/3); }
  set hass(value) { this._hass=value; if (this._connected && !this._timer) this._start(); }
  connectedCallback() { this._connected=true; if (this._hass) this._start(); }
  disconnectedCallback() { this._connected=false; clearInterval(this._timer); this._timer=undefined; }
  _start() { if (this._timer) return; this._refresh(); this._timer=setInterval(()=>this._refresh(),60000); }
  async _refresh() {
    if (this._busy || !this._hass || !this._config) return;
    this._busy=true;
    const end=Date.now(), start=end-86400000;
    try {
      const history=await this._hass.callWS({type:"history/history_during_period",start_time:new Date(start).toISOString(),end_time:new Date(end).toISOString(),
        entity_ids:this._config.entities.map(item=>item.entity),minimal_response:true,no_attributes:true,include_start_time_state:true});
      if (!this._connected) return;
      this._history=history; this._startAt=start; this._endAt=end; this._error=undefined; this._render();
    } catch (error) { this._error=error.message || String(error); this._render(); }
    finally { this._busy=false; }
  }
  _render() {
    if (!this._config) return;
    this.shadowRoot.innerHTML=`<style>
      :host{display:block} ha-card{padding:14px 16px} h2{font-size:18px;font-weight:400;margin:0 0 10px;display:flex;justify-content:space-between;align-items:center}
      a{color:var(--primary-color);font-size:12px;text-decoration:none} .row{display:grid;grid-template-columns:30px 1fr;gap:8px;align-items:center;height:16px;font-size:12px}
      svg{width:100%;height:8px;display:block;background:var(--secondary-background-color);border-radius:3px} rect{fill:var(--primary-color)}
      .axis{display:flex;justify-content:space-between;margin:5px 0 0 38px;color:var(--secondary-text-color);font-size:11px}
      .note{font-size:12px;color:var(--secondary-text-color);margin:8px 0 0}
    </style><ha-card><h2>Сработки · 24 ч <a>История ↗</a></h2><div class="rows"></div><div class="axis"><span>−24 ч</span><span>−12 ч</span><span>сейчас</span></div><p class="note"></p></ha-card>`;
    const link=this.shadowRoot.querySelector("a"); link.href=`/history?entity_id=${encodeURIComponent(this._config.entities.map(item=>item.entity).join(","))}`;
    const root=this.shadowRoot.querySelector(".rows");
    for (const item of this._config.entities) {
      const row=document.createElement("div"); row.className="row";
      const label=document.createElement("span"); label.textContent=item.name;
      const svg=document.createElementNS("http://www.w3.org/2000/svg","svg"); svg.setAttribute("viewBox","0 0 1000 8"); svg.setAttribute("preserveAspectRatio","none");
      const points=this._history?.[item.entity] || [];
      const intervals=this._startAt ? aquariusOnIntervals(points,this._startAt,this._endAt,this._hass.states[item.entity]) : [];
      for (const [from,to] of intervals) {
        const rect=document.createElementNS("http://www.w3.org/2000/svg","rect");
        rect.setAttribute("x",String((from-this._startAt)/86400)); rect.setAttribute("y","0"); rect.setAttribute("width",String(Math.max(.8,(to-from)/86400))); rect.setAttribute("height","8"); svg.append(rect);
      }
      const name=this._hass?.states[item.entity]?.attributes.friendly_name || item.name;
      row.title=`${name}: ${intervals.length ? "были включения" : points.length ? "включений за сутки не было" : "нет записанной истории"}`;
      svg.setAttribute("role","img"); svg.setAttribute("aria-label",row.title); row.append(label,svg); root.append(row);
    }
    this.shadowRoot.querySelector(".note").textContent=this._error ? `История недоступна: ${this._error}` : this._history ? "Полосы — фактические включения. Обновление раз в минуту." : "Загрузка истории…";
  }
}
if (!customElements.get("aquarius-activity-card")) customElements.define("aquarius-activity-card", AquariusActivityCard);

/* Programs are standard blueprint automations, saved through HA's config API.
   This card provides a form and status; HA alone owns the trigger/timetable. */
const AQUARIUS_BLUEPRINT = "aquarius/channel_schedule_v1.yaml";
const AQUARIUS_DAYS = [["mon", "Пн"], ["tue", "Вт"], ["wed", "Ср"], ["thu", "Чт"], ["fri", "Пт"], ["sat", "Сб"], ["sun", "Вс"]];

function aquariusProgramConfig(id, values, previous = {}) {
  return { ...previous, id, alias: values.name, use_blueprint: {
    ...previous.use_blueprint, path: AQUARIUS_BLUEPRINT,
    input: { ...previous.use_blueprint?.input, channel_entity: values.channel_entity,
      weekdays: values.weekdays, start_time: values.start_time, minutes: values.minutes },
  } };
}

class AquariusScheduleCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._connected = false;
    this._busy = false;
    this._editing = undefined;
  }

  setConfig() {}
  getCardSize() { return 7; }
  set hass(value) {
    this._hass = value;
    if (!this._ready) this._build();
    const fingerprint = this._data?.programs.map(program => [
      value.states[program.entity_id]?.state, value.states[program.channel_entity]?.state,
    ].join(":" )).join("|");
    if (fingerprint !== this._fingerprint) {
      this._fingerprint = fingerprint;
      this._renderPrograms();
    }
    if (this._connected && !this._started) this._start();
  }

  connectedCallback() {
    this._connected = true;
    if (this._hass && !this._started) this._start();
  }

  disconnectedCallback() {
    this._connected = false;
    this._started = false;
    clearInterval(this._timer);
    clearInterval(this._clockTimer);
    this._clockSample = undefined;
    this._unsubscribe?.();
    this._unsubscribe = undefined;
  }

  _start() {
    this._started = true;
    this._refresh();
    this._timer = setInterval(() => { if (!this._busy) this._refresh(); }, 30000);
    this._clockTimer = setInterval(() => this._renderClock(), 1000);
    this._hass.connection.subscribeEvents(() => this._refresh(), "aquarius_program_result")
      .then(unsubscribe => { if (this._connected) this._unsubscribe = unsubscribe; else unsubscribe(); })
      .catch(() => {}); // Polling remains available after reconnects.
  }

  _build() {
    this._ready = true;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display:block; box-sizing:border-box; max-width:900px; margin:0 auto; padding:16px; }
        ha-card { padding:24px; color:var(--primary-text-color); }
        h1 { font-size:24px; font-weight:500; margin:0 0 8px; } h2 { font-size:18px; margin:0; }
        p { line-height:1.5; margin:8px 0; } .muted, small { color:var(--secondary-text-color); }
        .toolbar, .actions, .heading, .days { display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
        .toolbar { margin:20px 0; } .heading { justify-content:space-between; }
        .server-clock { margin:16px 0; padding:12px 14px; border-radius:10px; background:var(--secondary-background-color); }
        .server-clock time { display:block; font-size:21px; font-variant-numeric:tabular-nums; margin:4px 0; overflow-wrap:anywhere; }
        .server-clock small { display:block; }
        button, .link { font:inherit; color:var(--primary-color); cursor:pointer; padding:9px 13px;
          border:1px solid var(--divider-color); border-radius:10px; background:var(--card-background-color); text-decoration:none; }
        button.primary { color:var(--text-primary-color,white); background:var(--primary-color); border-color:var(--primary-color); }
        button:disabled { opacity:.5; cursor:default; } button:focus-visible, a:focus-visible { outline:2px solid var(--primary-color); }
        article { border-top:1px solid var(--divider-color); padding:20px 0; } article:last-child { padding-bottom:0; }
        .program-name { flex:1; min-width:150px; overflow-wrap:anywhere; } .switch { display:flex; gap:8px; align-items:center; cursor:pointer; }
        input[type=checkbox] { width:20px; height:20px; accent-color:var(--primary-color); }
        .switch input { appearance:none; width:38px; height:22px; border-radius:12px; position:relative; background:var(--disabled-text-color,#999); }
        .switch input::before { content:""; position:absolute; width:18px; height:18px; top:2px; left:2px; border-radius:50%; background:var(--card-background-color,white); }
        .switch input:checked { background:var(--primary-color); } .switch input:checked::before { transform:translateX(16px); }
        .switch input:disabled { opacity:.5; }
        .badge { display:inline-block; border-radius:7px; padding:3px 8px; background:var(--secondary-background-color); font-size:13px; }
        .result { border-left:3px solid var(--divider-color); padding-left:12px; margin:12px 0; font-size:14px; }
        .skipped, .error, .attempted, .unconfirmed, .superseded { border-color:var(--warning-color,#e99b13); }
        .published, .confirmed { border-color:var(--primary-color); } .error-text { color:var(--error-color,#db4437); overflow-wrap:anywhere; }
        form { border:1px solid var(--divider-color); padding:18px; border-radius:12px; margin-bottom:22px; }
        form[hidden] { display:none; } .field { display:block; margin:14px 0; }
        .field input, select { display:block; box-sizing:border-box; width:100%; min-height:44px; margin-top:6px; padding:10px;
          color:var(--primary-text-color); background:var(--card-background-color); border:1px solid var(--divider-color); border-radius:8px; font:inherit; }
        .fields { display:grid; grid-template-columns:1fr 1fr; gap:16px; } fieldset { border:0; padding:0; margin:14px 0; }
        .day { display:flex; gap:5px; align-items:center; } .day input { margin:0; }
        @media(max-width:450px) { ha-card { padding:16px; } .fields { gap:10px; } .actions { gap:8px; } button,.link { padding:8px 10px; } }
      </style>
      <ha-card>
        <h1>Расписание HA</h1>
        <p class="muted">Одна программа — один канал. HA отправляет команду в назначенное время, Aquarius сам отсчитывает длительность и выключает канал.</p>
        <div class="server-clock"><small>Сейчас в Home Assistant</small><time id="server-time">Получение времени HA…</time><small id="zone"></small><small id="clock-sync"></small></div>
        <div class="toolbar"><button class="primary" id="create">＋ Новая программа</button><button id="refresh">Обновить</button></div>
        <p id="error" class="error-text" role="alert" hidden></p>
        <form hidden>
          <h2 id="form-title">Новая программа</h2>
          <label class="field">Название<input name="program_name" required maxlength="120" autocomplete="off"></label>
          <label class="field">Контроллер и канал<select name="channel" required></select></label>
          <fieldset><legend>Дни недели</legend><div class="days"></div></fieldset>
          <div class="fields">
            <label class="field">Начало<input name="start_time" type="time" step="1" required></label>
            <label class="field">Длительность, мин<input name="minutes" type="number" min="1" max="999" step="1" required></label>
          </div>
          <p class="muted" id="form-note"></p>
          <div class="actions"><button class="primary" type="submit" id="save-enable">Сохранить и включить</button><button type="submit" id="save">Сохранить выключенной</button><button type="button" id="cancel">Отмена</button></div>
        </form>
        <div id="programs"><p class="muted">Загрузка программ…</p></div>
        <p class="muted" style="font-size:13px;margin-top:22px">Связь определяется по LWT=1. Включение подтверждается состоянием SENSOR.Chn без опроса контроллера. Без связи, при паузе, ошибке или уже включённом канале старт пропускается. Пропущенные старты не догоняются. Выключение программы отменяет будущие старты; текущий полив останавливается отдельно.</p>
      </ha-card>`;
    const root = this.shadowRoot;
    this._form = root.querySelector("form");
    for (const [value, name] of AQUARIUS_DAYS) {
      const label = document.createElement("label");
      label.className = "day";
      const input = document.createElement("input");
      input.type = "checkbox"; input.name = "weekday"; input.value = value;
      label.append(input, document.createTextNode(name));
      root.querySelector(".days").append(label);
    }
    root.querySelector("#create").onclick = () => this._edit();
    root.querySelector("#cancel").onclick = () => { this._form.hidden = true; this._editing = undefined; this._error(); };
    root.querySelector("#refresh").onclick = () => this._refresh();
    this._form.onsubmit = event => { event.preventDefault(); this._save(event.submitter?.id === "save-enable"); };
  }

  _error(message) {
    const box = this.shadowRoot.querySelector("#error");
    box.textContent = message || "";
    box.hidden = !message;
  }

  async _refresh() {
    const sentAt = performance.now();
    try {
      this._data = await this._hass.callWS({ type: "aquarius/schedules/list" });
      const receivedAt = performance.now();
      const timestamp = Date.parse(this._data.server_time);
      this._clockSample = Number.isFinite(timestamp) ? { timestamp:timestamp + (receivedAt - sentAt) / 2, at:receivedAt } : undefined;
      this._clockFailed = false;
      this.shadowRoot.querySelector("#zone").textContent = `Часовой пояс Home Assistant: ${this._data.time_zone}`;
      this._renderClock();
      this._renderPrograms();
      return this._data;
    } catch (error) {
      this._clockFailed = true;
      this._renderClock();
      this._error(`Не удалось загрузить расписание: ${error.message || error}`);
    }
  }

  _renderClock(tick = performance.now()) {
    if (!this._ready) return;
    const clock = this.shadowRoot.querySelector("#server-time");
    const note = this.shadowRoot.querySelector("#clock-sync");
    const sample = this._clockSample;
    if (!sample) {
      clock.textContent = "Время HA недоступно";
      clock.removeAttribute("datetime");
      note.textContent = this._clockFailed ? "Нет связи с HA. Нажмите «Обновить»." : "Обновите интеграцию, чтобы получать время сервера.";
      return;
    }
    const age = Math.max(0, tick - sample.at);
    const stale = this._clockFailed || age > 90000;
    // Tick from the server sample with a monotonic clock. The device's wall
    // clock may be wrong, which is exactly what this display helps diagnose.
    const at = new Date(sample.timestamp + (stale ? 0 : age));
    clock.setAttribute("datetime", at.toISOString());
    clock.textContent = new Intl.DateTimeFormat("ru-RU", { timeZone:this._data.time_zone,
      weekday:"short", day:"2-digit", month:"long", year:"numeric",
      hour:"2-digit", minute:"2-digit", second:"2-digit", hourCycle:"h23" }).format(at);
    note.textContent = stale ? "Нет синхронизации с HA. Показано последнее полученное время." : "Время сервера HA · синхронизация раз в 30 секунд";
  }

  _date(value) {
    return value ? new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium", timeStyle: "short", timeZone: this._data.time_zone }).format(new Date(value)) : "—";
  }

  _renderPrograms() {
    if (!this._data || !this._ready) return;
    const root = this.shadowRoot.querySelector("#programs");
    root.replaceChildren();
    if (!this._data.programs.length) {
      const p = document.createElement("p"); p.className = "muted";
      p.textContent = "Программ пока нет. Создайте первую — она сохранится выключенной, чтобы вы могли проверить параметры.";
      root.append(p);
    }
    for (const program of this._data.programs) {
      const article = document.createElement("article");
      const heading = document.createElement("div"); heading.className = "heading";
      const title = document.createElement("h2"); title.className = "program-name"; title.textContent = program.name;
      const label = document.createElement("label"); label.className = "switch";
      const toggle = document.createElement("input"); toggle.type = "checkbox"; toggle.role = "switch";
      const enabled = this._hass.states[program.entity_id]?.state === "on";
      toggle.checked = enabled; toggle.disabled = this._busy || !this._hass.user?.is_admin;
      toggle.setAttribute("aria-label", `Программа ${program.name}`);
      toggle.onchange = () => this._toggle(program, toggle.checked);
      label.append(toggle, document.createTextNode(enabled ? "Включена" : "Выключена"));
      heading.append(title, label); article.append(heading);
      const state = this._hass.states[program.channel_entity];
      const channel = this._data.channels.find(item => item.entity_id === program.channel_entity);
      const description = document.createElement("p");
      description.textContent = channel ? `Aquarius ${channel.controller_id} · ${channel.name} · канал ${channel.channel}` : program.channel_entity || "Канал не задан";
      article.append(description);
      if (program.weekdays) {
        const schedule = document.createElement("p"); schedule.className = "muted";
        schedule.textContent = `${AQUARIUS_DAYS.filter(([day]) => program.weekdays.includes(day)).map(([,name]) => name).join(", ")} · ${program.start_time} · ${program.minutes} мин`;
        article.append(schedule);
      }
      const next = document.createElement("p");
      next.textContent = enabled ? `Следующий старт: ${this._date(program.next_run)}` : "Следующий старт: программа выключена";
      article.append(next);
      const badge = document.createElement("span"); badge.className = "badge";
      badge.textContent = `Канал сейчас: ${{on:"включён", off:"выключен"}[state?.state] || "нет связи"}`;
      article.append(badge);
      if (program.warning) { const warning = document.createElement("p"); warning.className = "error-text"; warning.textContent = program.warning; article.append(warning); }
      const result = document.createElement("div"); result.className = `result ${program.last_result?.status || ""}`;
      const resultTitle = { published:"Команда отправлена", confirmed:"Включение подтверждено", unconfirmed:"Подтверждение не получено", superseded:"Отправлена следующая команда", skipped:"Старт пропущен", error:"Ошибка отправки", attempted:"Итог отправки неизвестен" }[program.last_result?.status];
      result.textContent = program.last_result ? `${resultTitle || "Результат запуска"} · ${this._date(program.last_result.at)}. ${program.last_result.reason}` : "Последний результат: запусков ещё не было.";
      article.append(result);
      const actions = document.createElement("div"); actions.className = "actions";
      if (this._hass.user?.is_admin) {
        const edit = document.createElement("button"); edit.textContent = "Изменить"; edit.disabled = this._busy || !program.weekdays;
        edit.onclick = () => this._edit(program); actions.append(edit);
        const link = document.createElement("a"); link.className = "link"; link.textContent = "Открыть в HA";
        link.href = `/config/automation/edit/${encodeURIComponent(program.id)}`; actions.append(link);
      }
      if (state?.state === "on") {
        const stop = document.createElement("button"); stop.textContent = "Остановить канал"; stop.disabled = this._busy;
        stop.onclick = () => this._action(() => this._hass.callService("switch", "turn_off", { entity_id: program.channel_entity })); actions.append(stop);
      }
      article.append(actions); root.append(article);
    }
    this.shadowRoot.querySelector("#create").disabled = this._busy || !this._hass.user?.is_admin || !this._data.channels.length;
  }

  _edit(program) {
    this._editing = program;
    this._error();
    const fields = this._form.elements;
    fields.program_name.value = program?.name || "";
    fields.channel.replaceChildren();
    for (const item of this._data.channels) {
      const option = document.createElement("option"); option.value = item.entity_id;
      option.textContent = `Aquarius ${item.controller_id} · ${item.name} (канал ${item.channel})`;
      fields.channel.append(option);
    }
    if (program && !this._data.channels.some(item => item.entity_id === program.channel_entity)) {
      const option = document.createElement("option"); option.value = program.channel_entity; option.textContent = `${program.channel_entity} (недоступен)`; fields.channel.append(option);
    }
    if (program) fields.channel.value = program.channel_entity;
    fields.start_time.value = program?.start_time || "06:00:00";
    fields.minutes.value = program?.minutes || 5;
    for (const input of this._form.querySelectorAll("[name=weekday]")) input.checked = (program?.weekdays || AQUARIUS_DAYS.map(([day]) => day)).includes(input.value);
    this.shadowRoot.querySelector("#form-title").textContent = program ? "Изменить программу" : "Новая программа";
    this.shadowRoot.querySelector("#save-enable").hidden = !!program;
    this.shadowRoot.querySelector("#save").textContent = program ? "Сохранить" : "Сохранить выключенной";
    this.shadowRoot.querySelector("#form-note").textContent = program ? "Время программы не меняет ручное время канала. Статус включения сохраняется." : "«Сохранить и включить» активирует будущие старты. «Сохранить выключенной» оставит программу без запусков. Длительность независима от ручного времени канала.";
    this._form.hidden = false;
    fields.program_name.focus();
  }

  async _action(operation) {
    if (this._busy) return;
    this._busy = true; this._error(); this._renderPrograms();
    for (const button of this._form.querySelectorAll("button")) button.disabled = true;
    try { await operation(); } catch (error) { this._error(error.message || String(error)); }
    finally {
      this._busy = false;
      for (const button of this._form.querySelectorAll("button")) button.disabled = false;
      await this._refresh();
    }
  }

  async _waitFor(id, predicate) {
    for (let attempt = 0; attempt < 40; attempt++) {
      const data = await this._hass.callWS({ type: "aquarius/schedules/list" });
      const program = data.programs.find(item => item.id === id);
      if (program && predicate(program)) { this._data = data; return program; }
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    throw new Error("HA сохранил файл, но не подтвердил загрузку программы. Обновите список и проверьте журнал автоматизаций.");
  }

  async _save(enableAfterSave = false) {
    const fields = this._form.elements;
    const values = { name: fields.program_name.value.trim(), channel_entity: fields.channel.value,
      weekdays: [...this._form.querySelectorAll("[name=weekday]:checked")].map(input => input.value),
      start_time: fields.start_time.value.length === 5 ? fields.start_time.value + ":00" : fields.start_time.value,
      minutes: Number(fields.minutes.value) };
    if (!values.name || !values.weekdays.length || !Number.isInteger(values.minutes) || values.minutes < 1 || values.minutes > 999) {
      this._error("Укажите название, хотя бы один день и целое число минут от 1 до 999."); return;
    }
    await this._action(async () => {
      const current = this._editing;
      const id = current?.id || `aquarius_${Date.now()}_${Math.random().toString(16).slice(2,10)}`;
      const endpoint = `config/automation/config/${encodeURIComponent(id)}`;
      const previous = current ? await this._hass.callApi("GET", endpoint) : {};
      if (current && previous.use_blueprint?.path !== AQUARIUS_BLUEPRINT) throw new Error("Автоматизация изменена в HA. Обновите список перед редактированием.");
      const config = aquariusProgramConfig(id, values, previous);
      if (!current) config.initial_state = false;
      await this._hass.callApi("POST", endpoint, config);
      // Retain the saved ID if a later load/cleanup fails, so a retry edits the
      // same automation instead of creating another copy.
      if (!current) this._editing = { id, ...values };
      const loaded = await this._waitFor(id, program => program.name === values.name && program.channel_entity === values.channel_entity && program.minutes === values.minutes && program.start_time === values.start_time && JSON.stringify(program.weekdays) === JSON.stringify(values.weekdays));
      if (config.initial_state === false) {
        // Create disabled before it can ever attach a trigger. Once the entity
        // exists off, removing initial_state restores normal HA persistence.
        await this._hass.callService("automation", "turn_off", { entity_id: loaded.entity_id });
        delete config.initial_state;
        await this._hass.callApi("POST", endpoint, config);
        await this._waitFor(id, program => program.initial_state == null && !program.enabled);
      }
      if (enableAfterSave && !current) {
        await this._hass.callService("automation", "turn_on", { entity_id: loaded.entity_id });
        await this._waitFor(id, program => program.enabled);
      }
      this._form.hidden = true;
      this._editing = undefined;
    });
  }

  async _toggle(program, enabled) {
    await this._action(async () => {
      // Complete a creation interrupted between its two safe writes, if any.
      if (enabled && program.initial_state === false) {
        const endpoint = `config/automation/config/${encodeURIComponent(program.id)}`;
        const config = await this._hass.callApi("GET", endpoint);
        delete config.initial_state;
        await this._hass.callApi("POST", endpoint, config);
        await this._waitFor(program.id, item => item.initial_state == null);
      }
      await this._hass.callService("automation", enabled ? "turn_on" : "turn_off", { entity_id: program.entity_id });
      await this._waitFor(program.id, item => item.enabled === enabled);
    });
  }
}

if (!customElements.get("aquarius-schedule-card")) customElements.define("aquarius-schedule-card", AquariusScheduleCard);

if (!customElements.get("ll-strategy-dashboard-aquarius")) {
  customElements.define("ll-strategy-dashboard-aquarius", AquariusDashboardStrategy);
}
