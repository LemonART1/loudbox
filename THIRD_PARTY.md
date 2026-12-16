# Third party dependencies

Runtime dependencies are used by the application. Build and test dependencies are only used to build or verify the project. License texts for the runtime libraries and Python are bundled in the release archive under `licenses/`.

## Runtime

| Name | Version | License |
|---|---|---|
| numpy | 2.5.5 | BSD-3-Clause, with additional permissive components listed by numpy (0BSD, MIT, Zlib, CC0) |
| soundfile | 0.14.0 | BSD-3-Clause |
| cffi | 2.1.1 | MIT-0 |
| pycparser | 3.12 | BSD-3-Clause |
| typing_extensions | 4.16.0 | PSF-2.0 (Python Software Foundation License, same family as the bundled Python license) |

## Build tools

| Name | Version | License |
|---|---|---|
| PyInstaller | 6.22.3 | GPL-2.0-or-later with a special exception: PyInstaller may be used to build and distribute programs, and the exception means the GPL does not apply to the resulting program just because it was built with PyInstaller. PyInstaller is a build tool only and is not imported by Loudbox at runtime. |
| pyinstaller-hooks-contrib | 2026.11 | Apache-2.0 |
| altgraph | 0.17.5 | MIT |
| pefile | 2024.8.26 | MIT |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pywin32-ctypes | 0.2.3 | BSD-3-Clause |
| setuptools | 84.2.1 | MIT |

## Tests

| Name | Version | License |
|---|---|---|
| pytest | 9.2.0 | MIT |
| iniconfig | 2.3.1 | MIT |
| pluggy | 1.7.0 | MIT |
| Pygments | 2.21.0 | BSD-2-Clause |
| colorama | 0.4.6 | BSD-3-Clause |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
