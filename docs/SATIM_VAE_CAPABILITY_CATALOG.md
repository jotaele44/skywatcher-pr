# SATIM Visual Analysis Engine capability catalog

<!-- Generated from configs/visual_reasoning/satim_vae_capability_catalog_v0_1.json by skywatcher.satim.capabilities.render_markdown. Edit the JSON, then regenerate. -->

Every visual element the SATIM Visual Analysis Engine (VAE) should identify and process in aerial, satellite and map-app screenshot imagery of Puerto Rico. Listing an element is a requirement, not a claim that it is implemented: each entry's status says what exists today.

Authority: `docs/architecture/VISUAL_REASONING_CANONICAL_SPEC_v0_2.md`. Schema: `schemas/satim_vae_capability_catalog_v0_1.schema.json`.

## Global guardrails

- Every output is a candidate in image-pixel geometry until promoted by its own evidence ladder.
- Mask screen UI and adjudicate imagery artifacts before classifying ground features.
- Every element names its mandatory negative controls; an unevaluated alternative leaves the result unresolved.
- Missing evidence is not negative evidence; evidentiary ties stay unresolved.
- Inferred, generated, inpainted or super-resolved pixels are never observed evidence.
- Output-affecting thresholds come from the parameter registry or a stamped method version, never hidden literals.

## Status

| Status | Elements | Meaning |
|---|---:|---|
| `PIXEL_DETECTOR_PROVISIONAL` | 17 | Reads pixels and emits this element today; thresholds are uncalibrated or provisional. |
| `SCORING_ENGINE_ONLY` | 43 | Scores signals for this element supplied upstream (by a person or another detector); no pixel detector yet. |
| `UPSTREAM_EXTRACTION` | 6 | Pixel extraction exists in another grouping (RLSM screen mining or FPIM track extraction); SATIM consumes it as a mask or input. |
| `DECLARED_IN_SPEC` | 33 | Named with rules in the canonical visual-reasoning spec; no implementation yet. |
| `PROPOSED` | 63 | Added by this catalog; no specification or implementation yet. |
| **Total** | **162** | |

| Priority | Elements | Meaning |
|---|---:|---|
| P0 | 28 | Foundation: needed to avoid false positives everywhere else, or already implemented. |
| P1 | 64 | High value for Puerto Rico scenes and federation consumers. |
| P2 | 62 | Useful scene context. |
| P3 | 8 | Specialised or rare. |

## Source and frame (`SOURCE_FRAME`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-SRC-001 | **Source custody and frame integrity** — Byte hash, dimensions, format, colour mode and metadata of every analysed frame. | `PIXEL_DETECTOR_PROVISIONAL` | P0 | SCENE | re-encoded copy treated as an independent source | authenticity of the scene content | `src/skywatcher/satim/paths/tracer.py`; `src/skywatcher/satim/landscape/extractor.py` |
| VAE-SRC-002 | **Screenshot vs native imagery discrimination** — Whether a frame is a device screenshot of a map app or a native raster/ortho tile. | `PROPOSED` | P0 | SCENE | native tile with burned-in attribution | which provider produced the underlying imagery | — |
| VAE-SRC-003 | **Image quality and zoom state** — Sharpness, noise and effective zoom of the ground imagery relative to the features sought. | `DECLARED_IN_SPEC` | P0 | SCENE | smooth natural surfaces (water, turf) mistaken for blur | more zoom means more information; absence below resolution means real absence | — |
| VAE-SRC-004 | **Ground sample distance estimate** — Metres per pixel, from a scale bar, known-size objects or registration. | `PROPOSED` | P1 | SCENE | perspective/oblique views with varying scale | survey-grade measurement | — |
| VAE-SRC-005 | **View geometry (nadir vs oblique)** — Whether the frame is near-nadir or tilted/3-D rendered, which changes every geometric test. | `PROPOSED` | P1 | SCENE | relief displacement in true nadir ortho | — | — |

## Screen UI and overlays (`SCREEN_UI`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-UI-001 | **App chrome and status bar** (RLSM) — Device status bar, app header, logos and buttons overlaid on the map. | `UPSTREAM_EXTRACTION` | P0 | POLYGON | bright roofs or roads at frame edges | ground content | `fr24/ui_segmenter.py` |
| VAE-UI-002 | **Map attribution and watermark** (RLSM) — Provider logos and legal text (for example the Apple Maps mark) drawn over imagery. | `PROPOSED` | P0 | POLYGON | white roofs, boats or road markings | imagery acquisition date or provider | — |
| VAE-UI-003 | **Playback timeline and control panel** (RLSM) — Flight-playback scrubber, date/time panel and close controls in tracker screenshots. | `UPSTREAM_EXTRACTION` | P0 | POLYGON | large flat roofs or parking lots | imagery acquisition time | `fr24/ui_segmenter.py`; `fr24/region_ocr.py` |
| VAE-UI-004 | **Map text labels and place names** (RLSM) — Rendered street names, place names and POI labels, read by OCR. | `UPSTREAM_EXTRACTION` | P0 | POINT | painted ground text or signage in imagery | exact location from the name alone; that the named place is the imaged feature | `fr24/rlsm_ocr.py`; `fr24/region_ocr.py` |
| VAE-UI-005 | **Aircraft icons and markers** (RLSM) — Rendered aircraft symbols and selected-aircraft markers in tracker screenshots. | `UPSTREAM_EXTRACTION` | P0 | POINT | real aircraft on the ground in imagery | aircraft identity without the tracker data; physical aircraft presence in the imagery | `fr24/rlsm_aircraft_markers.py`; `fr24/rlsm_icons.py` |
| VAE-UI-006 | **Rendered flight-track lines** (FPIM) — Coloured track polylines drawn by the tracker over the map. | `UPSTREAM_EXTRACTION` | P0 | LINE | painted road markings; dirt tracks of similar hue | a ground feature; flight behaviour (FPIM owns that) | `fr24/track_vectorizer.py`; `fr24/route_extractor.py` |
| VAE-UI-007 | **POI pins and map icons** (RLSM) — Rendered POI pins, airport/heliport symbols and other map-layer icons. | `UPSTREAM_EXTRACTION` | P1 | POINT | roof equipment, vehicles | that the POI is the imaged feature | `fr24/rlsm_standalone_icons.py` |
| VAE-UI-008 | **Vector map overlay vs imagery** (RLSM) — Cartographic road lines, boundaries and fills drawn over or instead of imagery. | `PROPOSED` | P1 | LINE | real paved roads in imagery | that a drawn road exists on the ground at imagery time | — |
| VAE-UI-009 | **Scale bar and north indicator** (RLSM) — Map scale bar and compass/north arrow, used for GSD and orientation. | `PROPOSED` | P2 | POINT | straight roads or fences | — | — |

## Imagery artifacts (`IMAGERY_ARTIFACT`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-ART-001 | **Tile and mosaic seam** — Abrupt straight or irregular boundary where adjacent tiles or mosaic sources meet. | `SCORING_ENGINE_ONLY` | P0 | LINE | field boundaries; roads; fence lines | manipulation or concealment; a real-world boundary or object | `satim_tile_seam_classifier.py`; `satim_artifact_filter.py` |
| VAE-ART-002 | **Radiometric balancing mismatch** — Colour or brightness shift between image regions from balancing, not the ground. | `SCORING_ENGINE_ONLY` | P0 | POLYGON | real land-cover change; cloud shadow | manipulation or concealment; a real-world boundary or object | `satim_artifact_filter.py` |
| VAE-ART-003 | **Localized directional smear** — Streaking that stretches texture in one direction over a local area. | `DECLARED_IN_SPEC` | P1 | POLYGON | plough furrows; crop rows; wind-blown water | manipulation or concealment; a real-world boundary or object | — |
| VAE-ART-004 | **Motion blur and scan-line distortion** — Blur or banding from sensor or platform motion. | `DECLARED_IN_SPEC` | P1 | POLYGON | agricultural rows; wave trains | manipulation or concealment; a real-world boundary or object | — |
| VAE-ART-005 | **Resampling and interpolation artifact** — Staircasing, ringing or softness from resampling and upscaling. | `DECLARED_IN_SPEC` | P1 | POLYGON | genuinely smooth surfaces | manipulation or concealment; a real-world boundary or object | — |
| VAE-ART-006 | **Compression, ringing and blocking** — JPEG/WebP 8x8 or 16x16 blocks and halos around edges. | `DECLARED_IN_SPEC` | P0 | POLYGON | tiled roofs; solar arrays; parking grids | manipulation or concealment; a real-world boundary or object | — |
| VAE-ART-007 | **Orthorectification and relief displacement** — Warping of terrain or structures from imperfect orthorectification. | `DECLARED_IN_SPEC` | P1 | POLYGON | genuinely curved roads | manipulation or concealment; a real-world boundary or object | — |
| VAE-ART-008 | **Parallax and tall-object lean** — Tall objects leaning away from nadir, offsetting tops from bases. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | shadows; sloped roofs | manipulation or concealment; a real-world boundary or object | `satim_artifact_filter.py` |
| VAE-ART-009 | **Cloud, haze, shadow and atmospheric masking** — Cloud, haze or cloud shadow obscuring the ground. | `DECLARED_IN_SPEC` | P0 | POLYGON | bright roofs; smoke plumes; dark canopy | manipulation or concealment; a real-world boundary or object | — |
| VAE-ART-010 | **Temporal mismatch and seasonal discontinuity** — Adjacent regions captured at different dates or seasons. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | real land-cover boundary | manipulation or concealment; a real-world boundary or object | `satim_artifact_filter.py` |
| VAE-ART-011 | **Duplicate imagery and clone patch** — Repeated pixel blocks from mosaicking errors or cloning. | `DECLARED_IN_SPEC` | P1 | POLYGON | planted orchards; repeated buildings | manipulation or concealment; a real-world boundary or object | — |
| VAE-ART-012 | **Missing-data fill or synthetic reconstruction** — No-data fill, inpainting, AI generation or super-resolution in place of observation. | `DECLARED_IN_SPEC` | P0 | POLYGON | calm water; new pavement | manipulation or concealment; a real-world boundary or object | — |
| VAE-ART-013 | **Sun glint and specular highlight** — Mirror reflection of the sun off water, glass or metal roofs that saturates pixels. | `PROPOSED` | P2 | POLYGON | white roofs; breaking surf; salt flats | fire, lights or activity | — |
| VAE-ART-014 | **Digital artifact vs physical object adjudication** — Terminal decision on whether a visible anomaly is a pixel artifact or a real object. | `SCORING_ENGINE_ONLY` | P0 | POLYGON | real objects aligned with a seam | real-world object identity | `satim_artifact_filter.py`; `src/skywatcher/satim/artifacts/engine.py` |

## Illumination and shadow (`ILLUMINATION`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-ILL-001 | **Cast shadow** — Shadow cast by a discrete object (tree, building, tower) onto the ground. | `DECLARED_IN_SPEC` | P0 | POLYGON | dark water; asphalt; burn scar; dark roofs | water; an opening or void | — |
| VAE-ILL-002 | **Terrain shadow and hillshade** — Self-shading of slopes facing away from the sun; dominant in Puerto Rico's interior. | `PROPOSED` | P1 | POLYGON | dense dark forest; cloud shadow | land-cover change | — |
| VAE-ILL-003 | **Sun azimuth and elevation estimate** — Scene-level sun direction and height derived from consistent shadows. | `PROPOSED` | P1 | SCENE | mosaics mixing capture times | acquisition time without corroboration | — |
| VAE-ILL-004 | **Shadow-derived height estimate** — Relative or approximate height of an object from its shadow length. | `PROPOSED` | P2 | POINT | shadow falling on slopes or other objects | exact height | — |

## Vegetation and land cover (`VEGETATION_LANDCOVER`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-VEG-001 | **Scene land-cover fractions** — Fractions of vegetation, forest matrix, open surface, exposed soil and bright cover. | `PIXEL_DETECTOR_PROVISIONAL` | P0 | SCENE | UI overlays and artifacts counted as land cover | — | `src/skywatcher/satim/landscape/extractor.py` |
| VAE-VEG-002 | **Closed-canopy forest** — Continuous tree canopy with crown texture and no visible ground. | `PIXEL_DETECTOR_PROVISIONAL` | P0 | POLYGON | terrain shadow; dense shrub | — | `src/skywatcher/satim/landscape/extractor.py` |
| VAE-VEG-003 | **Secondary forest and scrub** — Regrowth and shrub cover with lower, finer canopy than mature forest. | `PROPOSED` | P1 | POLYGON | pasture with scattered trees; plantain groves | — | — |
| VAE-VEG-004 | **Palm crowns** — Radial crowns with frond-like structure, promoted through the palm ladder. | `DECLARED_IN_SPEC` | P1 | POINT | tree ferns; agave/yucca; star-shaped roof vents | palm species | — |
| VAE-VEG-005 | **Individual tree crowns** — Delineated single-tree crowns in open or semi-open settings. | `PROPOSED` | P2 | POLYGON | shrubs; dark roofs; water tanks | species | — |
| VAE-VEG-006 | **Bamboo stands** — Dense feathery clumps of bamboo, common along streams and road cuts in Puerto Rico. | `PROPOSED` | P2 | POLYGON | secondary scrub; vines over canopy | species | — |
| VAE-VEG-007 | **Pasture and grassland** — Open herbaceous cover, grazed or mown, often with scattered trees. | `PIXEL_DETECTOR_PROVISIONAL` | P0 | POLYGON | lawn; fallow field; natural sparse vegetation | — | `src/skywatcher/satim/landscape/classifier.py` |
| VAE-VEG-008 | **Maintained lawn and turf** — Mown grass around buildings, parks and sports fields. | `PROPOSED` | P2 | POLYGON | pasture; artificial turf | — | — |
| VAE-VEG-009 | **Natural sparse vegetation** — Thin natural cover on dry, rocky or coastal ground. | `PIXEL_DETECTOR_PROVISIONAL` | P1 | POLYGON | degraded pasture; construction grading | — | `src/skywatcher/satim/landscape/classifier.py` |
| VAE-VEG-010 | **Mangrove** — Coastal and estuarine salt-tolerant forest at the water edge. | `PROPOSED` | P2 | POLYGON | riparian forest; coastal scrub | species; protected-area status | — |
| VAE-VEG-011 | **Wetland and marsh vegetation** — Herbaceous emergent vegetation in saturated or flooded ground. | `PROPOSED` | P2 | POLYGON | pasture after rain; rice-like cultivation | jurisdictional wetland | — |
| VAE-VEG-012 | **Hurricane blowdown** — Broken, defoliated or fallen canopy after a storm. | `PIXEL_DETECTOR_PROVISIONAL` | P1 | POLYGON | logging; seasonal leaf-off; burn scar | — | `src/skywatcher/satim/landscape/classifier.py` |
| VAE-VEG-013 | **Logging or vegetation clearing** — Recent removal of woody vegetation with debris or bare patches. | `PIXEL_DETECTOR_PROVISIONAL` | P1 | POLYGON | blowdown; landslide; agricultural clearing | — | `src/skywatcher/satim/landscape/classifier.py` |
| VAE-VEG-014 | **Burn scar** — Charred, darkened vegetation or soil after fire. | `PROPOSED` | P2 | POLYGON | cast shadow; dark wet soil; asphalt | cause of fire | — |
| VAE-VEG-015 | **Riparian vegetation corridor** — Vegetation strip following a watercourse. | `PROPOSED` | P2 | LINE | hedgerows; road-side vegetation | — | — |

## Agriculture (`AGRICULTURE`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-AGR-001 | **Agricultural mosaic** — A landscape of cultivated parcels, calibrated against twelve competing classes. | `PIXEL_DETECTOR_PROVISIONAL` | P0 | SCENE | the twelve landscape negative-control classes | crop identity; ownership or operator | `src/skywatcher/satim/landscape/classifier.py`; `src/skywatcher/satim/landscape/calibration.py` |
| VAE-AGR-002 | **Field segmentation** — Image-pixel polygons for individual cultivated fields. | `PIXEL_DETECTOR_PROVISIONAL` | P1 | POLYGON | tile seams; shadows across fields | cadastral parcel; crop | `src/skywatcher/satim/landscape/segmentation.py` |
| VAE-AGR-003 | **Crop rows and furrows** — Regular parallel lines of planting or tillage. | `PIXEL_DETECTOR_PROVISIONAL` | P1 | POLYGON | scan lines (A04); directional smear (A03); terraces | crop | `src/skywatcher/satim/landscape/extractor.py` |
| VAE-AGR-004 | **Plantain and banana groves** — Clustered broad-leaf plantings common in Puerto Rico's interior. | `PROPOSED` | P2 | POLYGON | palms; secondary scrub | crop species | — |
| VAE-AGR-005 | **Shade-grown or row tree crops** — Orchards, coffee under shade trees and other tree crops in rows or grids. | `PROPOSED` | P3 | POLYGON | natural forest; clone patches (A11) | crop species | — |
| VAE-AGR-006 | **Greenhouses and shade houses** — Plastic or mesh-covered growing structures. | `PROPOSED` | P2 | POLYGON | warehouses; solar arrays; tarps | what is grown | — |
| VAE-AGR-007 | **Livestock pens and corrals** — Fenced enclosures with trampled ground, troughs or shelters. | `PROPOSED` | P3 | POLYGON | construction yards; sports fields | animal species or count | — |
| VAE-AGR-008 | **Farm ponds and agricultural reservoirs** — Small excavated or dammed water bodies serving agriculture. | `SCORING_ENGINE_ONLY` | P2 | POLYGON | natural ponds; stormwater basins | — | `satim_water_feature.py` |
| VAE-AGR-009 | **Agricultural clearing** — Cleared ground prepared for or used by cultivation inside a forest matrix. | `SCORING_ENGINE_ONLY` | P2 | POLYGON | logging clearing; construction grading | — | `satim_patchwork.py` |

## Roads, tracks and linear features (`LINEAR_ACCESS`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-LIN-001 | **Dirt path / unpaved track** — Narrow soil track among vegetation, traced as a centerline with termini and junctions. | `PIXEL_DETECTOR_PROVISIONAL` | P0 | LINE | landslide or erosion scars; drainage; rendered track lines (VAE-UI-006) | legal road status; access rights; use frequency; purpose | `src/skywatcher/satim/paths/tracer.py`; `src/skywatcher/satim/paths/corridor.py` |
| VAE-LIN-002 | **Paved road** — Asphalt or concrete roadway with consistent width and edges. | `DECLARED_IN_SPEC` | P0 | LINE | rooftops; dry river beds; parking lots; UI vector roads (VAE-UI-008) | road name or number without independent geometry | — |
| VAE-LIN-003 | **Unpaved road (graded)** — Wider graded dirt or gravel road able to carry vehicles. | `PROPOSED` | P1 | LINE | dirt paths; firebreaks; drainage channels | vehicle use or frequency | — |
| VAE-LIN-004 | **Footpath and trail** — Very narrow foot trail, often intermittently visible under canopy. | `PROPOSED` | P2 | LINE | animal trails; erosion rills | who uses it | — |
| VAE-LIN-005 | **Switchback and hairpin** — Sharp reversal of a track or road climbing a slope. | `SCORING_ENGINE_ONLY` | P1 | POINT | road ends; loops | — | `satim_road_end.py` |
| VAE-LIN-006 | **Junction and intersection** — Node where two or more roads or tracks meet. | `PIXEL_DETECTOR_PROVISIONAL` | P0 | POINT | overpasses; crossings at different levels | — | `src/skywatcher/satim/paths/tracer.py` |
| VAE-LIN-007 | **Road end and turnaround** — Dead end, bulb loop, widened service pad or pull-off at the end of access. | `SCORING_ENGINE_ONLY` | P1 | POINT | occlusion by canopy (end not visible); image edge | purpose of the destination | `satim_road_end.py` |
| VAE-LIN-008 | **Driveway** — Short access connecting a building to a road. | `PROPOSED` | P2 | LINE | parking stalls; footpaths | — | — |
| VAE-LIN-009 | **Parking area** — Paved or unpaved area for parking, often with stall markings or vehicles. | `PROPOSED` | P2 | POLYGON | flat roofs; courts; staging pads | — | — |
| VAE-LIN-010 | **Utility easement corridor** — Maintained linear clearing for power, water or telecom lines. | `SCORING_ENGINE_ONLY` | P1 | LINE | firebreaks; roads; seams (A01) | — | `satim_linear_corridor.py`; `satim_patchwork.py` |
| VAE-LIN-011 | **Fence and boundary line** — Fence lines, hedgerows and field boundaries. | `SCORING_ENGINE_ONLY` | P2 | LINE | tile seams; shadows of wires | property or cadastral boundary | `satim_linear_corridor.py` |
| VAE-LIN-012 | **Unclassified linear clearing** — Linear break in vegetation whose type is not resolved. | `SCORING_ENGINE_ONLY` | P1 | LINE | seams; shadows | — | `satim_linear_corridor.py` |
| VAE-LIN-013 | **Bridge** — Structure carrying a road or track over water or a gap. | `PROPOSED` | P1 | LINE | culverts; dams; power lines | — | — |
| VAE-LIN-014 | **Culvert, ford and stream crossing** — Where a road or track crosses a watercourse at grade or through a pipe. | `PROPOSED` | P2 | POINT | bridges; portal-like features | — | — |
| VAE-LIN-015 | **Runway and airstrip** — Long straight paved or grass strip for aircraft, with markings when paved. | `PROPOSED` | P1 | POLYGON | highways; drag strips; long fields | current operational status | — |
| VAE-LIN-016 | **Helipad and landing zone** — Marked pad (H or circle) or cleared flat area suitable for helicopter landing. | `PROPOSED` | P1 | POINT | sports courts; roof equipment; water tanks | that it is used for landing; who uses it | — |
| VAE-LIN-017 | **Railway and rail remnant** — Rail lines or the graded beds of former rail lines (sugar-cane railways in PR). | `PROPOSED` | P3 | LINE | roads; utility corridors | — | — |
| VAE-LIN-018 | **Road and track network graph** — Connected graph of roads and tracks used by the scene locator. | `PROPOSED` | P1 | LINE | UI vector roads; track lines | — | — |

## Water and coast (`HYDROGRAPHY`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-HYD-001 | **Water surface (generic)** — Open water identified by texture and form, not tone alone. | `SCORING_ENGINE_ONLY` | P0 | POLYGON | tree shadow; dark canopy; asphalt; dark roofs; no-data fill | water quality, depth or legal status | `satim_water_feature.py` |
| VAE-HYD-002 | **River** — Large natural channel with banks and riparian context. | `DECLARED_IN_SPEC` | P0 | LINE | roads; shadow lines | water quality, depth or legal status | — |
| VAE-HYD-003 | **Stream** — Small natural channel, often hidden under canopy. | `DECLARED_IN_SPEC` | P1 | LINE | dirt paths; erosion gullies | water quality, depth or legal status | — |
| VAE-HYD-004 | **Canal and irrigation ditch** — Engineered straight or regular channel. | `DECLARED_IN_SPEC` | P2 | LINE | roads; fence lines | water quality, depth or legal status | — |
| VAE-HYD-005 | **Reservoir** — Dammed water body with a dam and drowned valley shape. | `DECLARED_IN_SPEC` | P1 | POLYGON | lakes; cloud shadow | water quality, depth or legal status | — |
| VAE-HYD-006 | **Lake** — Natural standing water body. | `DECLARED_IN_SPEC` | P2 | POLYGON | reservoirs; flooded areas | water quality, depth or legal status | — |
| VAE-HYD-007 | **Pond** — Small standing water body, natural or excavated. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | pools; shadows; tarps | water quality, depth or legal status | `satim_water_feature.py` |
| VAE-HYD-008 | **Lagoon** — Coastal water body partly separated from the sea. | `DECLARED_IN_SPEC` | P2 | POLYGON | bays; estuaries | water quality, depth or legal status | — |
| VAE-HYD-009 | **Estuarine and tidal water** — River mouth or tidal water mixing with the sea. | `DECLARED_IN_SPEC` | P2 | POLYGON | lagoons; sediment plumes offshore | water quality, depth or legal status | — |
| VAE-HYD-010 | **Wetland open water** — Open water patches within a wetland. | `DECLARED_IN_SPEC` | P2 | POLYGON | shadowed vegetation | water quality, depth or legal status | — |
| VAE-HYD-011 | **Flooded area** — Temporary water over normally dry ground. | `DECLARED_IN_SPEC` | P1 | POLYGON | permanent water; wet soil | water quality, depth or legal status | — |
| VAE-HYD-012 | **Retention and detention basin** — Engineered stormwater basin, wet or dry. | `SCORING_ENGINE_ONLY` | P2 | POLYGON | ponds; excavations | water quality, depth or legal status | `satim_water_feature.py` |
| VAE-HYD-013 | **Quarry or pit water** — Water ponded in an excavation or quarry floor. | `SCORING_ENGINE_ONLY` | P2 | POLYGON | natural ponds | water quality, depth or legal status | `satim_water_feature.py` |
| VAE-HYD-014 | **Dam, weir and spillway** — Water-retaining or overflow structure. | `SCORING_ENGINE_ONLY` | P1 | LINE | bridges; roads on embankments | water quality, depth or legal status | `satim_water_feature.py` |
| VAE-HYD-015 | **Drainage outlet and ditch** — Outfalls and drainage ditches. | `SCORING_ENGINE_ONLY` | P2 | POINT | shadows; dirt paths | water quality, depth or legal status | `satim_water_feature.py`; `satim_linear_corridor.py` |
| VAE-HYD-016 | **Shoreline and coastline** — Boundary between land and sea or a lake. | `PROPOSED` | P0 | LINE | cloud edges; seams | water quality, depth or legal status | — |
| VAE-HYD-017 | **Beach** — Sand or gravel strip at the shoreline. | `PROPOSED` | P1 | POLYGON | dunes; bright roofs; salt pans | water quality, depth or legal status | — |
| VAE-HYD-018 | **Reef and shallow benthic** — Coral, rock or seagrass visible through shallow water. | `PROPOSED` | P2 | POLYGON | cloud shadows on water; sediment plumes | water quality, depth or legal status | — |
| VAE-HYD-019 | **Surf zone and breaking waves** — White water of breaking waves. | `PROPOSED` | P2 | LINE | boat wakes; glint | water quality, depth or legal status | — |
| VAE-HYD-020 | **Sediment plume** — Turbid water discharging from rivers or disturbance. | `PROPOSED` | P2 | POLYGON | shallow sand bottom; algae | water quality, depth or legal status | — |
| VAE-HYD-021 | **Exposed river sediment** — Dry bars and beds of rivers at low flow. | `PIXEL_DETECTOR_PROVISIONAL` | P1 | POLYGON | roads; quarries | water quality, depth or legal status | `src/skywatcher/satim/landscape/classifier.py` |

## Terrain and landforms (`TERRAIN_LANDFORM`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-TER-001 | **Slope, ridge and valley form** — Terrain form inferred from shading, drainage and road geometry. | `PROPOSED` | P1 | RASTER | cast shadows; radiometric mismatch | elevation values without DEM registration | — |
| VAE-TER-002 | **Cliff and natural scarp** — Steep natural rock or soil face. | `PIXEL_DETECTOR_PROVISIONAL` | P1 | LINE | quarry highwalls; road cuts | elevation values without DEM registration | `src/skywatcher/satim/landscape/classifier.py` |
| VAE-TER-003 | **Landslide scar** — Bare slope failure with scarp and runout. | `PIXEL_DETECTOR_PROVISIONAL` | P0 | POLYGON | dirt paths; quarries; construction grading | elevation values without DEM registration | `src/skywatcher/satim/landscape/classifier.py` |
| VAE-TER-004 | **Karst landform (mogote, sinkhole)** — Haystack hills and closed depressions of Puerto Rico's karst belt. | `DECLARED_IN_SPEC` | P2 | POLYGON | ordinary hills; ponds | elevation values without DEM registration | — |
| VAE-TER-005 | **Erosion gully and rill** — Channels cut by runoff into bare or degraded slopes. | `PROPOSED` | P2 | LINE | dirt paths; streams | elevation values without DEM registration | — |
| VAE-TER-006 | **Rock outcrop** — Exposed bedrock surface. | `PROPOSED` | P2 | POLYGON | concrete; quarry floors | elevation values without DEM registration | — |
| VAE-TER-007 | **Agricultural terraces** — Stepped slope cultivation or retaining steps. | `SCORING_ENGINE_ONLY` | P3 | POLYGON | crop rows; road switchbacks | elevation values without DEM registration | `satim_cut_fill.py` |
| VAE-TER-008 | **Sand dune** — Wind-formed sand ridges near the coast. | `PROPOSED` | P3 | POLYGON | beaches; spoil piles | elevation values without DEM registration | — |

## Earthwork, extraction and disturbance (`EARTHWORK_DISTURBANCE`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-EXC-001 | **Excavation face** — Freshly cut wall of soil or rock. | `SCORING_ENGINE_ONLY` | P1 | LINE | natural scarps; shadows | depth from darkness or soil colour alone; purpose of the work | `satim_cut_fill.py` |
| VAE-EXC-002 | **Graded pad and construction pad** — Levelled bare platform prepared for building. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | parking lots; fields | depth from darkness or soil colour alone; purpose of the work | `satim_cut_fill.py`; `src/skywatcher/satim/landscape/classifier.py` |
| VAE-EXC-003 | **Spoil pile and stockpile** — Heaped excavated material or aggregate. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | haystacks; tree crowns | depth from darkness or soil colour alone; purpose of the work | `satim_cut_fill.py` |
| VAE-EXC-004 | **Borrow pit** — Excavation dug to obtain fill material. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | ponds; quarries | depth from darkness or soil colour alone; purpose of the work | `satim_cut_fill.py`; `src/skywatcher/satim/landscape/classifier.py` |
| VAE-EXC-005 | **Road cut** — Slope cut to make way for a road. | `SCORING_ENGINE_ONLY` | P1 | LINE | landslides; natural scarps | depth from darkness or soil colour alone; purpose of the work | `satim_cut_fill.py`; `src/skywatcher/satim/landscape/classifier.py` |
| VAE-EXC-006 | **Cut and fill slopes** — Paired engineered cut and embankment slopes. | `SCORING_ENGINE_ONLY` | P2 | POLYGON | natural terraces | depth from darkness or soil colour alone; purpose of the work | `satim_cut_fill.py` |
| VAE-EXC-007 | **Trench and utility trench** — Narrow linear excavation, often for pipes or cables. | `DECLARED_IN_SPEC` | P2 | LINE | dirt paths; ditches | depth from darkness or soil colour alone; purpose of the work | — |
| VAE-EXC-008 | **Foundation excavation** — Excavation for building foundations. | `DECLARED_IN_SPEC` | P2 | POLYGON | pools; basins | depth from darkness or soil colour alone; purpose of the work | — |
| VAE-EXC-009 | **Ditch and drainage excavation** — Dug drainage channels. | `SCORING_ENGINE_ONLY` | P2 | LINE | paths; canals | depth from darkness or soil colour alone; purpose of the work | `satim_cut_fill.py` |
| VAE-EXC-010 | **Demolition disturbance** — Rubble and cleared ground where structures were removed. | `DECLARED_IN_SPEC` | P2 | POLYGON | construction sites; landfills | depth from darkness or soil colour alone; purpose of the work | — |
| VAE-EXC-011 | **Landfill and dump** — Waste disposal area with cells, cover soil and debris. | `SCORING_ENGINE_ONLY` | P2 | POLYGON | quarries; construction sites | depth from darkness or soil colour alone; purpose of the work | `satim_cut_fill.py`; `satim_patchwork.py` |
| VAE-EXC-012 | **Quarry (pit, bench, highwall, haul road)** — Extractive site supported by convergent system evidence. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | natural scarp; landslide; road cut; karst exposure; erosion; construction grading | legal mine/operator identity; depth from darkness or soil colour alone | `satim_cut_fill.py`; `satim_patchwork.py` |
| VAE-EXC-013 | **Unclassified earthwork** — Ground disturbance whose type is unresolved. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | natural bare ground | depth from darkness or soil colour alone; purpose of the work | `satim_cut_fill.py` |
| VAE-EXC-014 | **Abandoned building pad** — Old slab or pad with no current structure. | `PIXEL_DETECTOR_PROVISIONAL` | P2 | POLYGON | courts; parking | depth from darkness or soil colour alone; purpose of the work | `src/skywatcher/satim/landscape/classifier.py` |

## Buildings and built structures (`BUILT_STRUCTURE`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-BLD-001 | **Building footprint** — Outline of a roofed structure. | `DECLARED_IN_SPEC` | P0 | POLYGON | slabs; pools; tarps; parking | occupancy, ownership or use; facility purpose | — |
| VAE-BLD-002 | **Roof material and type** — Flat concrete, metal (zinc), tile or membrane roof, and roof form. | `PROPOSED` | P1 | POLYGON | pavement; solar panels | occupancy, ownership or use; facility purpose | — |
| VAE-BLD-003 | **Blue tarp and temporary roof** — Emergency tarps over damaged roofs (common after hurricanes). | `PROPOSED` | P1 | POLYGON | pools; blue-painted roofs | occupancy, ownership or use; facility purpose | — |
| VAE-BLD-004 | **Building under construction** — Incomplete structure with formwork, rebar or open floors. | `PROPOSED` | P2 | POLYGON | ruins; demolition | occupancy, ownership or use; facility purpose | — |
| VAE-BLD-005 | **Ruin and abandoned structure** — Roofless, collapsed or overgrown building. | `PROPOSED` | P2 | POLYGON | construction; courtyards | occupancy, ownership or use; facility purpose | — |
| VAE-BLD-006 | **Shed and outbuilding** — Small accessory structure. | `PROPOSED` | P2 | POLYGON | vehicles; containers; water tanks | occupancy, ownership or use; facility purpose | — |
| VAE-BLD-007 | **Rooftop water tank and cistern** — Cylindrical or rectangular water storage on or near buildings. | `SCORING_ENGINE_ONLY` | P2 | POINT | satellite dishes; AC units; tree crowns | occupancy, ownership or use; facility purpose | `src/skywatcher/satim/scene_sweep/checks.py` |
| VAE-BLD-008 | **Swimming pool** — Built pool with bright blue or green water. | `SCORING_ENGINE_ONLY` | P2 | POLYGON | ponds; tarps; blue roofs | occupancy, ownership or use; facility purpose | `src/skywatcher/satim/scene_sweep/checks.py` |
| VAE-BLD-009 | **Wall and perimeter fence** — Solid walls or security fencing around a compound. | `PROPOSED` | P2 | LINE | field boundaries; seams | occupancy, ownership or use; facility purpose | — |
| VAE-BLD-010 | **Compound and enclosed lot** — Walled or fenced group of structures sharing access. | `SCORING_ENGINE_ONLY` | P2 | POLYGON | farms; neighbourhoods | occupancy, ownership or use; facility purpose | `satim_patchwork.py` |
| VAE-BLD-011 | **Sports field and court** — Marked play surfaces (fields, courts, tracks). | `PROPOSED` | P2 | POLYGON | lawns; helipads; parking | occupancy, ownership or use; facility purpose | — |
| VAE-BLD-012 | **Cemetery** — Grid of small grave structures and paths. | `PROPOSED` | P3 | POLYGON | parking lots; clone patches (A11) | occupancy, ownership or use; facility purpose | — |
| VAE-BLD-013 | **Public and municipal edge use** — Parks, recreation and municipal service edges next to managed land. | `SCORING_ENGINE_ONLY` | P3 | POLYGON | private compounds | occupancy, ownership or use; facility purpose | `satim_patchwork.py` |

## Infrastructure (`INFRASTRUCTURE`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-INF-001 | **Rooftop solar panels** — PV modules on roofs. | `PROPOSED` | P2 | POLYGON | skylights; dark roofs | operator, owner or operational status; facility purpose | — |
| VAE-INF-002 | **Ground-mounted solar array** — Field of PV panel rows. | `PIXEL_DETECTOR_PROVISIONAL` | P1 | POLYGON | greenhouses; crop rows; parking | operator, owner or operational status; facility purpose | `src/skywatcher/satim/landscape/classifier.py` |
| VAE-INF-003 | **Power line and transmission tower** — Pylons and conductors, often with a cleared easement. | `PROPOSED` | P1 | LINE | roads; fences; tile seams | operator, owner or operational status; facility purpose | — |
| VAE-INF-004 | **Electrical substation** — Fenced yard of transformers and switchgear. | `PROPOSED` | P2 | POLYGON | industrial yards; parking | operator, owner or operational status; facility purpose | — |
| VAE-INF-005 | **Wind turbine** — Tower with three-blade rotor. | `PROPOSED` | P3 | POINT | telecom towers; light poles | operator, owner or operational status; facility purpose | — |
| VAE-INF-006 | **Telecommunication tower and mast** — Lattice or monopole communications tower. | `PROPOSED` | P1 | POINT | power pylons; trees | operator, owner or operational status; facility purpose | — |
| VAE-INF-007 | **Fuel and storage tank farm** — Cylindrical tanks with containment berms. | `SCORING_ENGINE_ONLY` | P2 | POLYGON | water tanks; silos | operator, owner or operational status; facility purpose | `src/skywatcher/satim/scene_sweep/checks.py` |
| VAE-INF-008 | **Water and wastewater treatment plant** — Clarifiers, aeration basins and process tanks. | `PROPOSED` | P2 | POLYGON | pools; tank farms | operator, owner or operational status; facility purpose | — |
| VAE-INF-009 | **Water storage tank (municipal)** — Large ground or elevated water tank. | `SCORING_ENGINE_ONLY` | P2 | POINT | fuel tanks; silos | operator, owner or operational status; facility purpose | `src/skywatcher/satim/scene_sweep/checks.py` |
| VAE-INF-010 | **Industrial facility and warehouse** — Large-span roofs, yards and loading areas. | `PROPOSED` | P2 | POLYGON | malls; greenhouses | operator, owner or operational status; facility purpose | — |
| VAE-INF-011 | **Port, pier and marina** — Docks, piers, breakwaters and berthed vessels. | `PROPOSED` | P2 | POLYGON | bridges; natural spits | operator, owner or operational status; facility purpose | — |
| VAE-INF-012 | **Retaining wall and slope protection** — Engineered walls, gabions or shotcrete holding slopes. | `PROPOSED` | P2 | LINE | cliffs; fences | operator, owner or operational status; facility purpose | — |
| VAE-INF-013 | **Infrastructure hierarchy assignment** — Assigns a feature to transport, water, energy, industrial, communications, extractive, civil works or buildings, then subtype only with subtype evidence. | `DECLARED_IN_SPEC` | P1 | POLYGON | forced subtype without evidence | operator, owner or operational status; facility purpose | — |

## Discrete objects (`DISCRETE_OBJECT`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-OBJ-001 | **Vehicle (generic)** — Car, truck or bus as a generic object class. | `PROPOSED` | P2 | POINT | roof equipment; containers | make, model, registration or identity; occupants or ownership | — |
| VAE-OBJ-002 | **Heavy equipment** — Excavators, graders, trucks and cranes at work sites. | `PROPOSED` | P2 | POINT | vehicles; containers | make, model, registration or identity; occupants or ownership | — |
| VAE-OBJ-003 | **Shipping container and trailer** — Standard containers and box trailers. | `PROPOSED` | P2 | POINT | sheds; trucks | make, model, registration or identity; occupants or ownership | — |
| VAE-OBJ-004 | **Boat and vessel** — Vessels on water or on trailers. | `PROPOSED` | P2 | POINT | rocks; surf; glint | make, model, registration or identity; occupants or ownership | — |
| VAE-OBJ-005 | **Aircraft on the ground** — Parked fixed-wing aircraft or helicopters in the imagery itself. | `PROPOSED` | P1 | POINT | rendered aircraft icons (VAE-UI-005); vehicles | make, model, registration or identity; occupants or ownership | — |

## Portal-like surface features (`PORTAL_LIKE`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-PRT-001 | **Portal-like visible feature** — Visible opening-like morphology on a slope or structure, bounded to surface appearance. | `DECLARED_IN_SPEC` | P2 | POINT | tree shadow; canopy gap; culvert; bridge shadow; rock overhang; digital artifact | underground facility; purpose or use | — |

## Change and multiscale (`TEMPORAL_MULTISCALE`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-TMP-001 | **New feature** — Feature present in a later epoch and absent in an earlier one. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | radiometric mismatch (A02); seasonal phenology; misregistration; different zoom | who made the change or why | `satim_temporal_change.py` |
| VAE-TMP-002 | **Removed feature** — Feature present earlier and absent later. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | radiometric mismatch (A02); seasonal phenology; misregistration; different zoom | who made the change or why | `satim_temporal_change.py` |
| VAE-TMP-003 | **Expansion and contraction** — Change in a feature's extent between epochs. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | radiometric mismatch (A02); seasonal phenology; misregistration; different zoom | who made the change or why | `satim_temporal_change.py` |
| VAE-TMP-004 | **Shape change** — Change in a feature's outline between epochs. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | radiometric mismatch (A02); seasonal phenology; misregistration; different zoom | who made the change or why | `satim_temporal_change.py` |
| VAE-TMP-005 | **Surface cover change** — Change in vegetation or surface material between epochs. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | radiometric mismatch (A02); seasonal phenology; misregistration; different zoom | who made the change or why | `satim_temporal_change.py` |
| VAE-TMP-006 | **Water extent change** — Change in open-water extent between epochs. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | radiometric mismatch (A02); seasonal phenology; misregistration; different zoom | who made the change or why | `satim_temporal_change.py` |
| VAE-TMP-007 | **Access change** — New, extended or abandoned roads and tracks between epochs. | `SCORING_ENGINE_ONLY` | P1 | POLYGON | radiometric mismatch (A02); seasonal phenology; misregistration; different zoom | who made the change or why | `satim_temporal_change.py` |
| VAE-TMP-008 | **Multiscale persistence** — Whether a feature persists across zoom levels of the same place. | `DECLARED_IN_SPEC` | P1 | POLYGON | below-resolution disappearance treated as absence | absence when below resolution | — |

## Scene relations and location (`SCENE_RELATION_LOCATION`)

| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |
|---|---|---|---|---|---|---|---|
| VAE-REL-001 | **Scene relationship graph** — Typed spatial relations between detected features (adjacent, connects, contains, crosses). | `SCORING_ENGINE_ONLY` | P1 | SCENE | relations to artifact regions | exact location without control points; identity from proximity | `src/skywatcher/satim/scene_sweep/relations.py` |
| VAE-REL-002 | **Landmark detection** — Distinctive, stable features usable for localization. | `DECLARED_IN_SPEC` | P1 | SCENE | artifact-classified regions | exact location without control points; identity from proximity | — |
| VAE-REL-003 | **Scene locator** — Constraint-solving location of the scene from text, roads, water, terrain, buildings and landmarks. | `DECLARED_IN_SPEC` | P1 | SCENE | text-only, POI-only, nearest-only matches | exact location without control points; identity from proximity | — |
| VAE-REL-004 | **Image-to-reference registration** — Control points and transform from image pixels to ground coordinates, with error radius. | `DECLARED_IN_SPEC` | P1 | SCENE | control points on artifacts or moving objects | exact location without control points; identity from proximity | — |
| VAE-REL-005 | **External identity binding boundary** — Gate where visual candidates may be bound to external records; never inside SATIM. | `DECLARED_IN_SPEC` | P2 | SCENE | name or proximity similarity | exact location without control points; identity from proximity | — |

## Out of scope

The VAE must not identify or output the following, whatever the imagery shows.

| Element | Reason |
|---|---|
| Individual people, faces or body features | Identifying or tracking individuals from imagery is outside SATIM and the federation's analytical ontology. |
| Licence plates, aircraft registrations or vessel names read from imagery | Identity binding happens only at the external binding boundary (VAE-REL-005), never from SATIM pixels. |
| Mission, purpose, intent or wrongdoing | Forbidden outputs of the visual-reasoning surface (frozen ontology v2.0). |
| Underground facilities | A portal-like visible feature never establishes one (spec v0.2). |
| Ownership, legal parcel, legal road or mine status | Visual geometry is not cadastral or legal identity. |
| Species-level plant identification | Morphology classes only; species remain unresolved without separate evidence. |
| Flight behaviour, route gaps and trajectories | Owned by FPIM; correlation with SATIM by CORRIM. |
| Expansion of the dual-use function channel | The separately governed v2.1 DUAL_USE_FUNCTION_CANDIDATE channel is not expanded by this catalog. |

Each element's required evidence, terminal states, dependencies and crosswalk to existing
SATIM classes are in the JSON catalog.
