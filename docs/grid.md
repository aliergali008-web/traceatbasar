# Synthetic grid

Run `trace grid build --event ESYN` from a configured project root containing
`examples/synthetic_grid.yaml`. The command writes a content-addressed grid.json
under the configured derived directory. The document includes the SHA-256 of the
input YAML bytes and each grid's affine coefficients, dimensions and footprint.

Coordinates are metres in EPSG:32642. Input bounds are west, south, east, north.
Bounds expand outward to multiples of 60 m so four 30 m pixels tile each 60 m
pixel. The northern and western exterior edges belong to the first row and
column. The eastern and southern exterior edges fall outside the grid. Affine
coefficients map column and row corner coordinates to projected x and y. Pixel
centres use offsets of one half in each direction. Area equals the pixel count
times squared resolution (square metres in the projected plane).

The synthetic tests exercise longitude-first geographic conversion, centre and
corner registration, nearest-neighbour labels, bilinear continuous values,
nodata propagation and a projected polygon mask with centre inclusion.
