# Public upstream dependencies

Native tools are downloaded at experiment time. Consult their own licenses and citation instructions; this repository does not relicense them.

| Tool | Version / source |
|---|---|
| EPA SWMM / PySWMM | [PySWMM](https://github.com/pyswmm/pyswmm) 2.1.0; swmm-toolkit 0.16.1 |
| EPANET / WNTR | [WNTR](https://github.com/USEPA/WNTR) 1.3.2, EPANET 2.2 |
| MORL4Water | [upstream](https://github.com/osikazuzanna/morl4water/tree/52945040e99ef6e4eb284ce43e0a99eb8580b819), pinned source commit |
| EF5 | [upstream](https://github.com/HyDROSLab/EF5/tree/d71621b948c9e13c4d74c4cd69e11bdf6c09c50a), pinned source commit |
| airGR | [CRAN](https://cran.r-project.org/package=airGR) 1.7.6, archive SHA256 pinned in install script |
| BSM2 Python | [PyPI](https://pypi.org/project/bsm2-python/0.0.16/) 0.0.16, wheel SHA256 pinned |
| DSSATTools | [PyPI](https://pypi.org/project/DSSATTools/2.1.6/) 2.1.6, wheel SHA256 pinned |

Transitive package versions may vary. Native execution is checked independently; do not assume bitwise equivalence across arbitrary operating systems or dependency versions. Bundled upstream soil/crop defaults are accessed through the installed dependency, not copied into this repository.
