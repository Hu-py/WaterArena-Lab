#!/usr/bin/env bash
set -euo pipefail
curl --fail --location --retry 3 -o /tmp/airGR_1.7.6.tar.gz https://cran.r-project.org/src/contrib/Archive/airGR/airGR_1.7.6.tar.gz
echo '0af32c697d5f7830f41fdd4cf188fc2ca0132dc97d414c4a1707ea54cc1daa4f  /tmp/airGR_1.7.6.tar.gz' | sha256sum -c -
R CMD INSTALL /tmp/airGR_1.7.6.tar.gz
