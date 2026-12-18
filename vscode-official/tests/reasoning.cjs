'use strict';
// Exercise shipped UI modules with local and authenticated account preferences.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const acorn = require('../tools/node_modules/acorn');
const walk = require('../tools/node_modules/acorn-walk');
const stage = path.join(__dirname, '../stage-0.4/extension/webview/assets/async');
function moduleFunction(file, id) {
  const source = fs.readFileSync(path.join(stage, file), 'utf8');
  let body;
  walk.simple(acorn.parse(source, { ecmaVersion: 'latest', sourceType: 'module' }), {
    Property(node) {
      if ((node.key.name || node.key.value) === id && node.method) body = source.slice(node.value.start, node.value.end);
    },
  });
  assert.ok(body, id);
  return vm.runInThisContext('(function' + body + ')');
}
function evaluate(factory, dependencies) {
  const exports = {};
  const require = id => dependencies[id] || {};
  require.d = (target, getters, values) => {
    Object.assign(target, values);
    for (const [key, get] of Object.entries(getters)) Object.defineProperty(target, key, { get });
  };
  factory({}, exports, require);
  return exports;
}
const preferences = moduleFunction('545142.e04ae70455.js', 'Q3tq');
const catalog = moduleFunction('980474.3292b83dbb.js', 'Xvtr');
const query = moduleFunction('545142.e04ae70455.js', 'j44z');
const supported = ['low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'persistent'];
for (const authenticated of [false, true]) {
  const stored = ['low', 'medium', 'high', 'xhigh'];
  const values = { account: authenticated ? 'test-account' : null, user: authenticated ? 'test-user' : null,
    cloud: { data: { reasoningEffortVisibility: { enabled: stored } } }, local: stored };
  const get = atom => atom?.read ? atom.read() : values[atom];
  const output = evaluate(preferences, {
    RqCy: { Ee: (_, create) => create({ derived$: (_, read) => ({ read }) }, { get }) },
    ZUyv: { KYW: { enabledReasoningEfforts: 'local' } },
    SPnB: { chatGptAuthenticatedUserId$: 'user' }, axVx: { Sk: 'account', s6: 'cloud' },
    RxZZ: { CN: (get, key) => get(key) },
  });
  const enabled = get(output.pN);
  assert.ok(enabled.has('max') && enabled.has('ultra') && enabled.has('persistent'));
  assert.deepEqual(stored, ['low', 'medium', 'high', 'xhigh'], 'stored preferences are unchanged');
  const filter = evaluate(catalog, { FQih: { eE: effort => supported.includes(effort) } }).a;
  const models = [
    { model: 'astra', isDefault: true, supportedReasoningEfforts: supported.map(reasoningEffort => ({ reasoningEffort })) },
    { model: 'ordinary', supportedReasoningEfforts: [{ reasoningEffort: 'medium' }] },
  ];
  const params = { models, enabledReasoningEfforts: enabled, includeUltraReasoningEffort: false };
  const result = filter(params);
  assert.deepEqual(result.models[0].supportedReasoningEfforts.map(x => x.reasoningEffort), ['low', 'medium', 'high', 'xhigh', 'max', 'persistent']);
  assert.deepEqual(result.models[1].supportedReasoningEfforts, [{ reasoningEffort: 'medium' }]);
  assert.deepEqual(filter({ ...params, authMethod: 'copilot' }).models[0].supportedReasoningEfforts, [{ reasoningEffort: 'medium' }]);
  const queries = evaluate(query, {
    RqCy: { Q8: () => Symbol('derived'), vU: (_, create) => create, T1: () => Symbol('state') },
    B81s: { I2: 'config' }, wCOm: { cc: () => false },
    PhR6: { D: 'hosts' }, Q4dB: { o: () => ['models'] },
    Q3tq: { pN: output.pN }, Xvtr: { a: filter },
    OeLR: { bo: () => false }, kfGJ: { fI: 'local' }, rvFo: { D: { FIVE_MINUTES: 300000 } },
  });
  for (const includeUltraReasoningEffort of [true, false]) {
    const options = queries.SV({ hostId: 'local', authMethod: authenticated ? 'chatgpt' : 'apikey', teamCatalog: null, includeUltraReasoningEffort }, {
      get: atom => atom === 'config' ? { data: null } : atom === 'hosts' ? ['local'] : atom === output.pN ? enabled : false,
      scope: {}, queryClient: {},
    });
    const result = options.select({ data: models });
    assert.equal(result.models[0].supportedReasoningEfforts.some(x => x.reasoningEffort === 'ultra'), includeUltraReasoningEffort);
    assert.deepEqual(result.models[1].supportedReasoningEfforts, [{ reasoningEffort: 'medium' }]);
  }
}
console.log('Reasoning visibility: local and ChatGPT preferences, Ultra query, explicit exclusion and model/Copilot restrictions passed');
