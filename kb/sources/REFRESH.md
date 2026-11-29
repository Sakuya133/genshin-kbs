# Updating the community meta source

`paimon_builds.json` is the machine-readable form of paimon-moe's build data,
used by `kb/build_kb.py` to fill roles / recommended sets / scaling.

Source: https://github.com/MadeBaruna/paimon-moe  (`src/data/build.js`, MIT license)

To refresh to the latest patch:

```bash
cd kb/sources
curl -sSL -o paimon_build.js https://raw.githubusercontent.com/MadeBaruna/paimon-moe/main/src/data/build.js
cp paimon_build.js paimon_build.mjs
node --input-type=module -e "import('./paimon_build.mjs').then(async m => (await import('fs')).writeFileSync('paimon_builds.json', JSON.stringify(m.builds)))"
rm paimon_build.mjs
```

Then rebuild the ontology:

```bash
<venv>/bin/python kb/build_kb.py
```

Raw game facts (element, weapon, artifact sets, domains) come from the local
genshin-db repo, path configurable via the `GENSHINDB_DATA` env var
(default: `/home/tsakuya/genshin-db/src/data/English`).
