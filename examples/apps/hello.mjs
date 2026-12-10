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

/** QCS per-request Node module. Keep application modules outside the web root. */
export default async function handle(request) {
  if (!['GET', 'HEAD', 'POST'].includes(request.method)) {
    return { status: 405, headers: { allow: 'GET, HEAD, POST' }, body: 'Method Not Allowed' };
  }
  const params = new URLSearchParams(request.query);
  const name = params.get('name') || 'world';
  return {
    status: 200,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
    body: JSON.stringify({
      message: `Hello, ${name}!`, server: 'Quantum Content Server',
      method: request.method, path: request.path, receivedBytes: request.body.length,
    }),
  };
}
