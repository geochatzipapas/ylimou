"""Σύνδεση με μοντέλα AI: Google Gemini, xAI Grok, OpenAI-compatible (Groq, OpenRouter…), Ollama.

- Κύριο και εφεδρικό AI: αν το κύριο αποτύχει (όριο χρήσης, σφάλμα, άκυρη απάντηση), αναλαμβάνει το εφεδρικό.
- Αν δεν δοθεί όνομα μοντέλου, επιλέγεται αυτόματα το καταλληλότερο από τη λίστα μοντέλων του παρόχου,
  ώστε η εφαρμογή να μην «σπάει» όταν οι πάροχοι αλλάζουν ονόματα μοντέλων.
"""
import json
import re
import time

import requests


class AIError(Exception):
    pass


SYSTEM = ("Είσαι έμπειρος καθηγητής φροντιστηρίου στην Ελλάδα που προετοιμάζει μαθητές για τις Πανελλαδικές. "
          "Γράφεις πάντα στα ελληνικά, με ακρίβεια, και χρησιμοποιείς ΜΟΝΟ την ύλη που σου δίνεται. "
          "Δεν προσθέτεις πληροφορίες εκτός ύλης.")

PROVIDERS = {
    "gemini": "Google Gemini",
    "grok": "xAI Grok",
    "openai_compat": "Groq / OpenRouter / OpenAI",
    "ollama": "Ollama (τοπικά)",
}

TIMEOUT = 240
_model_cache = {}   # provider -> (timestamp, [models])


# ------------------------------------------------------------------ ρυθμίσεις
def configured(s, p):
    if p == "gemini":
        return bool(s.get("gemini_key"))
    if p == "grok":
        return bool(s.get("grok_key"))
    if p == "openai_compat":
        return bool(s.get("openai_key")) and bool(s.get("openai_base"))
    if p == "ollama":
        return bool(s.get("ollama_url"))
    return False


def chain(s, prefer=None):
    """Σειρά παρόχων που θα δοκιμαστούν."""
    order = []
    for p in (prefer, s.get("ai_primary"), s.get("ai_secondary")):
        if p and p in PROVIDERS and p not in order and configured(s, p):
            order.append(p)
    return order


def available(s):
    return bool(chain(s))


def model_label(s, p):
    m = s.get(f"{p}_model") or _cached_auto(p) or "αυτόματο μοντέλο"
    return f"{PROVIDERS[p].split(' (')[0].replace('Google ', '').replace('xAI ', '')} ({m})"


def provider_name(s):
    c = chain(s)
    if not c:
        return "Χωρίς AI"
    return " → ".join(PROVIDERS[p].split(" (")[0].replace("Google ", "").replace("xAI ", "") for p in c)


# ------------------------------------------------------------------ κλήσεις
def ask(s, prompt, want_json=False, prefer=None, exclude=(), parse=None):
    """Επιστρέφει (απάντηση, πάροχος). Δοκιμάζει με τη σειρά κύριο → εφεδρικό.
    parse: προαιρετική συνάρτηση που μετατρέπει/ελέγχει την απάντηση· αν αποτύχει, δοκιμάζεται ο επόμενος."""
    providers = [p for p in chain(s, prefer) if p not in exclude]
    if not providers:
        raise AIError("Δεν έχει ρυθμιστεί κανένα AI. Βάλε κλειδί Gemini ή Grok στις Ρυθμίσεις.")
    errors = []
    for p in providers:
        try:
            text = _call(s, p, prompt, want_json)
            return (parse(text) if parse else text), p
        except AIError as e:
            errors.append(f"{PROVIDERS[p]}: {e}")
        except requests.RequestException as e:
            errors.append(f"{PROVIDERS[p]}: πρόβλημα σύνδεσης ({e.__class__.__name__})")
        except (ValueError, KeyError, TypeError) as e:
            errors.append(f"{PROVIDERS[p]}: μη έγκυρη απάντηση ({e})")
    raise AIError(" | ".join(errors))


def _call(s, p, prompt, want_json):
    if p == "gemini":
        return _gemini(s, prompt, want_json)
    if p == "grok":
        return _openai_like(s.get("grok_base") or "https://api.x.ai/v1", s["grok_key"],
                            resolve_model(s, "grok"), prompt, want_json, "grok")
    if p == "openai_compat":
        return _openai_like(s["openai_base"], s["openai_key"], resolve_model(s, "openai_compat"),
                            prompt, want_json, "openai_compat")
    if p == "ollama":
        return _ollama(s, prompt, want_json)
    raise AIError("Άγνωστος πάροχος.")


def _http_error(r, p, model):
    if r.status_code in (401, 403):
        return AIError("το κλειδί API δεν είναι έγκυρο ή δεν έχει δικαίωμα πρόσβασης.")
    if r.status_code == 404:
        return AIError(f"δεν βρέθηκε το μοντέλο «{model}». Άδειασε το πεδίο μοντέλου για αυτόματη επιλογή.")
    if r.status_code == 429:
        return AIError("ξεπεράστηκε το όριο χρήσης (δοκίμασε σε λίγο ή χρησιμοποίησε το εφεδρικό AI).")
    try:
        msg = r.json().get("error", {})
        msg = msg.get("message", "") if isinstance(msg, dict) else str(msg)
    except ValueError:
        msg = r.text[:200]
    return AIError(f"σφάλμα {r.status_code}: {msg[:200]}")


def _gemini(s, prompt, want_json):
    model = resolve_model(s, "gemini")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4},
    }
    if want_json:
        body["generationConfig"]["responseMimeType"] = "application/json"
    r = requests.post(url, json=body, timeout=TIMEOUT, headers={"x-goog-api-key": s["gemini_key"]})
    if r.status_code != 200:
        raise _http_error(r, "gemini", model)
    data = r.json()
    cands = data.get("candidates") or []
    if not cands:
        reason = (data.get("promptFeedback") or {}).get("blockReason", "κενή απάντηση")
        raise AIError(f"δεν επέστρεψε κείμενο ({reason}).")
    parts = (cands[0].get("content") or {}).get("parts") or []
    text = "".join(pt.get("text", "") for pt in parts if not pt.get("thought"))
    if not text.strip():
        raise AIError(f"κενή απάντηση ({cands[0].get('finishReason', '')}).")
    return text


def _openai_like(base, key, model, prompt, want_json, p):
    body = {"model": model, "temperature": 0.4,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
    if want_json:
        body["response_format"] = {"type": "json_object"}
    r = requests.post(base.rstrip("/") + "/chat/completions", json=body, timeout=TIMEOUT,
                      headers={"Authorization": f"Bearer {key}"})
    if r.status_code == 400 and want_json and "response_format" in r.text:
        body.pop("response_format")
        r = requests.post(base.rstrip("/") + "/chat/completions", json=body, timeout=TIMEOUT,
                          headers={"Authorization": f"Bearer {key}"})
    if r.status_code != 200:
        raise _http_error(r, p, model)
    text = r.json()["choices"][0]["message"]["content"] or ""
    if not text.strip():
        raise AIError("κενή απάντηση.")
    return text


def _ollama(s, prompt, want_json):
    model = s.get("ollama_model") or "llama3.1"
    body = {"model": model, "stream": False, "options": {"temperature": 0.4},
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
    if want_json:
        body["format"] = "json"
    r = requests.post(s["ollama_url"].rstrip("/") + "/api/chat", json=body, timeout=TIMEOUT * 3)
    if r.status_code != 200:
        raise _http_error(r, "ollama", model)
    return r.json()["message"]["content"]


# ------------------------------------------------------------------ μοντέλα
def list_models(s, p):
    """Λίστα διαθέσιμων μοντέλων κειμένου του παρόχου."""
    if p == "gemini":
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                         params={"pageSize": 200}, headers={"x-goog-api-key": s["gemini_key"]}, timeout=30)
        if r.status_code != 200:
            raise _http_error(r, p, "")
        out = []
        for m in r.json().get("models", []):
            if "generateContent" in m.get("supportedGenerationMethods", []):
                out.append(m["name"].split("/", 1)[-1])
        return out
    if p in ("grok", "openai_compat"):
        base = (s.get("grok_base") or "https://api.x.ai/v1") if p == "grok" else s["openai_base"]
        key = s["grok_key"] if p == "grok" else s["openai_key"]
        r = requests.get(base.rstrip("/") + "/models", headers={"Authorization": f"Bearer {key}"}, timeout=30)
        if r.status_code != 200:
            raise _http_error(r, p, "")
        return [m["id"] for m in r.json().get("data", [])]
    if p == "ollama":
        r = requests.get(s["ollama_url"].rstrip("/") + "/api/tags", timeout=10)
        return [m["name"] for m in r.json().get("models", [])]
    return []


SKIP = ("embed", "image", "imagen", "vision", "tts", "audio", "live", "aqa", "veo", "robotics",
        "computer", "learnlm", "nano", "gemma", "whisper", "guard", "moderation", "realtime")


def _version(name):
    nums = re.findall(r"\d+(?:\.\d+)?", name)
    return float(nums[0]) if nums else 0.0


def pick_model(p, models):
    """Διαλέγει γρήγορο, γενικής χρήσης μοντέλο κειμένου, το νεότερο διαθέσιμο."""
    cands = [m for m in models if not any(x in m.lower() for x in SKIP)]
    if not cands:
        return models[0] if models else None
    if p == "gemini":
        if "gemini-flash-latest" in cands:
            return "gemini-flash-latest"
        def score(m):
            l = m.lower()
            return ("flash" in l, "lite" not in l, "preview" not in l and "exp" not in l, _version(l), -len(l))
    elif p == "grok":
        def score(m):
            l = m.lower()
            return ("grok" in l, "fast" in l, "non-reasoning" in l or "reasoning" not in l,
                    "mini" not in l, _version(l.replace("grok-", "")), -len(l))
    else:
        def score(m):
            l = m.lower()
            return (":free" in l, "70b" in l or "large" in l, _version(l), -len(l))
    return max(cands, key=score)


def _cached_auto(p):
    c = _model_cache.get(p)
    return c[1] if c else None


def resolve_model(s, p):
    if s.get(f"{p}_model"):
        return s[f"{p}_model"]
    c = _model_cache.get(p)
    if c and time.time() - c[0] < 6 * 3600:
        return c[1]
    try:
        m = pick_model(p, list_models(s, p))
    except requests.RequestException as e:
        raise AIError(f"δεν φορτώθηκε η λίστα μοντέλων ({e.__class__.__name__}).")
    if not m:
        raise AIError("δεν βρέθηκε κατάλληλο μοντέλο. Γράψε όνομα μοντέλου στις Ρυθμίσεις.")
    _model_cache[p] = (time.time(), m)
    return m


# ------------------------------------------------------------------ JSON
# εντολές LaTeX που ξεκινούν με γράμμα έγκυρου JSON escape (\b \f \n \r \t \u)
_LATEX_BFNRTU = {
    "frac", "forall", "flat", "times", "theta", "tau", "text", "textbf", "textrm", "textit", "tan", "tanh", "to",
    "tfrac", "tilde", "triangle", "top", "beta", "bar", "binom", "bigcup", "bigcap", "boldsymbol", "bot", "bullet",
    "big", "bigl", "bigr", "neq", "ne", "nu", "nabla", "neg", "notin", "nolimits", "not", "nearrow", "rho", "right",
    "rightarrow", "rightleftharpoons", "rangle", "rfloor", "rceil", "rm", "underline", "uparrow", "upsilon", "cup",
    "union"}


def fix_latex_escapes(t):
    """Τα μοντέλα συχνά γράφουν LaTeX μέσα σε JSON με μονό backslash (\\frac, \\times): το \\f και το \\t θα
    γίνονταν χαρακτήρες ελέγχου και το \\alpha είναι άκυρο JSON. Διπλασιάζουμε το backslash όπου χρειάζεται."""
    def rep(m):
        lead, word, ch = m.group(1), m.group(2), m.group(3)
        if word:
            if word[0] in "bfnrtu" and word not in _LATEX_BFNRTU:
                return m.group(0)          # κανονικό JSON escape (π.χ. \\n πριν από λέξη)
            return lead + "\\\\" + word
        if ch in '"\\/bfnrtu':
            return m.group(0)
        return lead + "\\\\" + ch
    return re.sub(r'(?<!\\)((?:\\\\)*)\\(?:([A-Za-z]+)|(.))', rep, t, flags=re.S)


def parse_json(text):
    """Ανθεκτική ανάγνωση JSON από απάντηση μοντέλου."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    t = fix_latex_escapes(t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(t[start:end + 1])
            except json.JSONDecodeError:
                pass
        raise ValueError("δεν επέστρεψε έγκυρο JSON")
