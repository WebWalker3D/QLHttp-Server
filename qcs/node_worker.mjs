// SPDX-License-Identifier: CPAL-1.0
//
// The contents of this file are subject to the Common Public Attribution License Version 1.0
// (the "License"); you may not use this file except in compliance with the License. You may
// obtain a copy of the License at https://opensource.org/license/CPAL-1.0.
// Software distributed under the License is distributed on an "AS IS" basis, WITHOUT WARRANTY
// OF ANY KIND, either express or implied. See the License for rights and limitations.
// The Original Code is Quantum Content Server.
// The Original Developer is the Initial Developer.
// The Initial Developer of the Original Code is Blaine Bouvier. All portions of the code
// written by Blaine Bouvier are Copyright (c) 2026 Blaine Bouvier. All Rights Reserved.
// Contributor: none designated in this notice.

// One process per request. The application is trusted code, not a sandbox.
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { Console } from 'node:console';

const write = process.stdout.write.bind(process.stdout);
globalThis.console = new Console({ stdout: process.stderr, stderr: process.stderr });

async function main() {
  const wire = readFileSync(0);
  const boundary = wire.indexOf(10);
  if (boundary < 0 || boundary > 65536) throw new TypeError('Invalid worker request metadata');
  const input = JSON.parse(wire.subarray(0, boundary).toString('utf8'));
  const limit = input.maxBodyBytes;
  if (!Number.isInteger(input.bodyBytes) || input.bodyBytes < 0 || input.bodyBytes > limit ||
      wire.length - boundary - 1 !== input.bodyBytes) throw new TypeError('Invalid worker body length');
  const request = Object.freeze({
    method: input.method, url: input.url, path: input.path, query: input.query,
    headers: Object.freeze(input.headers), body: wire.subarray(boundary + 1),
  });
  const app = await import(pathToFileURL(process.argv[2]).href);
  const handler = typeof app.default === 'function' ? app.default
    : (typeof app.handler === 'function' ? app.handler : app.default?.handler);
  if (typeof handler !== 'function') throw new TypeError('Application must export a handler function');
  const output = await handler(request);
  if (!output || typeof output !== 'object') throw new TypeError('Handler must return a response');
  const status = output.status ?? 200;
  if (!Number.isInteger(status) || status < 200 || status > 599) throw new TypeError('Invalid status');
  let headers, body;
  if (output instanceof Response) {
    headers = [...output.headers].filter(([name]) => name !== 'set-cookie');
    for (const value of output.headers.getSetCookie()) headers.push(['set-cookie', value]);
    // Fixed storage bounds bookkeeping too: millions of one-byte chunks must
    // not turn an allowed response into millions of retained Buffer objects.
    const storage = Buffer.allocUnsafe(limit);
    let length = 0;
    if (output.body) {
      for await (const chunk of output.body) {
        if (!(chunk instanceof Uint8Array)) throw new TypeError('Response chunks must be Uint8Array');
        if (chunk.byteLength > limit - length) throw new RangeError('Response exceeds body limit');
        storage.set(chunk, length);
        length += chunk.byteLength;
      }
    }
    body = storage.subarray(0, length);
  } else {
    headers = Array.isArray(output.headers) ? output.headers : Object.entries(output.headers ?? {});
    if (output.body === undefined || output.body === null) body = Buffer.alloc(0);
    else if (typeof output.body === 'string' || output.body instanceof Uint8Array) {
      const length = typeof output.body === 'string' ? Buffer.byteLength(output.body) : output.body.byteLength;
      if (length > limit) throw new RangeError('Response exceeds body limit');
      body = Buffer.from(output.body);
    } else throw new TypeError('Response body must be a string or Uint8Array');
  }
  if (body.length > limit) throw new RangeError('Response exceeds body limit');
  let head = `Status: ${status}\r\n`;
  if (headers.length > 64) throw new RangeError('Too many response headers');
  for (const field of headers) {
    if (!Array.isArray(field) || field.length !== 2) throw new TypeError('Invalid header');
    const [name, value] = field;
    if (typeof name !== 'string' || typeof value !== 'string' ||
        !/^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/.test(name) || /[^\x20-\x7e]/.test(value)) {
      throw new TypeError('Invalid header');
    }
    if (name.toLowerCase() === 'status') throw new TypeError('Use the response status property');
    if (name.length > 64 || value.length > 8192) throw new RangeError('Response field exceeds limit');
    head += `${name}: ${value}\r\n`;
    if (Buffer.byteLength(head) > 16380) throw new RangeError('Response headers exceed limit');
  }
  head += '\r\n';
  if (Buffer.byteLength(head) > 16384) throw new RangeError('Response headers exceed limit');
  await new Promise((resolve, reject) => write(Buffer.concat([Buffer.from(head), body]), error => error ? reject(error) : resolve()));
}

try {
  await main();
  // A handler may leave timers or sockets alive; this is a per-request worker.
  process.exit(0);
} catch (error) {
  console.error(error.message);
  process.exit(1);
}
