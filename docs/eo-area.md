# T-EO-03 synthetic overlap verification

Run `trace grid verify-aggregation` to exercise an in-memory 20 m fixture on a
30 m grid. No observation imagery enters the calculation. The Python API
`aggregate_20_to_30(source, west, north, target, domain_bounds=None)` accepts
north-up square source cells with an upper-left corner in EPSG:32642 metres.
The optional rectangular domain uses west, south, east, north bounds in the
same frame. Each class receives its actual intersection area in square metres.
Area outside the domain and area inside the domain without source coverage
are counted separately. Together the seven area arrays partition every target
cell's 900 m².

## Proposed denominator and registration protocol

For review before operational use, the valid fraction is (dry + flood) / 900.
Permanent water, unknown, and nodata contribute zero valid area. The wet
fraction is flood / (dry + flood), undefined when valid area is zero. Observed
permanent water remains a separate area class. Entirely permanent-water cells
retain that label. Entirely missing cells (nodata, uncovered or outside) receive
nodata. Other cells below 0.8 valid coverage receive unknown. At or above 0.8
coverage the wet fraction thresholds are inclusive: at least 0.8 yields flood,
at most 0.2 yields dry, and intermediate values yield unknown.

The synthetic fixture assumes exact registration. For operational review,
record independently estimated horizontal registration error and its source
before scoring. Recompute with the source footprint shifted through the agreed
error bounds and report cells whose labels change, alongside the nominal
results. Shift magnitudes and treatment of unstable cells require approval
before interpreting historical comparisons.
