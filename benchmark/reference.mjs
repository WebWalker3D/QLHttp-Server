// SPDX-License-Identifier: CPAL-1.0
import http from 'node:http';
import {createReadStream, statSync} from 'node:fs';
import {spawn} from 'node:child_process';
import {pipeline} from 'node:stream';
import {respond} from './app.mjs';

const [site, port, worker, php, ini] = process.argv.slice(2);
const types = {html: 'text/html', json: 'application/json', css: 'text/css',
               js: 'text/javascript', png: 'image/png', bin: 'application/octet-stream'};

function fresh(req, res, command, args, input, env) {
    const child = spawn(command, args, {env, stdio: ['pipe', 'pipe', 'inherit']});
    const output = [];
    child.stdout.on('data', chunk => output.push(chunk));
    child.on('error', () => res.writeHead(502).end());
    child.stdin.on('error', () => {});
    child.on('close', code => {
        if (res.writableEnded) return;
        const wire = Buffer.concat(output);
        const boundary = /\r?\n\r?\n/.exec(wire.toString('latin1'));
        if (code || !boundary) return res.writeHead(502).end();
        const body = wire.subarray(boundary.index + boundary[0].length);
        res.writeHead(200, {'content-type': 'application/json', 'content-length': body.length});
        res.end(body);
    });
    if (input === null) req.pipe(child.stdin);
    else child.stdin.end(input);
}

http.createServer((req, res) => {
    const path = new URL(req.url, 'http://localhost').pathname;
    if (path === '/api-fresh') {
        const input = JSON.stringify({method: req.method, url: req.url, path, query: 'n=1000',
                                      headers: req.headers, bodyBytes: 0, maxBodyBytes: 8388608}) + '\n';
        return fresh(req, res, process.execPath, ['--max-old-space-size=128', worker, new URL('./app.mjs', import.meta.url).pathname],
                     input, {PATH: '/usr/bin:/bin', LANG: 'C.UTF-8', LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH || ''});
    }
    if (path === '/api') {
        const body = respond(req.url);
        return res.writeHead(200, {'content-type': 'application/json', 'content-length': Buffer.byteLength(body)}).end(body);
    }
    if (path === '/app.php') {
        const env = {
            PATH: '/usr/bin:/bin', LANG: 'C.UTF-8', PHP_INI_SCAN_DIR: '',
            GATEWAY_INTERFACE: 'CGI/1.1', REQUEST_METHOD: req.method,
            QUERY_STRING: new URL(req.url, 'http://localhost').search.slice(1),
            DOCUMENT_ROOT: site, SCRIPT_FILENAME: site + path, SCRIPT_NAME: path,
            REQUEST_URI: req.url, SERVER_NAME: 'localhost', SERVER_PORT: port,
            SERVER_PROTOCOL: 'HTTP/1.1', REDIRECT_STATUS: '200',
            CONTENT_LENGTH: req.headers['content-length'] || '0',
        };
        if (req.headers['content-type']) env.CONTENT_TYPE = req.headers['content-type'];
        return fresh(req, res, php, ['-c', ini], null, env);
    }
    if (!/^\/[\w-]+\.(html|json|css|js|png|bin)$/.test(path)) return res.writeHead(404).end();
    let info;
    try { info = statSync(site + path); }
    catch { return res.writeHead(404).end(); }
    const tag = '"' + info.size + '-' + info.mtimeMs + '"';
    if (req.headers['if-none-match'] === tag) return res.writeHead(304, {etag: tag}).end();
    const headers = {etag: tag, 'content-type': types[path.split('.').at(-1)], 'content-length': info.size};
    const range = /^bytes=(\d+)-(\d+)$/.exec(req.headers.range || '');
    const start = range ? Number(range[1]) : 0;
    const end = range ? Number(range[2]) : info.size - 1;
    if (range) {
        headers['content-range'] = `bytes ${start}-${end}/${info.size}`;
        headers['content-length'] = end - start + 1;
    }
    res.writeHead(range ? 206 : 200, headers);
    pipeline(createReadStream(site + path, {start, end}), res, () => {});
}).listen(Number(port), '127.0.0.1', () => console.log('ready'));
