#!/usr/bin/env python3
"""Book Studio: local AI book-writing workspace. Standard library only."""
import json, os, re, sys, uuid, time, threading, urllib.request, urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
CONFIG_PATH = os.path.join(ROOT, "config.json")
DEFAULT_CONFIG = {
    "ollama_url": "http://192.168.1.168:11434",
    "model": "qwen3.5:9b",
    "num_ctx": 16384,
    "temperature": 0.8,
    "think": False,
    "port": 8800,
    "host": "0.0.0.0",
    "piper_url": "http://192.168.1.121:5500",
    "piper_voice": "en_US-lessac-medium",
}
LOCK = threading.Lock()
os.makedirs(DATA, exist_ok=True)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH) as f:
            cfg.update(json.load(f))
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2)


# ---------- storage ----------
def pdir(pid):
    if not re.fullmatch(r"[a-f0-9]{8,32}", pid):
        raise KeyError("bad id")
    return os.path.join(DATA, pid)


def load_project(pid):
    p = os.path.join(pdir(pid), "book.json")
    if not os.path.exists(p):
        raise KeyError("not found")
    with open(p) as f:
        return json.load(f)


def save_project(book):
    d = pdir(book["id"])
    os.makedirs(d, exist_ok=True)
    book["updated"] = time.time()
    tmp = os.path.join(d, "book.json.tmp")
    with LOCK:
        with open(tmp, "w") as f:
            json.dump(book, f, indent=2, ensure_ascii=False)
        os.replace(tmp, os.path.join(d, "book.json"))
        # keep a rolling backup of every save point (last 20)
        bdir = os.path.join(d, "backups")
        os.makedirs(bdir, exist_ok=True)
        with open(os.path.join(bdir, "%d.json" % int(time.time())), "w") as f:
            json.dump(book, f, ensure_ascii=False)
        for old in sorted(os.listdir(bdir))[:-20]:
            os.remove(os.path.join(bdir, old))


def new_book(data=None):
    b = {
        "id": uuid.uuid4().hex[:12], "title": "Untitled", "genre": "", "tone": "",
        "audience": "", "pov": "third person limited", "tense": "past",
        "premise": "", "world": "", "characters": [], "style": "",
        "notes": "", "target_words": 2000, "chapters": [], "created": time.time(),
        "lore": "", "blurb": "", "cover_notes": "",
    }
    b.update(data or {})
    return b


def list_projects():
    out = []
    for pid in os.listdir(DATA):
        try:
            b = load_project(pid)
            out.append({"id": b["id"], "title": b["title"], "genre": b.get("genre", ""),
                        "chapters": len(b["chapters"]), "updated": b.get("updated", 0),
                        "words": sum(len(c.get("content", "").split()) for c in b["chapters"])})
        except Exception:
            pass
    return sorted(out, key=lambda x: -x["updated"])


# ---------- ollama ----------
def ollama_chat(messages, stream=False, json_mode=False, temperature=None, num_predict=None):
    cfg = load_config()
    opts = {"num_ctx": cfg["num_ctx"], "temperature": cfg["temperature"] if temperature is None else temperature}
    if num_predict:
        opts["num_predict"] = num_predict
    body = {"model": cfg["model"], "messages": messages, "stream": True,
            "think": cfg["think"], "options": opts}
    if json_mode:
        body["format"] = "json"
    req = urllib.request.Request(cfg["ollama_url"].rstrip("/") + "/api/chat",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    resp = urllib.request.urlopen(req, timeout=600)
    for line in resp:
        if not line.strip():
            continue
        j = json.loads(line)
        if "error" in j:
            raise RuntimeError(j["error"])
        piece = j.get("message", {}).get("content", "")
        if piece:
            yield piece
        if j.get("done"):
            break


def ollama_text(messages, **kw):
    return "".join(ollama_chat(messages, **kw))


def ollama_json(messages, **kw):
    for attempt in range(3):
        txt = ollama_text(messages, json_mode=True, **kw)
        try:
            return json.loads(txt)
        except Exception:
            m = re.search(r"[\[{].*[\]}]", txt, re.S)
            if m:
                try:
                    return json.loads(m.group(0))
                except Exception:
                    pass
    raise RuntimeError("Model did not return valid JSON; try again.")


# ---------- prompts ----------
SYS = ("You are an award-winning author and developmental editor collaborating on a book. "
       "Be vivid, original, and avoid cliches and generic names. Follow instructions exactly.")


def bible(b, include_outline=True):
    parts = ["TITLE: %s" % b["title"]]
    for k, label in [("genre", "GENRE"), ("tone", "TONE"), ("audience", "AUDIENCE"),
                     ("pov", "POINT OF VIEW"), ("tense", "TENSE"), ("style", "STYLE NOTES")]:
        if b.get(k):
            parts.append("%s: %s" % (label, b[k]))
    if b.get("premise"):
        parts.append("PREMISE / PLOT:\n" + b["premise"])
    if b.get("world"):
        parts.append("WORLD / SETTING:\n" + b["world"])
    if b.get("characters"):
        parts.append("CHARACTERS:\n" + "\n".join(
            "- %s (%s): %s" % (c.get("name", ""), c.get("role", ""), c.get("description", ""))
            for c in b["characters"]))
    if b.get("notes"):
        parts.append("AUTHOR NOTES:\n" + b["notes"])
    if include_outline and b["chapters"]:
        parts.append("CHAPTER OUTLINE:\n" + "\n".join(
            "%d. %s - %s" % (i + 1, c.get("title", ""), c.get("summary", ""))
            for i, c in enumerate(b["chapters"])))
    return "\n\n".join(parts)


def ideas_prompt(kind, locked, hints, count):
    ctx = "\n".join("%s: %s" % (k, v) for k, v in locked.items() if v)
    ctx = ("The author has already decided:\n" + ctx + "\n\n") if ctx else ""
    hint = ("Author's extra guidance: %s\n\n" % hints) if hints else ""
    if kind == "concepts":
        spec = ("Propose %d distinct, compelling book concepts. Return JSON {\"options\":[{\"title\":str,"
                "\"genre\":str,\"tone\":str,\"premise\":str (3-5 sentence plot with beginning, conflict, stakes),"
                "\"world\":str (2-4 sentences),\"characters\":[{\"name\":str,\"role\":str,\"description\":str}] "
                "(3-5 characters)}]}." % count)
    elif kind == "titles":
        spec = "Propose %d strong, distinct book titles. Return JSON {\"options\":[str,...]}." % count
    elif kind == "premise":
        spec = ("Propose %d distinct plot premises (3-5 sentences each with protagonist, conflict, stakes, hook). "
                "Return JSON {\"options\":[str,...]}." % count)
    elif kind == "world":
        spec = ("Propose %d distinct world/setting descriptions (one rich paragraph each: place, time, rules, mood). "
                "Return JSON {\"options\":[str,...]}." % count)
    elif kind == "characters":
        spec = ("Propose a cast of 4-6 characters fitting the book. Return JSON {\"options\":[{\"name\":str,"
                "\"role\":str,\"description\":str (personality, motives, flaw, look)}]}.")
    else:
        raise ValueError("unknown kind")
    return ctx + hint + spec


# ---------- HTTP ----------
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # close-delimited bodies make streaming simple

    def log_message(self, *a):
        pass

    def _send(self, code, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def _stream(self, gen):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            for piece in gen:
                self.wfile.write(piece.encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self.wfile.write(("\n\n[ERROR: %s]" % e).encode())
            except Exception:
                pass

    def handle_any(self, method):
        path = self.path.split("?")[0]
        try:
            if method == "GET" and path in ("/", "/index.html"):
                with open(os.path.join(ROOT, "static", "index.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if not path.startswith("/api/"):
                return self._send(404, {"error": "not found"})
            parts = path[5:].strip("/").split("/")
            return self.route(method, parts)
        except KeyError as e:
            self._send(404, {"error": "not found: %s" % e})
        except urllib.error.URLError as e:
            self._send(502, {"error": "Cannot reach Ollama: %s" % e})
        except Exception as e:
            self._send(500, {"error": str(e)})

    do_GET = lambda s: s.handle_any("GET")
    do_POST = lambda s: s.handle_any("POST")
    do_PUT = lambda s: s.handle_any("PUT")
    do_DELETE = lambda s: s.handle_any("DELETE")

    def route(self, m, p):
        if p == ["config"]:
            if m == "GET":
                return self._send(200, load_config())
            cfg = load_config()
            cfg.update(self._body())
            save_config(cfg)
            return self._send(200, cfg)
        if p == ["status"]:
            cfg = load_config()
            try:
                r = urllib.request.urlopen(cfg["ollama_url"].rstrip("/") + "/api/tags", timeout=5)
                models = [x["name"] for x in json.load(r)["models"]]
                ollama_ok = True
            except Exception as e:
                models, ollama_ok = [], False
            
            piper_ok, piper_voices = False, []
            try:
                r = urllib.request.urlopen(cfg["piper_url"].rstrip("/") + "/voices", timeout=5)
                piper_data = json.load(r)
                piper_voices = list(piper_data.keys()) if isinstance(piper_data, dict) else piper_data
                piper_ok = True
            except Exception:
                pass
            
            return self._send(200, {
                "ollama_ok": ollama_ok, "ollama_models": models, "ollama_model": cfg["model"],
                "piper_ok": piper_ok, "piper_voices": piper_voices, "piper_voice": cfg.get("piper_voice", "")
            })
        if p == ["tts"] and m == "POST":
            d = self._body()
            text = d.get("text", "")
            voice = d.get("voice", "")
            if not text:
                return self._send(400, {"error": "text required"})
            cfg = load_config()
            if not voice:
                voice = cfg.get("piper_voice", "en_US-lessac-medium")
            try:
                piper_url = cfg["piper_url"].rstrip("/")
                req = urllib.request.Request(
                    piper_url + "/synthesize",
                    data=json.dumps({"text": text, "voice": voice}).encode(),
                    headers={"Content-Type": "application/json"}
                )
                r = urllib.request.urlopen(req, timeout=30)
                audio_data = r.read()
                return self._send(200, {"audio": "data:audio/wav;base64," + __import__("base64").b64encode(audio_data).decode()})
            except Exception as e:
                return self._send(502, {"error": f"Piper TTS failed: {e}"})
            d = self._body()
            prompt = ideas_prompt(d["kind"], d.get("locked", {}), d.get("hints", ""), int(d.get("count", 4)))
            res = ollama_json([{"role": "system", "content": SYS}, {"role": "user", "content": prompt}], temperature=1.0)
            return self._send(200, res)
        if p == ["projects"]:
            if m == "GET":
                return self._send(200, list_projects())
            b = new_book(self._body())
            save_project(b)
            return self._send(200, b)
        if p[0] == "projects" and len(p) >= 2:
            pid = p[1]
            b = load_project(pid)
            rest = p[2:]
            if not rest:
                if m == "GET":
                    return self._send(200, b)
                if m == "PUT":
                    nb = self._body()
                    nb["id"] = pid
                    save_project(nb)
                    return self._send(200, {"ok": True})
                if m == "DELETE":
                    import shutil
                    shutil.rmtree(pdir(pid))
                    return self._send(200, {"ok": True})
            if rest == ["export"]:
                return self._send(200, export_md(b).encode(), "text/markdown; charset=utf-8")
            if rest == ["export-epub"]:
                return self._send(200, export_epub(b), "application/epub+zip")
            if rest == ["blurb"] and m == "POST":
                d = self._body()
                prompt = (bible(b) + "\n\nWrite a compelling back-cover blurb (100-150 words) that hooks readers without spoiling "
                         "major twists. %s\nOutput only the blurb." % d.get("hints", ""))
                text = ollama_text([{"role": "system", "content": SYS}, {"role": "user", "content": prompt}], temperature=0.7)
                return self._send(200, {"text": text.strip()})
            if rest == ["cover"] and m == "POST":
                d = self._body()
                prompt = (bible(b) + "\n\nWrite a vivid, specific visual description for the book cover (2-3 sentences). "
                         "Include mood, color palette, key imagery, and style. %s\nOutput only the description."
                         % d.get("hints", ""))
                text = ollama_text([{"role": "system", "content": SYS}, {"role": "user", "content": prompt}], temperature=0.7)
                return self._send(200, {"text": text.strip()})
            if rest == ["check"] and m == "GET":
                issues = []
                seen_chars = {}
                for i, ch in enumerate(b["chapters"]):
                    content = ch.get("content", "")
                    for char in b["characters"]:
                        name = char.get("name", "")
                        if not name:
                            continue
                        if name.lower() in content.lower():
                            if name not in seen_chars:
                                seen_chars[name] = []
                            seen_chars[name].append(i + 1)
                for char in b["characters"]:
                    name = char.get("name", "")
                    if name not in seen_chars:
                        issues.append({"type": "unused_char", "char": name})
                if not b.get("title"):
                    issues.append({"type": "missing_title"})
                if not b.get("premise"):
                    issues.append({"type": "missing_premise"})
                if len(b["chapters"]) == 0:
                    issues.append({"type": "no_chapters"})
                return self._send(200, {"issues": issues, "char_appearances": seen_chars})
            if rest == ["revise-all"] and m == "POST":
                d = self._body()
                instruction = d.get("instruction", "")
                if not instruction:
                    return self._send(400, {"error": "instruction required"})
                if not b["chapters"]:
                    return self._send(400, {"error": "no chapters to revise"})
                
                def revise_gen():
                    for i, ch in enumerate(b["chapters"]):
                        if not ch.get("content", "").strip():
                            yield f"[Chapter {i+1}: skipped (empty)]\n"
                            continue
                        prompt = (bible(b) + "\n\nREVISE this chapter according to the instruction below, keeping all other aspects intact. "
                                 "Output ONLY the revised chapter text, no preamble or explanation.\n\n"
                                 "INSTRUCTION: %s\n\nCURRENT CHAPTER %d (%s):\n%s"
                                 % (instruction, i + 1, ch.get("title", ""), ch.get("content", "")))
                        try:
                            revised = ollama_text([{"role": "system", "content": SYS}, {"role": "user", "content": prompt}], temperature=0.7)
                            b["chapters"][i]["content"] = revised.strip()
                            yield f"[Chapter {i+1}: revised]\n"
                        except Exception as e:
                            yield f"[Chapter {i+1}: error - {e}]\n"
                    save_project(b)
                    yield "[Complete]\n"
                
                return self._stream(revise_gen())
            if rest == ["outline"] and m == "POST":
                d = self._body()
                n = int(d.get("chapters", 20))
                prompt = (bible(b, include_outline=False) +
                          "\n\nCreate a complete chapter-by-chapter outline of %d chapters with a strong arc "
                          "(setup, rising action, midpoint turn, crisis, climax, resolution). Each summary is 2-4 "
                          "sentences of concrete events. %s\nReturn JSON {\"chapters\":[{\"title\":str,\"summary\":str}]}."
                          % (n, d.get("hints", "")))
                res = ollama_json([{"role": "system", "content": SYS}, {"role": "user", "content": prompt}], temperature=0.7)
                return self._send(200, res)
            if rest == ["fill"] and m == "POST":
                d = self._body()
                field = d["field"]
                spec = {
                    "premise": "Write an expanded plot premise (150-250 words).",
                    "world": "Write a rich world/setting description (150-250 words).",
                    "style": "Write brief style guidelines (voice, diction, pacing, dialogue) in 80-120 words.",
                }[field]
                text = ollama_text([{"role": "system", "content": SYS},
                                    {"role": "user", "content": bible(b) + "\n\n" + spec +
                                     " Output only the text. " + d.get("hints", "")}])
                return self._send(200, {"text": text.strip()})
            if rest == ["characters"] and m == "POST":
                d = self._body()
                prompt = (bible(b) + "\n\nCreate %d additional characters not already listed. %s Return JSON "
                          "{\"options\":[{\"name\":str,\"role\":str,\"description\":str}]}." % (int(d.get("count", 3)), d.get("hints", "")))
                return self._send(200, ollama_json([{"role": "system", "content": SYS}, {"role": "user", "content": prompt}]))
            if len(rest) == 3 and rest[0] == "chapters":
                i = int(rest[1])
                ch = b["chapters"][i]
                act = rest[2]
                d = self._body()
                if act == "write":
                    return self._stream(ollama_chat(chapter_messages(b, i, d), temperature=None))
                if act == "summarize":
                    if not ch.get("content", "").strip():
                        return self._send(400, {"error": "Chapter has no text to summarize."})
                    t = ollama_text([{"role": "system", "content": SYS}, {"role": "user", "content":
                        "Summarize this chapter in 3-5 sentences covering key events, character changes, and open threads. "
                        "Output only the summary.\n\n" + ch.get("content", "")}], temperature=0.3)
                    return self._send(200, {"text": t.strip()})
                if act == "assist":
                    msgs = [{"role": "system", "content": SYS},
                            {"role": "user", "content": bible(b) + "\n\nCHAPTER %d: %s\n\n%s\n\n---\nAUTHOR REQUEST: %s\n\n"
                             "Do exactly what is asked. If asked to rewrite or edit, output only the revised text."
                             % (i + 1, ch.get("title", ""), d.get("text", ch.get("content", "")), d["instruction"])}]
                    return self._stream(ollama_chat(msgs))
            if rest == ["chapters", "write-all"] and m == "POST":
                d = self._body()
                if not b["chapters"]:
                    return self._send(400, {"error": "no chapters to write"})
                
                def write_all_gen():
                    for i, ch in enumerate(b["chapters"]):
                        if ch.get("content", "").strip():
                            yield f"[Chapter {i+1}: skipped (already written)]\n"
                            continue
                        try:
                            yield f"[Chapter {i+1}: writing...]\n"
                            content = "".join(ollama_chat(chapter_messages(b, i, d), temperature=None))
                            b["chapters"][i]["content"] = content.strip()
                            wc = len(content.split())
                            yield f"[Chapter {i+1}: done ({wc} words)]\n"
                        except Exception as e:
                            yield f"[Chapter {i+1}: error - {e}]\n"
                    save_project(b)
                    yield "[All chapters complete]\n"
                
                return self._stream(write_all_gen())
        return self._send(404, {"error": "unknown route"})


def chapter_messages(b, i, d):
    ch = b["chapters"][i]
    prior = ["Chapter %d (%s): %s" % (j + 1, c.get("title", ""), c.get("recap") or c.get("summary", ""))
             for j, c in enumerate(b["chapters"][:i]) if c.get("content") or c.get("summary")]
    prev_tail = ""
    if i > 0 and b["chapters"][i - 1].get("content"):
        prev_tail = b["chapters"][i - 1]["content"][-2000:]
    words = int(d.get("words") or b.get("target_words") or 2000)
    prompt = bible(b) + "\n\n"
    if prior:
        prompt += "STORY SO FAR:\n" + "\n".join(prior) + "\n\n"
    if prev_tail:
        prompt += "END OF PREVIOUS CHAPTER (for continuity):\n..." + prev_tail + "\n\n"
    prompt += ("NOW WRITE CHAPTER %d: \"%s\".\nChapter plan: %s\n%s\n\n"
               "Write about %d words of polished prose in the established voice. Show, don't tell; use "
               "scene, sensory detail, and natural dialogue. Stay consistent with the characters, world and "
               "prior events. Do not summarize or conclude the whole book unless this is the final chapter. "
               "Output only the chapter text with no heading, title, or commentary."
               % (i + 1, ch.get("title", ""), ch.get("summary", ""), d.get("hints", ""), words))
    if d.get("continue") and ch.get("content"):
        prompt += "\n\nThe chapter so far is below; continue seamlessly from its last sentence, writing only new text.\n\n" + ch["content"][-6000:]
    return [{"role": "system", "content": SYS}, {"role": "user", "content": prompt}]


def export_md(b):
    out = ["# %s\n" % b["title"]]
    if b.get("genre"):
        out.append("*%s*\n" % b["genre"])
    for i, c in enumerate(b["chapters"]):
        out.append("\n## Chapter %d: %s\n\n%s\n" % (i + 1, c.get("title", ""), c.get("content", "")))
    return "\n".join(out)


def export_epub(b):
    """Generate a minimal valid EPUB3."""
    import html
    zip_data = {}
    
    # mimetype (must be first, uncompressed)
    zip_data["mimetype"] = b"application/epub+zip"
    
    # container.xml
    zip_data["META-INF/container.xml"] = (
        b'<?xml version="1.0" encoding="utf-8"?><container version="1.0" '
        b'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        b'<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        b'</rootfiles></container>'
    )
    
    # content.opf
    chapters_nav = "\n".join(
        f'<navPoint id="ch{i}" playOrder="{i+1}"><navLabel><text>Chapter {i+1}: {html.escape(c.get("title", ""))}</text></navLabel>'
        f'<content src="ch{i}.xhtml"/></navPoint>'
        for i, c in enumerate(b["chapters"])
    )
    chapters_manifest = "\n".join(
        f'<item id="ch{i}" href="ch{i}.xhtml" media-type="application/xhtml+xml"/>'
        for i in range(len(b["chapters"]))
    )
    chapters_spine = "\n".join(
        f'<itemref idref="ch{i}"/>'
        for i in range(len(b["chapters"]))
    )
    
    opf = f'''<?xml version="1.0" encoding="utf-8"?>
<package version="3.0" xmlns="http://www.idpf.org/2007/opf" unique-identifier="uid">
  <metadata xmlns:opf="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="uid">urn:uuid:{uuid.uuid4()}</dc:identifier>
    <dc:title>{html.escape(b.get("title", "Untitled"))}</dc:title>
    <dc:language>en</dc:language>
    <dc:date>{time.strftime("%Y-%m-%d")}</dc:date>
  </metadata>
  <manifest>
    <item id="toc" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="css" href="style.css" media-type="text/css"/>
    {chapters_manifest}
  </manifest>
  <spine toc="toc">
    {chapters_spine}
  </spine>
</package>'''.encode()
    
    zip_data["OEBPS/content.opf"] = opf
    
    # toc.ncx
    ncx = f'''<?xml version="1.0" encoding="utf-8"?>
<ncx version="2005-1" xmlns="http://www.daisy.org/z3986/2005/ncx/">
  <head><meta name="dtb:uid" content="urn:uuid:{uuid.uuid4()}"/></head>
  <docTitle><text>{html.escape(b.get("title", "Untitled"))}</text></docTitle>
  <navMap>
    {chapters_nav}
  </navMap>
</ncx>'''.encode()
    
    zip_data["OEBPS/toc.ncx"] = ncx
    
    # style.css
    zip_data["OEBPS/style.css"] = b"body{font-family:serif;line-height:1.6}h1{font-size:1.5em}p{text-indent:1em;margin:0}"
    
    # chapters
    for i, ch in enumerate(b["chapters"]):
        para_html = "".join("<p>%s</p>" % html.escape(p) for p in ch.get("content", "").split("\n\n") if p.strip())
        xhtml = f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter {i+1}</title><link rel="stylesheet" href="style.css"/></head><body><h1>Chapter {i+1}: {html.escape(ch.get("title", ""))}</h1>{para_html}</body></html>'.encode()
        zip_data[f"OEBPS/ch{i}.xhtml"] = xhtml
    
    # Create zip in memory
    import io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", zip_data["mimetype"], compress_type=zipfile.ZIP_STORED)
        for path, data in zip_data.items():
            if path != "mimetype":
                z.writestr(path, data)
    return buf.getvalue()


if __name__ == "__main__":
    cfg = load_config()
    if not os.path.exists(CONFIG_PATH):
        save_config(cfg)
    srv = ThreadingHTTPServer((cfg["host"], cfg["port"]), H)
    print("Book Studio running at http://localhost:%d  (Ollama: %s, model %s)" % (cfg["port"], cfg["ollama_url"], cfg["model"]))
    srv.serve_forever()
