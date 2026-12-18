# World landmass for the usage map

`land-110m.geojson` is the 1:110m world landmass derived from the
world-atlas TopoJSON (`land-110m.json`, itself built from Natural Earth
data — public domain, https://www.naturalearthdata.com). It is committed
as plain GeoJSON so the dashboard usage map can draw the whole world
without depending on any external tile service.

Country centroids used for the usage markers live in
`dashboard/country_coords.py` (generated from the datasets/geo-countries
Natural Earth file, also public domain).
