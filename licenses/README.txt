License files bundled with dlqq-llm-webui
=========================================

This directory contains WebUI license texts. See ../LICENSE for the WebUI
license and ../THIRD-PARTY-NOTICES.txt for versions and copyright notices.

Files
-----

APACHE-2.0.txt           Apache License 2.0 for OpenSSL and Apache-licensed libraries
BSD-2-CLAUSE.txt         BSD 2-Clause License for CPython's libmpdec
BSD-3-CLAUSE.txt         BSD 3-Clause License for CPython's Zstandard
UNICODE-LICENSE.txt      Unicode License V3 for CPython Unicode data
SOURCE-AVAILABILITY.txt  Sources for CPython and MPL-covered Python material
PYTHON-BUNDLED-LIBS.txt  Native components included in the CPython runtime
QQBOT-NODEJS-MIT.txt     Tencent QQ bot SDK, protocol reference only

Additional notices
------------------

- The interpreter license is ../.runtime/win/python/LICENSE.txt on Windows
  and ../.runtime/linux/python/lib/python3.14/LICENSE.txt on Linux.
- Under ../.runtime/win/python/licenses/ or ../.runtime/linux/python/licenses/,
  packages.json and THIRD-PARTY-NOTICES.txt index WebUI packages, copyright and
  license files. These include vendored notices for pip and setuptools.
- Each frontend library retains its own licenses under ../web/libs/.
  The unmodified KaTeX fonts retain ../web/libs/katex/fonts/OFL.txt.
- PyTorch, NumPy and transformers are optional local installations. A shared
  dependency is distributed only if required by the reviewed runtime set.
