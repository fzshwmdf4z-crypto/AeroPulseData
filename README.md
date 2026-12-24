# VektorDeckData

Hosts the processed data files the VektorDeck iOS app downloads. This repo is data hosting only; it contains no app code.

Each GitHub Actions workflow downloads an official FAA/NASA source, converts it with the script in `tools/`, and publishes the result as a release in **this** repo. The app fetches
`https://github.com/fzshwmdf4z-crypto/VektorDeckData/releases/download/<tag>/<file>`.

| Workflow | Script | Source | Release tag | Schedule |
|---|---|---|---|---|
| `nasr.yml` | `tools/nasr_build.py` | FAA NASR 28-day subscription (airports, frequencies) | `nasr-latest` | daily; rebuilds on a new cycle |
| `aero.yml` | `tools/aero_build.py`, `cifp_build.py` | FAA navaids, fixes, airspace, procedures, airways | `aero-latest` | daily; republishes on a new cycle |
| `dof.yml` | `tools/dof_build.py` | FAA Digital Obstacle File | `dof-latest` | weekly; FAA publishes every 56 days |
| `terrain.yml` | `tools/terrain_build.py` | NASA SRTM GL1, USGS 3DEP north of 60°N (the script covers the whole US, this release the Northeast) | `terrain-ne` | manual |
| `apd.yml` | `tools/apd_georef.py` | FAA d-TPP airport diagram PDFs + NASR runway ends | `apd-geo` | daily; rebuilds every 28-day cycle |
| `iap.yml` | `tools/iap_mins.py` | FAA d-TPP approach plate PDFs (minimums table) | `iap-mins` | daily; only changed plates are re-read |

Two more scripts have no workflow: `tools/taxi_build.py` (FAA Airport Mapping: runways, taxiways, aprons and more of about 230 airports) and `tools/tpp_index.py` (which d-TPP charts every airport has).

Changing a file layout here means the app's decoder must change too; keep them in step.
