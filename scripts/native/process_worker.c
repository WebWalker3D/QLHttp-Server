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


#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <unistd.h>

extern char **environ;

static int parse_limit(const char *text, rlim_t *limit) {
    char *end;
    if (*text < '0' || *text > '9') return -1;
    errno = 0;
    unsigned long long value = strtoull(text, &end, 10);
    if (errno || *end || (rlim_t)value != value || (rlim_t)value == RLIM_INFINITY) return -1;
    *limit = (rlim_t)value;
    return 0;
}

static int set_limit(int resource, rlim_t value) {
    const struct rlimit limit = {value, value};
    return setrlimit(resource, &limit);
}

static int clean_environment(void) {
    if (unsetenv("LD_LIBRARY_PATH") || unsetenv("LD_LIBRARY_PATH_ORIG") ||
        unsetenv("QCS_BUNDLE_ROOT")) return -1;
    for (char **entry = environ; *entry;) {
        if (strncmp(*entry, "_PYI_", 5) != 0) {
            ++entry;
            continue;
        }
        const char *end = strchr(*entry, '=');
        if (!end) return -1;
        char *name = strndup(*entry, (size_t)(end - *entry));
        if (!name) return -1;
        int status = unsetenv(name);
        free(name);
        if (status) return -1;
        // unsetenv compacts environ; the next entry occupies this position.
    }
    return 0;
}

int main(int argc, char **argv) {
    rlim_t cpu, memory;
    if (argc < 4 || parse_limit(argv[1], &cpu) || parse_limit(argv[2], &memory)) return 125;
    if (set_limit(RLIMIT_CPU, cpu) || (memory && set_limit(RLIMIT_AS, memory)) ||
        set_limit(RLIMIT_CORE, 0) || set_limit(RLIMIT_NOFILE, 64) ||
        clean_environment()) return 125;
    execv(argv[3], &argv[3]);
    return 126;
}
