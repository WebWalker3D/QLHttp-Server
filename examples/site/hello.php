<?php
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

// Executes through PHP-CGI. QCS never serves this file as static source.
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
$name = $_POST['name'] ?? $_GET['name'] ?? 'world';
if (!is_string($name)) {
    http_response_code(400);
    echo json_encode(['error' => 'name must be a string']);
    exit;
}
echo json_encode([
    'message' => 'Hello, ' . $name . '!',
    'server' => 'Quantum Content Server',
    'method' => $_SERVER['REQUEST_METHOD'],
    'uri' => $_SERVER['REQUEST_URI'],
], JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE);
