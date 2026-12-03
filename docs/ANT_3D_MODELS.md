# 3D Ant Models & Showcase (`/test_3d/`)

Procedural stylized 3D models (`glTF 2.0` `.glb`) for all six ant classes and 216 map items of Ants (1998), paired with a zero-dependency WebGL2 comparison viewer and PBR 3D map demo served at `/test_3d/`.

## Ant classes and animations

The generator in [`tools/ant_models/`](../tools/ant_models/) builds all six playable unit classes on a shared articulated base rig (`base_ant.py`, `leg_rig.py`, `mesh_core.py`, `materials.py`, `textures.py`, `gltf_writer.py`):

| Class | Module | Signature gear | Animations |
|---|---|---|---|
| Worker | `ant_worker.py` | Bare expressive head, curved antennae, articulated mandibles | 13 clips (Blink, Idle, Attack, Hit, Walk, Harvest, CantGo, Enter, Hatch, BlownBack, BlownUp, Stunned, Drown) |
| Combat | `ant_combat.py` | Olive soldier helmet with star emblem, rifle, ammo bandolier | 13 clips |
| Thief | `ant_thief.py` | Wide-brimmed yellow hat, dark shades, red bandana, lasso whip | 15 clips (including IdleLookout and Steal) |
| Bomber | `ant_bomber.py` | Rounded helmet with yellow visor brow and `A` insignia, lit bomb | 15 clips (including PlantBomb and DefuseBomb) |
| Swimmer | `ant_swimmer.py` | Diving mask, snorkel with valve, swim flippers, spade | 17 clips (including Swim, Dive, Surface, Shovel, ShovelWater; Swimmer does not drown) |
| Fire | `ant_fire.py` | Yellow firefighter helmet with badge, magnifying glass, extinguisher | 15 clips (including StartFire and Extinguish) |

All 88 animation clips match the original 1998 sprite durations from `ants.chd` (decoded from `docs/chd_table4_animations.json`, or from `asset_catalog/catalog_data.js` where `docs/` is absent). Hidden effect props (stun stars, splashes, whip segments, fire sparks, foam) stay scaled to zero at rest so rest bounds remain grounded at `Y = 0`.

## Building locally

Requirements: Python 3 with `numpy` and `Pillow`.

```bash
# Build all six .glb models, manifest.json, and original 1998 sprite bundles
python3 -m tools.ant_models.build_all

# Build a single class into a custom directory
python3 -m tools.ant_models.build_all --only worker --out /tmp/ant_models_out

# Render a headless multi-angle PNG contact sheet
python3 -m tools.ant_models.build_all --render-preview /tmp/ants_sheet.png --team green
```

Generated `.glb`, `.json`, and `.png` files in `tools/ant_models/models/` are gitignored and never committed; the web Docker image builds them deterministically during image assembly.

To preview locally, build the assets (`build_all.py`, `map_items/build_items.py`, `export_demo_maps.py`), serve `tools/ant_models/` over HTTP (for example `python3 -m http.server 8765 -d tools/ant_models`), and open `compare.html`, `viewer.html`, `items.html`, or `demo.html`.

## Viewer and `/test_3d/` web route

The showcase runs entirely on client-side WebGL2 with no external CDN scripts or dependencies:

- **Compare 1998 (`/test_3d/`)**: default entry point (`compare.html`), showing all six 3D ant models side by side with authentic palette-shifted 1998 sprites across 22 actions, 8 compass directions, 4 team colors, and lighting presets.
- **3D Studio (`/test_3d/viewer.html`)**: turntable studio view with orbit/zoom, ortho/perspective toggle, silhouette view, auto-spin, blink trigger, custom team color picker, and direct `.glb` download.
- **Map Items (`/test_3d/items.html`)**: side-by-side 3D vs 1998 catalog of all 216 food, plant, toy, rock, power-up, bomb, and anthill models.
- **Map Demo (`/test_3d/demo.html`)**: 9 original and community maps rendered with upgraded 239-tile PBR terrain (bubbling mud, river pebbles, slate ledges, animated water), volumetric 3D bomb explosions, heist/bridge/morph vignettes, and power-up glow rings.

### Downloads (`.glb` and `.zip` bundles)

Every `/test_3d/` page exposes a top-right **Download .ZIP** menu with three deterministic bundles built by `tools/ant_models/package_models.py`:

- `models/ants_3d_models.zip`: all 6 ant units (`ants/<cls>.glb`), all 216 map items (`items/<id>.glb`), and `README.txt`.
- `models/ants_units_3d.zip`: all 6 ant units (`ants/<cls>.glb`) and `README.txt`.
- `models/ants_items_3d.zip`: all 216 map items (`items/<id>.glb`) and `README.txt`.

Individual `.glb` models can also be downloaded directly from each card in **Compare 1998** and **Map Items**, from the **Map Items** solo/inspector view, and from **3D Studio** (*Export & Files*).

### Routing, caching, and search engines

`docker/nginx.conf` serves `/test_3d/` from `/usr/share/nginx/html/test_3d/`:

- `/test_3d` and `/test_3d/compare.html` return `301` permanent redirects to `/test_3d/` preserving any query string (`/test_3d/compare.html` lives in `map $uri $ants_clean_address` so `index compare.html` never loops).
- Missing paths under `/test_3d/` return `404` with the site's `web/404.html` error page.
- All responses under `/test_3d/` carry `Cache-Control: no-cache, must-revalidate`, the site's standard security headers, and `X-Robots-Tag: noindex`. All four pages include `<meta name="robots" content="noindex">` and are excluded from `sitemap.xml` (`tests/scripts/test_web_seo.py`).

### Docker build stage

`Dockerfile` builds all 3D assets in its own stage (`ant-models-env` -> `ant-models`, pinned `debian:13-slim` with `python3`, `python3-numpy`, and `python3-pil`), leaving the Emscripten `emsdk-warm` and `builder` stages untouched. `package_models.py` writes the three deterministic `.zip` bundles into `test_3d/models/`, pre-compressed `.gz` copies of `.glb` and `.json` files are generated for `gzip_static on`, and `runner` copies `/src/test_3d/` with `COPY --from=ant-models`.

## Verification

- Unit tests: `python3 tests/scripts/test_ant_models.py`.
- Web routing, headers, Docker layers, and SEO: `tests/scripts/test_nginx_headers.py`, `tests/scripts/test_nginx_clean_urls.py`, `tests/scripts/test_nginx_routes.py`, `tests/scripts/test_web_seo.py`, and `tests/scripts/test_docker_layers.py`.
