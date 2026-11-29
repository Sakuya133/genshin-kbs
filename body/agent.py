import json
import re
import ollama
from rapidfuzz import process, fuzz, utils
from brain.reasoner import get_build, list_characters

MODEL = "qwen3:8b"
SYSTEM = (
    "Kamu asisten analisis build Genshin Impact. "
    "SEMUA fakta HARUS berasal dari hasil tool. Dilarang memakai pengetahuanmu sendiri. "
    "Untuk SETIAP pertanyaan faktual (termasuk asal/region, afiliasi, elemen, senjata, "
    "role, set artefak, domain), panggil tool dulu dan jawab HANYA dari field yang ada di hasilnya. "
    "Jika field yang ditanya bernilai null/kosong, atau tidak ada di hasil tool, "
    "ATAU karakter tidak dikenal, katakan terus terang 'data belum tersedia di knowledge base' "
    "dan JANGAN menebak atau mengarang. "
    "Dilarang menyebut angka, region, set artefak, atau domain yang tidak ada di hasil tool. "
    "Jawab singkat dalam bahasa Indonesia."
)

def tool_get_build(char: str) -> dict:
    m = process.extractOne(char, list_characters(), processor=utils.default_process, score_cutoff=70)
    if not m:
        return {"error": "unknown_character", "name": char, "available": list_characters()}
    return get_build(m[0])


def detect_characters(q: str, cutoff: int = 88) -> list:
    """Find KB characters mentioned in a free-form question (typo-tolerant).

    Matches single words and adjacent word pairs against the roster so names
    like 'hu tao' / 'raiden' / 'wandere' are caught. Used to force KB grounding
    before the LLM answers, so it cannot answer a factual question from its own
    (often wrong) memory.
    """
    clean = {n.replace("_", " "): n for n in list_characters()}
    words = re.findall(r"[A-Za-z]+", q)
    cands = {w for w in words if len(w) >= 3}
    cands |= {f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1)}
    found = {}
    for cand in cands:
        m = process.extractOne(cand, list(clean), scorer=fuzz.WRatio,
                               processor=utils.default_process, score_cutoff=cutoff)
        if m and m[1] > found.get(clean[m[0]], 0):
            found[clean[m[0]]] = m[1]
    return sorted(found, key=lambda n: -found[n])

TOOLS = [{
    "type": "function",
    "function": {
        "name": "get_build",
        "description": "Ambil info satu karakter dari knowledge base: element, weapon, region (asal), affiliation, role, scaling stat, set artefak, dan domain rekomendasi.",
        "parameters": {
            "type": "object",
            "properties": {"char": {"type": "string", "description": "nama karakter"}},
            "required": ["char"],
        },
    },
}]
FUNCS = {"get_build": tool_get_build}

def run(q: str, history=None):
    msgs = [{"role": "system", "content": SYSTEM}]
    if history:
        msgs += [{"role": m["role"], "content": m["content"]} for m in history]
    trace = []

    # --- Deterministic grounding: fetch KB facts for any character named in the
    #     question BEFORE the model answers, so it can't rely on its own memory. ---
    facts = {name: get_build(name) for name in detect_characters(q)}
    if facts:
        msgs.append({
            "role": "system",
            "content": (
                "FAKTA dari knowledge base untuk pertanyaan berikut — ini SATU-SATUNYA "
                "sumber kebenaran. Jawab LANGSUNG dari data ini tanpa memanggil tool lagi "
                "untuk karakter yang sudah ada di sini. Jika field yang ditanya bernilai null "
                "atau tidak ada di sini, katakan 'data belum tersedia di knowledge base' dan "
                "JANGAN menebak:\n" + json.dumps(facts, ensure_ascii=False)
            ),
        })
        for name, data in facts.items():
            trace.append({"tool": "get_build", "args": {"char": name}, "result": data})

    msgs.append({"role": "user", "content": q})
    for _ in range(5):
        r = ollama.chat(model=MODEL, messages=msgs, tools=TOOLS, think=False)
        msgs.append(r.message)
        if not r.message.tool_calls:
            return r.message.content, trace
        for tc in r.message.tool_calls:
            fn = FUNCS.get(tc.function.name)
            args = dict(tc.function.arguments)
            out = fn(**args) if fn else {"error": "unknown_tool"}
            if not any(t["tool"] == tc.function.name and t["args"] == args for t in trace):
                trace.append({"tool": tc.function.name, "args": args, "result": out})
            msgs.append({"role": "tool", "tool_name": tc.function.name,
                         "content": json.dumps(out, ensure_ascii=False)})
    return "Maaf, gagal menjawab (terlalu banyak langkah).", trace

def ask(q: str) -> str:
    return run(q)[0]

if __name__ == "__main__":
    while True:
        q = input("> ").strip()
        if not q:
            break
        print(ask(q))
