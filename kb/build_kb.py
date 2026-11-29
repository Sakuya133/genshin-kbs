"""Build the Genshin KBS ontology (kb/genshin.owl) by merging:

  - RAW facts  : theBowja/genshin-db (local JSON)  -> element, weapon, artifact
                 sets, domains (reward -> set).
  - META facts : MadeBaruna/paimon-moe build.js (MIT) -> roles (incl. on/off-field),
                 recommended artifact sets, scaling stat (from sands main-stat),
                 shield support.

Final DB = raw + community meta. No LLM, no HTML scraping -> deterministic & fast.

Sources live in kb/sources/ (see kb/sources/REFRESH.md to update from paimon-moe).
Run:  <venv>/bin/python kb/build_kb.py
"""
import os
import re
import json
from owlready2 import *

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(HERE, "sources")
# genshin-db English data dir (override with env GENSHINDB_DATA)
GDB = os.environ.get(
    "GENSHINDB_DATA", "/home/tsakuya/genshin-db/src/data/English"
)

ELEMENT_MAP = {
    "ELEMENT_PYRO": "Pyro", "ELEMENT_HYDRO": "Hydro", "ELEMENT_ELECTRO": "Electro",
    "ELEMENT_CRYO": "Cryo", "ELEMENT_DENDRO": "Dendro", "ELEMENT_ANEMO": "Anemo",
    "ELEMENT_GEO": "Geo",
}
WEAPON_MAP = {
    "WEAPON_SWORD_ONE_HAND": "Sword", "WEAPON_CLAYMORE": "Claymore",
    "WEAPON_POLE": "Polearm", "WEAPON_BOW": "Bow", "WEAPON_CATALYST": "Catalyst",
}
# Traveler variants are not single character files in genshin-db.
TRAVELER_ELEMENT = {
    "traveler_anemo": "Anemo", "traveler_geo": "Geo",
    "traveler_electro": "Electro", "traveler_dendro": "Dendro",
}
# sands main-stat token -> damage-scaling Stat
SANDS_SCALE = {
    "HP%": "HP", "HP": "HP", "ATK%": "ATK", "ATK": "ATK", "DEF%": "DEF",
    "DEF": "DEF", "Elemental Mastery": "EM", "Energy Recharge": "ER",
}
ROMAN = {"I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"}


def norm(s):
    """Normalise a name for cross-source matching: lowercase, alnum only."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def ident(s):
    """Turn arbitrary text into a safe OWL individual/class identifier."""
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")
    return s or "X"


def camel(snake):
    return "".join(p.capitalize() for p in re.split(r"[^A-Za-z0-9]+", snake) if p)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def base_domain_name(name):
    """Drop a trailing roman-numeral tier so Autumn Hunt I..IV collapse into one."""
    parts = name.split()
    if parts and parts[-1] in ROMAN:
        parts = parts[:-1]
    return " ".join(parts).rstrip(": ")


# --------------------------------------------------------------------------- #
# Load sources
# --------------------------------------------------------------------------- #
builds = load_json(os.path.join(SOURCES, "paimon_builds.json"))

char_files = {norm(f[:-5]): f for f in os.listdir(os.path.join(GDB, "characters"))}
art_files = {norm(f[:-5]): f for f in os.listdir(os.path.join(GDB, "artifacts"))}

# artifact display name -> normalised id (for domain reward matching)
art_name_to_norm = {}
for nid, fn in art_files.items():
    art_name_to_norm[load_json(os.path.join(GDB, "artifacts", fn))["name"]] = nid


# --------------------------------------------------------------------------- #
# TBox + reference ABox
# --------------------------------------------------------------------------- #
onto = get_ontology("http://example.org/genshin.owl")

with onto:
    class Character(Thing): pass
    class Role(Thing): pass
    class Element(Thing): pass
    class WeaponType(Thing): pass
    class Stat(Thing): pass
    class ArtifactSet(Thing): pass
    class Domain(Thing): pass
    class Region(Thing): pass

    class hasElement(ObjectProperty, FunctionalProperty):
        domain = [Character]; range = [Element]
    class hasWeapon(ObjectProperty, FunctionalProperty):
        domain = [Character]; range = [WeaponType]
    class hasRole(ObjectProperty):
        domain = [Character]; range = [Role]
    class scalesWith(ObjectProperty):
        domain = [Character]; range = [Stat]
    class recommendsSet(ObjectProperty):
        domain = [Character]; range = [ArtifactSet]
    class droppedIn(ObjectProperty):
        domain = [ArtifactSet]; range = [Domain]
    class recommendedDomain(ObjectProperty):
        domain = [Character]; range = [Domain]
    recommendedDomain.property_chain.append(PropertyChain([recommendsSet, droppedIn]))

    class hasShield(DataProperty, FunctionalProperty):
        domain = [Character]; range = [bool]
    class hasRegion(ObjectProperty, FunctionalProperty):
        domain = [Character]; range = [Region]
    class hasAffiliation(DataProperty, FunctionalProperty):
        domain = [Character]; range = [str]

    # Stat reference individuals.
    STAT = {name: Stat(name) for name in ("HP", "ATK", "DEF", "EM", "ER")}

    # Reasoner-derived class: any character that scales with HP.
    class HPScaler(Character):
        equivalent_to = [Character & scalesWith.value(STAT["HP"])]

    _elements = {}
    _weapons = {}
    _roles = {}
    _sets = {}       # set individual name -> (individual, normalised gdb id, display name)
    _domains = {}
    _regions = {}

    def get_region(name):
        if name not in _regions:
            _regions[name] = Region(ident(name))
        return _regions[name]

    def get_element(name):
        if name not in _elements:
            _elements[name] = Element(name)
        return _elements[name]

    def get_weapon(name):
        if name not in _weapons:
            _weapons[name] = WeaponType(name)
        return _weapons[name]

    def get_role(raw):
        key = ident(raw)
        if key not in _roles:
            _roles[key] = Role(key)
        return _roles[key]

    def get_set(set_id):
        """Create (once) an ArtifactSet individual for a paimon set id."""
        iname = camel(set_id)
        if iname in _sets:
            return _sets[iname][0]
        nid = norm(set_id)
        fn = art_files.get(nid)
        disp = load_json(os.path.join(GDB, "artifacts", fn))["name"] if fn else set_id
        ind = ArtifactSet(iname)
        _sets[iname] = (ind, nid, disp)
        return ind

    def get_domain(disp_name):
        iname = camel(disp_name)
        if iname not in _domains:
            d = Domain(iname)
            d.label = [disp_name]
            _domains[iname] = d
        return _domains[iname]

    # ----------------------------------------------------------------------- #
    # Characters
    # ----------------------------------------------------------------------- #
    skipped = []
    for pid, pdata in builds.items():
        region = affil = None
        cfile = char_files.get(norm(pid))
        if cfile:
            cdata = load_json(os.path.join(GDB, "characters", cfile))
            disp = cdata["name"]
            elem = ELEMENT_MAP.get(cdata.get("elementType"))
            weap = WEAPON_MAP.get(cdata.get("weaponType"))
            region = cdata.get("region") or None
            affil = cdata.get("affiliation") or None
        elif pid in TRAVELER_ELEMENT:          # traveler_<element>
            disp = "Traveler " + TRAVELER_ELEMENT[pid]
            elem = TRAVELER_ELEMENT[pid]
            weap = "Sword"
        else:
            skipped.append(pid)
            continue

        cind = Character(ident(disp))
        if elem:
            cind.hasElement = get_element(elem)
        if weap:
            cind.hasWeapon = get_weapon(weap)
        if region:
            cind.hasRegion = get_region(region)
        if affil:
            cind.hasAffiliation = affil

        roles = pdata.get("roles", {})
        for rname, rdata in roles.items():
            cind.hasRole.append(get_role(rname))
            # recommended sets (skip "+..." set-bonus tokens)
            for combo in rdata.get("artifacts", []):
                for s in combo:
                    if not s.startswith("+"):
                        st = get_set(s)
                        if st not in cind.recommendsSet:
                            cind.recommendsSet.append(st)
            # scaling stat from sands main-stat options
            for ms in rdata.get("mainStats", {}).get("sands", []):
                stat = SANDS_SCALE.get(ms)
                if stat and STAT[stat] not in cind.scalesWith:
                    cind.scalesWith.append(STAT[stat])

        # shield support -> hasShield
        if any("SHIELD" in r.upper() for r in roles):
            cind.hasShield = True

    # ----------------------------------------------------------------------- #
    # Domains: set -> domain, from genshin-db domain reward previews
    # (only for sets actually recommended by some character)
    # ----------------------------------------------------------------------- #
    norm_to_setind = {nid: ind for ind, nid, _ in _sets.values()}
    for df in os.listdir(os.path.join(GDB, "domains")):
        ddata = load_json(os.path.join(GDB, "domains", df))
        dind = None
        for rp in ddata.get("rewardPreview", []):
            nid = art_name_to_norm.get(rp.get("name", ""))
            setind = norm_to_setind.get(nid) if nid else None
            if setind is None:
                continue
            if dind is None:
                dind = get_domain(base_domain_name(ddata["name"]))
            if dind not in setind.droppedIn:
                setind.droppedIn.append(dind)

    # ----------------------------------------------------------------------- #
    # Reason (HermiT): fills recommendedDomain via property chain + HPScaler.
    # ----------------------------------------------------------------------- #
    sync_reasoner(infer_property_values=True)

# --------------------------------------------------------------------------- #
# Report + save
# --------------------------------------------------------------------------- #
chars = list(onto.Character.instances())
print(f"characters : {len(chars)}  (skipped: {skipped or 'none'})")
print(f"roles      : {len(_roles)}")
print(f"sets       : {len(_sets)}")
print(f"domains    : {len(_domains)}")
print(f"HPScaler   : {sorted(c.name for c in onto.HPScaler.instances())}")

furina = onto["Furina"]
if furina:
    print("--- Furina sanity ---")
    print(" element :", furina.hasElement.name if furina.hasElement else None)
    print(" weapon  :", furina.hasWeapon.name if furina.hasWeapon else None)
    print(" roles   :", [r.name for r in furina.hasRole])
    print(" scales  :", [s.name for s in furina.scalesWith])
    print(" sets    :", [s.name for s in furina.recommendsSet])
    print(" domains :", [d.name for d in furina.recommendedDomain])

out = os.path.join(HERE, "genshin.owl")
onto.save(file=out, format="rdfxml")
print("saved ->", out)
