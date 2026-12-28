// Only run against the disposable installation on a fresh hosted CI runner.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { randomBytes } = require('node:crypto');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

assert.equal(process.env.GITHUB_ACTIONS, 'true');
assert.equal(process.env.RUNNER_ENVIRONMENT, 'github-hosted');
const base = 'http://127.0.0.1:3000';
const api = base + '/api/v1';
const code = fs.readFileSync('.csip/setup-code', 'utf8').trim();
const password = randomBytes(24).toString('hex');
const compose = (...args) => execFileSync('docker',
  ['compose', '--env-file', '.csip/compose.env', '-f', 'compose.selfhost.yml', ...args],
  {encoding: 'utf8'}).trim();
const click = (p, name) => p.getByRole('button', {name, exact: true}).click();
const fill = (p, name, value) => p.locator('[name="' + name + '"]').fill(value);

function healthy() {
  const services = compose('ps', '--services', '--filter', 'status=running').split('\n').sort();
  assert.deepEqual(services, ['backend', 'postgres', 'redis', 'web', 'worker']);
  for (const service of services) {
    const id = compose('ps', '-q', service);
    const check = (fmt) => execFileSync('docker', ['inspect', '-f', fmt, id], {encoding:'utf8'}).trim();
    assert.equal(check('{{.State.Health.Status}}'), 'healthy', service);
    const ports = JSON.parse(check('{{json .HostConfig.PortBindings}}')) || {};
    assert.deepEqual(ports, service === 'web' ? {'3000/tcp': [{HostIp:'127.0.0.1', HostPort:'3000'}]} : {});
  }
  console.log('All five services healthy. Only the loopback web port is published.');
}

async function verifyPortRetry() {
  // Reserve a real socket even on Docker hosts that use NAT without a listening proxy.
  const cwd = fs.mkdtempSync(path.join(process.env.RUNNER_TEMP, 'new install '));
  for (const file of ['start.py', 'compose.selfhost.yml']) fs.copyFileSync(file, path.join(cwd, file));
  for (const dir of ['backend', 'frontend']) fs.mkdirSync(path.join(cwd, dir));
  const server = require('node:net').createServer();
  server.listen(0, '127.0.0.1');
  await require('node:events').once(server, 'listening');
  try {
    const port = String(server.address().port);
    const first = spawnSync('python', ['start.py', '--check', '--port', port], { cwd, encoding: 'utf8' });
    assert.equal(first.status, 1);
    assert.ok(first.stderr.includes('Port ' + port + ' is unavailable'));
    assert.equal(fs.existsSync(path.join(cwd, '.csip')), false);
  } finally {
    server.close();
  }
  execFileSync('python', ['start.py', '--check', '--port', '3030'], { cwd });
  const settings = JSON.parse(fs.readFileSync(path.join(cwd, '.csip/installation.json'), 'utf8'));
  assert.equal(settings.origin, 'http://127.0.0.1:3030');
  const config = fs.readFileSync(path.join(cwd, '.csip/server.env'), 'utf8');
  assert.ok(config.split(/\r?\n/).includes('CSIP_GOOGLE_REDIRECT_URI=http://127.0.0.1:3030/search'));
  console.log('Occupied port left no settings. Retry and OAuth callback on port 3030 passed.');
}

async function verifyWorker(req, id) {
  const submitted = await req.post(api + '/coverage/' + id + '/analyze', { headers: { Origin: base } });
  assert.equal(submitted.status(), 200);
  const { task_id } = await submitted.json();
  assert.ok(task_id);
  for (let attempt = 0; attempt < 60; attempt++) {
    const response = await req.get(api + '/tasks/' + encodeURIComponent(task_id));
    assert.equal(response.status(), 200);
    const task = await response.json();
    if (task.status === 'SUCCESS') {
      assert.equal(task.result.topics_scored, 0);
      console.log('A real coverage job completed on the empty project with zero topics.');
      return;
    }
    assert.ok(['PENDING', 'STARTED'].includes(task.status), 'Worker did not complete the task');
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
  throw Error('Timed out waiting for the coverage worker');
}

async function trial() {
  healthy();
  await verifyPortRetry();
  const browser = await chromium.launch({executablePath: process.env.CHROME_BIN});
  async function visit(width) {
    const page = await browser.newPage({viewport: {width, height: 850}});
    page.setDefaultTimeout(20000);
    await page.route('**/*', route => new URL(route.request().url()).origin === base
      ? route.continue() : route.abort());
    await page.goto(base);
    return page;
  }
  try {
    const p = await visit(1360);
    const req = p.request;
    assert.equal((await req.get(api + '/projects')).status(), 401);
    assert.equal((await (await req.get(api + '/account')).json()).setup, true);
    const owner = 'editor@example.org';
    await fill(p,'email',owner);
    await fill(p,'code',code);
    await fill(p,'password',password);
    await click(p,'Continue');
    await fill(p,'workspace','Relay Editorial');
    await fill(p,'site','relay.example');
    await click(p,'Open workspace');
    await p.getByText('Review search demand', {exact:true}).waitFor();
    assert.equal(await p.getByText('Explore an example report').count(), 0);
    assert.ok((await p.context().cookies()).some(c => c.name === 'csip_local' && c.httpOnly));
    const projects = await (await req.get(api + '/projects')).json();
    assert.equal(projects.length, 1);
    const id = projects[0].id;
    assert.match(await (await req.get(api + '/projects/' + id + '/domains')).text(), /relay\.example/);
    const marketing = await (await req.get(api + '/marketing/' + id)).json();
    assert.equal(marketing.scheduler, true);
    assert.deepEqual(marketing.links, {});
    console.log('Owner setup, workspace, site, empty reports and scheduler configuration passed.');
    // The test report directory and this Next.js route share the name "coverage".
    const coverage = await p.goto(base + '/coverage');
    assert.equal(coverage.status(), 200);
    await p.getByRole('heading', {name:'Coverage',level:1,exact:true}).waitFor();
    assert.ok(await p.getByRole('button', {name:'Generate topics',exact:true}).isDisabled());
    await verifyWorker(req, id);
    const viewer = await visit(390);
    const email = 'reader@example.org';
    await p.goto(base + '/settings?tab=team');
    const team = p.locator('section').filter({has: p.getByRole('heading', {name: 'Invite a teammate'})});
    await fill(team,'email',email);
    await click(team,'Create invitation');
    const invitation = await team.locator('code').innerText();
    await click(viewer,'Have an invitation code?');
    await fill(viewer,'email',email);
    await fill(viewer,'password',password);
    await fill(viewer,'code',invitation);
    await click(viewer,'Join workspace');
    await viewer.getByRole('button',{name:'Account',exact:true}).waitFor();
    assert.equal((await viewer.request.get(api + '/projects')).status(),200);
    assert.equal((await viewer.request.post(api + '/projects',
      {headers:{Origin:base},data:{name:'Forbidden'}})).status(),403);
    p.once('dialog', d=>d.accept());
    const row=team.locator(':scope > div').filter({hasText:email});
    await click(row,'Disable');
    await row.getByText(/Inactive/).waitFor();
    assert.equal((await viewer.request.get(api + '/projects')).status(),401);
    await click(p,'Account');
    await click(p,'Sign out');
    await p.getByText('Welcome back').waitFor();
    assert.equal((await req.get(api + '/projects')).status(),401);
    console.log('Invitation, viewer access, denied edits, revocation and logout passed.');
    execFileSync('python',['start.py','--stop'],{stdio:'inherit'});
    execFileSync('python',['start.py'],{stdio:'inherit'});
    healthy();
    const back = await visit(1360);
    assert.equal((await (await back.request.get(api+'/account')).json()).setup,false);
    await fill(back,'email',owner);
    await fill(back,'password',password);
    await click(back,'Sign in');
    await back.getByRole('button',{name:'Account',exact:true}).waitFor();
    assert.equal((await (await back.request.get(api+'/projects')).json())[0].id,id);
    console.log('Restart and login retained the original project.');
    const pg = (...args) => compose('exec','-T','postgres',...args);
    pg('pg_dump','-U','csip','-d','csip','-Fc','-f','/tmp/verify.dump');
    pg('createdb','-U','csip','restore_check');
    pg('pg_restore','-U','csip','-d','restore_check','-e','/tmp/verify.dump');
    const query = sql => pg('psql','-U','csip','-d','restore_check','-Atc',sql);
    assert.equal(query('SELECT id FROM projects'), id);
    assert.equal(query("SELECT '[1,2]'::vector <-> '[1,2]'::vector"),'0');
    console.log('PostgreSQL backup restored in a separate database. Project ID and vector extension verified.');
  } finally { await browser.close(); }
}
trial().catch(error => {console.error(error.message.split('Call log:')[0].slice(0,320)); process.exitCode=1;});
