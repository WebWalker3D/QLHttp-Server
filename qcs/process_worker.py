# SPDX-License-Identifier: CPAL-1.0
#
# The contents of this file are subject to the Common Public Attribution License Version 1.0
# (the "License"); you may not use this file except in compliance with the License. You may
# obtain a copy of the License at https://opensource.org/license/CPAL-1.0.
# Software distributed under the License is distributed on an "AS IS" basis, WITHOUT WARRANTY
# OF ANY KIND, either express or implied. See the License for rights and limitations.
# The Original Code is Quantum Content Server.
# The Original Developer is the Initial Developer.
# The Initial Developer of the Original Code is Blaine Bouvier. All portions of the code
# written by Blaine Bouvier are Copyright (c) 2026 Blaine Bouvier. All Rights Reserved.
# Contributor: none designated in this notice.

"""Apply POSIX worker limits in a fresh process, then replace it with the runtime."""
import os
import resource
import sys


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    cpu = int(args[0])
    memory = int(args[1])
    command = args[2:]
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    if memory:
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    environment = dict(os.environ)
    if getattr(sys, "frozen", False):
        # The frozen interpreter has finished loading. Its private loader paths
        # must not override libraries used by unrelated CGI executables. The
        # bundled PHP/Node launchers establish their own trusted runtime paths.
        for name in tuple(environment):
            if name in {"LD_LIBRARY_PATH", "LD_LIBRARY_PATH_ORIG", "QCS_BUNDLE_ROOT"} or name.startswith("_PYI_"):
                environment.pop(name)
    os.execvpe(command[0], command, environment)


if __name__ == "__main__":
    main()
