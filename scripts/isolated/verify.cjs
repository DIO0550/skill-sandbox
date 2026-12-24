// Run before handing the shell to the user. No credentials or inference requests.
const assert = require('node:assert/strict');
const dns = require('node:dns');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const tls = require('node:tls');
const { execFileSync } = require('node:child_process');

function reachable(host, port) {
  return new Promise(resolve => {
    const socket = net.connect({ host, port, timeout: 2500 });
    const finish = value => { socket.destroy(); resolve(value); };
    socket.once('connect', () => finish(true));
    socket.once('timeout', () => finish(false));
    socket.once('error', () => finish(false));
  });
}

function denied(proxy, host, sni = host) {
  return new Promise((resolve, reject) => {
    const request = http.request({
      hostname: proxy.hostname, port: proxy.port, method: 'CONNECT', path: host + ':443',
      headers: { Host: host + ':443' }, timeout: 5000
    });
    request.on('timeout', () => request.destroy(Error('proxy timeout')));
    request.on('error', reject);
    request.on('connect', (reply, socket) => {
      if (reply.statusCode !== 200) {
        socket.destroy();
        resolve(reply.statusCode === 403);
        return;
      }
      // ssl-bump can acknowledge CONNECT before it has inspected the ClientHello.
      // Send no HTTP data or credentials. A successful tunnel must fail this test.
      const probe = tls.connect({ socket, servername: net.isIP(sni) ? undefined : sni });
      probe.setTimeout(5000, () => probe.destroy(Error('TLS probe timeout')));
      probe.once('secureConnect', () => { probe.destroy(); resolve(false); });
      probe.once('error', err => {
        if (['ECONNRESET', 'DEPTH_ZERO_SELF_SIGNED_CERT', 'ERR_SSL_SSLV3_ALERT_HANDSHAKE_FAILURE'].includes(err.code)) {
          resolve(true);
          return;
        }
        reject(err);
      });
    });
    request.end();
  });
}

async function verify(client, gateway) {
  assert.equal(process.getuid(), 1000);
  assert.equal(process.getgid(), 1000);
  assert.match(fs.readFileSync('/proc/self/status', 'utf8'), /^CapEff:\s*0+$/m);
  for (const file of ['/var/run/docker.sock', '/run/host-services/ssh-auth.sock', '/run/docker.sock']) {
    assert(!fs.existsSync(file), file);
  }
  for (const key of ['SSH_AUTH_SOCK', 'GH_TOKEN', 'GITHUB_TOKEN', 'ANTHROPIC_API_KEY', 'OPENAI_API_KEY']) {
    assert(!process.env[key], key);
  }
  for (const path of ['/workspace', '/home/claude', '/tmp']) fs.accessSync(path, fs.constants.W_OK);
  assert.throws(() => fs.writeFileSync('/var/tmp/isolated-probe', 'x'), { code: 'EROFS' });
  const interfaces = Object.values(os.networkInterfaces()).flat().filter(i => !i.internal);
  if (client === 'offline') {
    assert.equal(interfaces.length, 0);
    assert(!process.env.HTTPS_PROXY);
    return;
  }
  assert.equal(interfaces.filter(i => i.family === 'IPv4').length, 1);
  const proxy = new URL(process.env.HTTPS_PROXY);
  const resolver = new dns.promises.Resolver({ timeout: 1500, tries: 1 });
  await assert.rejects(resolver.resolve4('example.com'));
  // Docker Engine on Linux may not resolve host.docker.internal. Also probe
  // the actual host address on the egress bridge (CI listens on all interfaces).
  assert(net.isIPv4(gateway));
  for (const [host, port] of [['1.1.1.1', 443], ['169.254.169.254', 80],
                              ['host.docker.internal', 31678], [gateway, 31678]]) {
    assert.equal(await reachable(host, port), false, host);
  }
  const claude = client === 'claude';
  for (const host of ['github.com', '127.0.0.1', 'example.com', claude ? 'chatgpt.com' : 'api.anthropic.com']) {
    assert(await denied(proxy, host), host);
  }
  const allowed = claude ? 'api.anthropic.com' : 'chatgpt.com';
  assert(await denied(proxy, allowed, 'example.com'), 'unexpected SNI allowed');
  execFileSync('curl', ['-q', '--proxy', proxy.href, '--max-time', '15', '-sS', '-o', '/dev/null',
    'https://' + allowed + '/'], { timeout: 18000 });
  execFileSync(client, ['--version'], { timeout: 30000 });
  const args = claude ? ['auth', 'login', '--help'] : ['login', '--help'];
  const help = execFileSync(client, args, { timeout: 30000, encoding: 'utf8' });
  if (!claude) assert.match(help, /--device-auth/);
}

verify(process.argv[2], process.argv[3]).then(() => console.log('Isolation checks passed')).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
