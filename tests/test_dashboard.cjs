const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

global.HTMLElement = class {};
const definitions = new Map();
global.customElements = { get: key => definitions.get(key), define: (key, value) => definitions.set(key, value) };
vm.runInThisContext(fs.readFileSync('custom_components/aquarius/frontend/aquarius-strategy.js', 'utf8'));
const strategy = definitions.get('ll-strategy-dashboard-aquarius');
const entity = (id, key, extra = {}) => ({ platform: 'aquarius', unique_id: `${id}_${key}`, entity_id: `${key.startsWith('channel_') ? 'switch' : 'sensor'}.${id.toLowerCase()}_${key}`, device_id: id, ...extra });
const hass = registry => ({ callWS: async message => message.type.includes('entity_registry') ? registry : [{ id: '297', name: 'Aquarius 297' }, { id: '21E', name: 'Aquarius 21E' }], states: {} });

test('one view per controller; existing MQTT entities are excluded', async () => {
  const result = await strategy.generate({}, hass([entity('297', 'channel_1'), entity('21E', 'channel_1'), entity('297', 'legacy', { platform: 'mqtt' })]));
  assert.deepEqual(result.views.map(view => view.path), ['aquarius-21e', 'aquarius-297', 'schedule']);
});

test('channel duration uses actual registry entity IDs; header toggles are absent', async () => {
  const result = await strategy.generate({}, hass([entity('297', 'channel_1'), entity('297', 'channel_1_duration', { entity_id: 'number.user_renamed_time' })]));
  const card = result.views[0].cards.find(card => card.title === 'Каналы 1–1');
  assert.equal(card.type, 'custom:aquarius-channels-card');
  assert.equal(card.entities[0].duration, 'number.user_renamed_time');
});

test('hidden and disabled entities are not shown', async () => {
  const result = await strategy.generate({}, hass([entity('297', 'channel_1'), entity('297', 'channel_2', { disabled_by: 'user' }), entity('297', 'channel_3', { hidden_by: 'user' })]));
  assert.equal(result.views[0].cards[0].entities.length, 1);
});

test('no integration devices yields setup instructions', async () => {
  const result = await strategy.generate({}, hass([]));
  assert.equal(result.views[0].cards[0].type, 'markdown');
});

test('pressure is the first measurement, ahead of flow', async () => {
  const result = await strategy.generate({}, hass([entity('353','temperature_1'),entity('353','pressure'),entity('353','flow')]));
  const card = result.views[0].cards.find(card => card.title === 'Датчики');
  assert.deepEqual(card.entities, ['sensor.353_pressure','sensor.353_temperature_1','sensor.353_flow']);
});

test('stop-all uses button.press and a visible one-minute pause label', async () => {
  const result = await strategy.generate({}, hass([entity('297', 'stop_all', { entity_id: 'button.aquarius_stop' })]));
  const button = result.views[0].cards[0].cards[0];
  assert.match(button.name, /пауза 1 мин/);
  assert.equal(button.tap_action.perform_action, 'button.press');
});

test('schedule is one shared tab and uses the installed editor card', async () => {
  const result = await strategy.generate({}, hass([entity('353', 'channel_1'), entity('297', 'channel_1')]));
  const tabs = result.views.filter(view => view.path === 'schedule');
  assert.equal(tabs.length, 1);
  assert.equal(tabs[0].cards[0].type, 'custom:aquarius-schedule-card');
  assert.ok(definitions.get('aquarius-schedule-card'));
});

test('editing a program preserves HA config and its independent duration', () => {
  const result = aquariusProgramConfig('abc', { name:'Утро', channel_entity:'switch.renamed', weekdays:['mon'], start_time:'06:00:00', minutes:17 },
    { description:'my note', trace:{stored_traces:8}, use_blueprint:{path:AQUARIUS_BLUEPRINT,input:{minutes:5}} });
  assert.equal(result.use_blueprint.input.minutes, 17);
  assert.equal(result.use_blueprint.input.channel_entity, 'switch.renamed');
  assert.deepEqual(result.trace, {stored_traces:8});
  assert.equal(result.description, 'my note');
  assert.equal(result.initial_state, undefined);
});

const scheduleCard = definitions.get('aquarius-schedule-card');
function clockContext(sample) {
  const attributes = {};
  const clock = {textContent:'', setAttribute:(key,value)=>attributes[key]=value, removeAttribute:key=>delete attributes[key]};
  const note = {textContent:''};
  return {clock,note,attributes,context:{_ready:true,_data:{time_zone:'Europe/Samara'},_clockSample:sample,
    shadowRoot:{querySelector:selector=>selector === '#server-time' ? clock : note}}};
}

test('clock shows server time in HA timezone and ticks without using device wall time', () => {
  const {context,clock,attributes} = clockContext({timestamp:Date.parse('2026-12-01T13:47:00Z'),at:1000});
  const originalNow=Date.now;
  Date.now=()=>Date.parse('2000-01-01T00:00:00Z');
  try { scheduleCard.prototype._renderClock.call(context,2200); }
  finally { Date.now=originalNow; }
  assert.match(clock.textContent,/17:47:01/);
  assert.match(clock.textContent,/2026/);
  assert.equal(attributes.datetime,'2026-12-01T13:47:01.200Z');
});

test('clock marks a lost or stale server sample instead of presenting it as current', () => {
  const {context,clock,note,attributes} = clockContext({timestamp:Date.parse('2026-12-01T13:47:00Z'),at:1000});
  scheduleCard.prototype._renderClock.call(context,92000);
  assert.match(note.textContent,/последнее полученное время/);
  assert.match(clock.textContent,/17:47:00/);
  context._clockSample=undefined;
  scheduleCard.prototype._renderClock.call(context,92000);
  assert.equal(clock.textContent,'Время HA недоступно');
  assert.equal(attributes.datetime,undefined);
});

function saveContext(previous, failCleanup = false) {
  const calls = [];
  let saved;
  const context = {
    _editing: previous ? {id:'existing'} : undefined,
    _form: { hidden:false, elements: {
      program_name:{value:'Утро'}, channel:{value:'switch.renamed'}, start_time:{value:'06:00'}, minutes:{value:'17'},
    }, querySelectorAll:() => [{value:'mon'}, {value:'fri'}] },
    _hass: {
      callApi: async (method, endpoint, data) => {
        calls.push({method,endpoint,data: data && structuredClone(data)});
        if (method === 'GET') return previous;
        if (failCleanup && saved) throw new Error('network interrupted');
        saved = structuredClone(data);
      },
      callService: async (...args) => calls.push({service:args}),
    },
    _waitFor: async (id, predicate) => {
      const inputs = saved.use_blueprint.input;
      const program = {id, entity_id:'automation.program', name:saved.alias, enabled:calls.some(item => item.service?.[1] === 'turn_on'), initial_state:saved.initial_state, ...inputs};
      assert.equal(predicate(program), true);
      return program;
    },
    _action: async operation => operation(),
    _error: message => { throw new Error(message); },
  };
  return {context,calls};
}

test('new program is first saved disabled and only uses automation.turn_off', async () => {
  const {context,calls} = saveContext();
  await scheduleCard.prototype._save.call(context);
  const writes = calls.filter(item => item.method === 'POST');
  assert.equal(writes.length, 2);
  assert.equal(writes[0].data.initial_state, false);
  assert.equal(writes[1].data.initial_state, undefined);
  assert.deepEqual(calls.find(item => item.service).service, ['automation', 'turn_off', {entity_id:'automation.program'}]);
  assert.equal(context._form.hidden, true);
});

test('editing changes inputs without enabling or starting the channel', async () => {
  const {context,calls} = saveContext({alias:'Old', use_blueprint:{path:AQUARIUS_BLUEPRINT,input:{minutes:5}}});
  await scheduleCard.prototype._save.call(context);
  assert.deepEqual(calls.map(item => item.method), ['GET','POST']);
  assert.equal(calls[1].data.use_blueprint.input.minutes, 17);
});

test('interrupted creation retains saved ID for retry and never enables it', async () => {
  const {context,calls} = saveContext(undefined, true);
  await assert.rejects(scheduleCard.prototype._save.call(context), /network interrupted/);
  assert.match(context._editing.id, /^aquarius_/);
  assert.equal(calls[0].data.initial_state, false);
  assert.equal(context._form.hidden, false);
  assert.ok(calls.filter(item => item.service).every(item => item.service[1] === 'turn_off'));
});

test('explicit save-and-enable activates only after safe creation and cleanup', async () => {
  const {context,calls} = saveContext();
  await scheduleCard.prototype._save.call(context, true);
  assert.deepEqual(calls.filter(item => item.service).map(item => item.service[1]), ['turn_off','turn_on']);
  assert.equal(calls.at(-1).service[1], 'turn_on');
});

test('temperature includes zero and channel history uses switches, not commands', async () => {
  const result = await strategy.generate({}, hass([entity('353','temperature_1'),entity('353','channel_1'),entity('353','rssi')]));
  const temp=result.views[0].cards.find(card => card.title === 'Температура за сутки');
  assert.equal(temp.min_y_axis, 0);
  assert.equal(temp.fit_y_data, true);
  const history=result.views[0].cards.find(card => card.type === 'custom:aquarius-activity-card');
  assert.deepEqual(history.entities, [{entity:'switch.353_channel_1',name:'1'}]);
  assert.ok(result.views[0].cards.find(card => card.title === 'Диагностика').entities.includes('sensor.353_rssi'));
});

test('activity shows actual on intervals and gaps, including an on state at the left boundary', () => {
  const at=Date.parse('2026-12-01T10:00:00Z');
  const entry=(seconds,state)=>({lu:(at+seconds*1000)/1000,s:state});
  assert.deepEqual(aquariusOnIntervals([entry(-60,'on'),entry(60,'off'),entry(120,'on'),entry(180,'unavailable')],at,at+240000), [[at,at+60000],[at+120000,at+180000]]);
  assert.deepEqual(aquariusOnIntervals([],at,at+60000,{state:'off',last_changed:new Date(at).toISOString()}),[]);
  assert.deepEqual(aquariusOnIntervals([entry(0,'off')],at,at+60000,{state:'on',last_changed:new Date(at+30000).toISOString()}),[[at+30000,at+60000]]);
});

const channelsCard = definitions.get('aquarius-channels-card');
test('switch awaits saved duration and off remains possible with an invalid input', async () => {
  const calls=[];
  const context={_hass:{callService:async(...args)=>calls.push(args)}, _saveDuration:async()=>calls.push(['save']), _error:()=>{}, _update:()=>{}};
  const row={entity:'switch.353_channel_1',busy:false};
  await channelsCard.prototype._toggle.call(context,row,true);
  assert.deepEqual(calls.map(item=>item[0]), ['save','switch']);
  calls.length=0;
  context._saveDuration=async()=>{throw new Error('invalid')};
  await channelsCard.prototype._toggle.call(context,row,false);
  assert.equal(calls[0][1],'turn_off');
});
