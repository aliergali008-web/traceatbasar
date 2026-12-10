# TRACE ATBASAR · An offline atlas of a river town in Kazakhstan

A river gauge tells you how high the water was at one point. How far did it spread across town? In Atbasar, answering that second question requires evidence about the ground, embankments and where water could flow. TRACE puts those questions on one map that an engineer and a resident can read together.

**Try it in a minute.** Find Atbasar‑1 railway station on the satellite image. Follow the west–east line A–Б across the valley. In the offline atlas, move the profile slider to 3.00 km from A (310.6 m), then to 7.44 km (273.7 m). That is a 36.9 m drop in the mapped surface. The dot marks the same location on the map and the elevation profile. The vertical dimension in the 3D view is exaggerated tenfold. [Download the working atlas (ZIP, Russian controls)](atlas-offline.zip?raw=true) · [Watch the 36-second demo](pokaz-atbasar.mp4?raw=true)

![A July 2022 Sentinel-2 image draped over the Atbasar valley. The cross section is marked on the terrain and plotted on the right.](atbasar-satellite-3d.jpg)

## What the team built

- **A reproducible link between pixels and metres.** The viewer aligns a Sentinel‑2 image captured on 24 July 2022 with a 120 m display grid sampled from Copernicus DEM. The railway and streets come from OpenStreetMap. JavaScript draws the plan and 3D views from the same data. The packaged HTML includes its inputs and runs offline. [Terrain preparation](../scripts/prepare_atbasar_terrain.py) · [Viewer](terrain-view.js) · [Packing and regression tests](../tests/test_terrain_preview.py)
- **A check on what a number means.** At gauge 11433, the Kazhydromet yearbook reports a daily mean of 886 cm on 17 April 2017 and an observed annual maximum of 912 cm on the same date. Their 26 cm difference compares two statistics. The gauge zero for that year was 270.48 m in the Baltic height system. A surveyed local tie would be needed to compare those elevations with terrain in EGM2008. [Source table reference and conversions](method.md) · [Yearbook parser](../src/trace_atbasar/yearbook_2017.py)
- **A small hydraulic verification suite.** Four artificial cases exercise SFINCS, including rising water at a boundary and overtopping a crest. They check numerical behaviour under known conditions. A reconstruction of the historical flood extent in Atbasar and its independent satellite validation are still pending. [Tests and tolerances](solver.md) · [Data readiness](../configs/g1.yaml)

## Team contributions

The student technical lead led development of the offline atlas and helped request gauge data from Kazhydromet. A teammate helped obtain local source documents. AI tools assisted with writing code, running checks and drafting presentation materials. One decision by the technical lead can be seen across two releases: after finding the town hard to recognize in the first 3D view, the lead requested a clearer presentation. The current version keeps the station, streets, river and cross section visible as the view rotates. [Earlier terrain view](https://github.com/aliergali008-web/traceatbasar/blob/v0.4.0/docs/atbasar-terrain.stl) · [Revised view with landmarks](atbasar-satellite-3d.jpg)

## What would make this useful locally?

Kazakhstan already uses Tasqyn for flood modelling, including on this river. TRACE asks a narrower research question: with the same river levels and inflows, do documented changes to local terrain and structures improve agreement with an independently observed flood extent? [Government account of Tasqyn on the Zhabay](https://primeminister.kz/ru/news/remont-gidrosooruzheniy-tsifrovye-tekhnologii-i-novye-damby-v-kazakhstane-prinyat-kompleks-mer-po-zashchite-ot-pavodkov-29932) · [Published basin-scale modelling study](https://doi.org/10.3390/hydrology12020035)

A district engineer could use the atlas to identify one embankment, find its dated survey and check whether its crest and the gauge share a usable height reference. Local adoption and demand remain open questions. A first evaluation can be small: give a new viewer the map, ask them to find the station and explain the height at point 2, then ask which drawing they would need to investigate a real flood. Record where they hesitate, revise the explanation, and try it with a new viewer. [Meeting materials in Russian](pokaz.md) · [Data sources and permissions](terrain.md)
