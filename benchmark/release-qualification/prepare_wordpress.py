# SPDX-License-Identifier: CPAL-1.0
"""Prepare a fresh WordPress site and local core-update fixture under an empty work directory."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import secrets
import shutil
import tarfile

INSTALL_SHA256 = "053857d980eaee8702c617c685948becb9be2523ba0dcbc98e4dbb2300367c79"
UPDATE_SHA256 = "1c2cc8b25bf47aedc0bf5efcdd3188280cadab326ef40f2f90f84940517889a7"


def verify(path, expected):
    with path.open("rb") as handle:

        actual = file_digest(handle, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(f"Checksum mismatch for {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--update", type=Path, required=True)
    parser.add_argument("--database-env", type=Path, required=True)
    parser.add_argument("--database-port", type=int, required=True)
    args = parser.parse_args()
    work = args.work.resolve()
    verify(args.install, INSTALL_SHA256)
    verify(args.update, UPDATE_SHA256)
    work.mkdir()
    with tarfile.open(args.install) as archive:
        archive.extractall(work, filter="data")
    site = work / "wordpress"
    package = work / "upgrade.zip"
    shutil.copyfile(args.update, package)
    entries = dict(line.split("=", 1) for line in args.database_env.read_text().splitlines())
    settings = {
        "DB_NAME": entries["MARIADB_DATABASE"],
        "DB_USER": entries["MARIADB_USER"],
        "DB_PASSWORD": entries["MARIADB_PASSWORD"],
        "DB_HOST": f"127.0.0.1:{args.database_port}",
        "DB_CHARSET": "utf8mb4",
        "WP_HOME": "https://demo.ql",
        "WP_SITEURL": "https://demo.ql",
        "FS_METHOD": "direct",
    }
    for name in ("AUTH_KEY", "SECURE_AUTH_KEY", "LOGGED_IN_KEY", "NONCE_KEY",
                 "AUTH_SALT", "SECURE_AUTH_SALT", "LOGGED_IN_SALT", "NONCE_SALT"):
        settings[name] = secrets.token_urlsafe(48)

    def php_string(value):
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"

    config = site / "wp-config.php"
    config.touch(mode=0o600, exist_ok=False)
    config.write_text(
        "<?php\n" + "".join(f"define('{key}', {php_string(value)});\n" for key, value in settings.items())
        + "define('DISABLE_WP_CRON', true);\ndefine('WP_HTTP_BLOCK_EXTERNAL', true);\n"
        + f"$table_prefix = 'qcs_{secrets.token_hex(5)}_';\n"
        + "define('ABSPATH', __DIR__ . '/');\nrequire ABSPATH . 'wp-settings.php';\n"
    )
    plugins = site / "wp-content/mu-plugins"
    plugins.mkdir()
    (plugins / "qcs-fixture-update.php").write_text(
        "<?php\nadd_filter('pre_site_transient_update_core', static function () {\n"
        f"    $package = {php_string(str(package))};\n"
        "    return (object) ['last_checked' => time(), 'version_checked' => '7.1.5', 'updates' => [(object) [\n"
        "        'response' => 'upgrade', 'current' => '7.2', 'version' => '7.2', 'locale' => 'en_US',\n"
        "        'package' => $package, 'packages' => (object) ['full' => $package],\n"
        "        'php_version' => '7.4', 'mysql_version' => '5.5.5', 'new_files' => true,\n"
        "    ]]];\n});\n"
    )
    print(json.dumps(dict(root=str(site), update_archive=str(package))))


if __name__ == "__main__":
    main()
