# Console assets

The station serves its textures, fonts, icons and JavaScript locally. No map API token is needed.

- Day texture — [Blue Marble Next Generation, July 2004](https://science.nasa.gov/earth/earth-observatory/blue-marble-next-generation/base-map/), NASA Earth Observatory. Source file `world.200407.3x5400x2700.jpg`.
- Night texture — [Earth at Night 2012](https://science.nasa.gov/earth/earth-observatory/earth-at-night/maps/), NASA Earth Observatory, Suomi NPP VIIRS. Source file `dnb_land_ocean_ice.2012.3600x1800.jpg`.
- Cloud layer — a fixed, locally compressed snapshot from [Matt Eason's Live Cloud Maps](https://github.com/matteason/live-cloud-maps), CC0. The globe does not request current weather.
- Comet mark and spacecraft illustration — original transparent assets generated with OpenAI image generation for the console. The spacecraft is illustrative. No official insignia or mission branding is used.
- Local fonts — Space Grotesk, Inter, IBM Plex Mono and Orbitron via Fontsource. Icons include Lucide and a custom satellite glyph. The Vite build emits dependency license notices alongside the console.

The globe is an operator aid. It is independent of the images produced from recorded satellite data.
