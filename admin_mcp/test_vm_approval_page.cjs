// Browser contract regression without granting an approval or using credentials.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, 'approval_page.js'), 'utf8');
const rid = '1'.repeat(64);
const base = {
  version: 2, repository: 'mkraja826/Tradebot2.0', environment: 'recover-admin-vm',
  mode: 'activation', action: 'initialize_admin', request_id: rid, operator: 'alice',
  expires: Math.floor(Date.now() / 1000) + 300,
  parameters: {root: '/var/lib/recover-admin-v2/control', commit_sha: 'a'.repeat(40)}
};
async function check(intent, allowed) {
  const elements = new Map();
  const context = {
    document: {getElementById(id) {
      if (!elements.has(id)) elements.set(id, {disabled: true, textContent: '', addEventListener() {}});
      return elements.get(id);
    }},
    isSecureContext: true, location: {origin: 'https://tradingbot.micirql.com', search: '?request=' + rid},
    window: {PublicKeyCredential: function() {}}, URLSearchParams,
    fetch: async () => ({ok: true, json: async () => ({intent, fingerprint: '2'.repeat(64)})})
  };
  vm.runInNewContext(source, context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(elements.get('approve')?.disabled === false, allowed, JSON.stringify(intent));
  if (allowed) {
    assert.equal(elements.get('action').textContent, intent.action);
    assert.equal(elements.get('source').textContent, intent.parameters.from_commit || 'Not applicable');
  }
}
(async () => {
  await check(base, true);
  await check({...base, parameters: {...base.parameters, from_commit: 'b'.repeat(40)}}, false);
  await check({...base, parameters: {...base.parameters, root: '/tmp/test'}}, false);
  await check({...base, environment: 'isolated-test'}, false);
  await check({...base, expires: 1}, false);
  for (const action of ['upgrade_admin', 'rollback_version']) {
    await check({...base, action, parameters: {...base.parameters, from_commit: 'b'.repeat(40)}}, true);
    await check({...base, action}, false);
  }
  const operation = {...base, environment:'recover-admin-operations', mode:'execute', action:'admin_operation',
    parameters:{operation:'run_tests', arguments:{}, plan_digest:'3'.repeat(64)}};
  await check(operation, true);
  await check({...operation, mode:'dry-run'}, false);
  await check({...operation, environment:'recover-admin-vm'}, false);
  await check({...operation, parameters:{...operation.parameters, plan_digest:'wrong'}}, false);
  await check({...operation, parameters:{...operation.parameters, operation:'shell'}}, false);
  await check({...operation, parameters:{...operation.parameters, arguments:{command:'id'}}}, false);
  console.log('15 approval-page scope checks passed');
})().catch(error => { console.error(error); process.exitCode = 1; });

