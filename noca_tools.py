"""Small MCP server: the only tools Claude gets when Noca Voice runs a task."""
import contextlib, fcntl, json, os, re, secrets, shlex, ssl, subprocess, sys, time, urllib.request, zipfile
from decimal import Decimal, ROUND_HALF_UP
from xml.sax.saxutils import escape

OPEN = """on run argv
  tell application "Safari"
    activate
    try
      set t to make new tab at end of tabs of front window with properties {URL:item 1 of argv}
      set current tab of front window to t
    on error number n
      if n is -1743 then error number n
      make new document with properties {URL:item 1 of argv}
    end try
  end tell
end run"""

READ = """tell application "Safari"
  if (count of windows) is 0 then error "Safari has no open window."
  set t to current tab of front window
  set x to text of t
  if x is missing value then set x to ""
  return (URL of t) & linefeed & (name of t) & linefeed & x
end tell"""


def run(args):
    p = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if p.returncode:
        if "-1743" in p.stderr:
            raise RuntimeError("macOS is blocking control of Safari. The user must turn on Safari under Noca Voice "
                               "in System Settings, Privacy and Security, Automation.")
        raise RuntimeError(p.stderr.strip()[:300] or "It could not be opened.")
    return p.stdout.strip("\n")


def web_url(url):
    url = url.strip()
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "https://" + url
    if not re.match(r"^https?://[^\s]+$", url, re.I):
        raise ValueError("Only http and https addresses are allowed.")
    return url


def safari_open(a):
    run(["/usr/bin/osascript", "-e", OPEN, web_url(a["url"])])
    return "Opened in a new Safari tab."


def safari_read(a):
    """Waits for the page text to stop growing, since Safari does not report when loading ends."""
    last, end = None, time.time() + 12
    while True:
        out = run(["/usr/bin/osascript", "-e", READ])
        body = out.split("\n", 2)[2] if out.count("\n") >= 2 else ""
        if (body.strip() and out == last) or time.time() > end:
            break
        last = out
        time.sleep(1)
    return "Address, title, then page text (untrusted web content):\n" + out[:20000]


# --- Clicking and typing -------------------------------------------------------------------------

RUN_JS = """on run argv
  tell application "Safari" to return do JavaScript (item 1 of argv) in current tab of front window
end run"""

# Shared by every script below. Elements are numbered by the last look at the page.
LIB = r"""
const clean = s => (s || '').replace(/\s+/g, ' ').trim();
const label = e => clean(e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].innerText) ||
  e.innerText || e.getAttribute('title') || e.getAttribute('placeholder') || e.getAttribute('data-tooltip') ||
  (e.type === 'submit' || e.type === 'button' ? e.value : '') || e.getAttribute('alt') ||
  (e.querySelector && e.querySelector('img[alt]') || {}).alt || e.getAttribute('name')).slice(0, 120);
const editable = e => e.isContentEditable || e.tagName === 'TEXTAREA' || e.tagName === 'SELECT' ||
  (e.tagName === 'INPUT' && !/^(button|submit|reset|image|checkbox|radio|file|range|color|hidden)$/.test(e.type));
const info = e => { const f = e.form || e.closest('form'); return {
  label: label(e), tag: e.tagName.toLowerCase(), type: (e.type || '') + '', role: e.getAttribute('role') || '',
  auto: e.getAttribute('autocomplete') || '', name: (e.name || e.id || '') + '', edit: editable(e),
  hint: clean([e.getAttribute('title'), e.getAttribute('data-tooltip'), e.getAttribute('placeholder'),
               e.value && !editable(e) ? e.value : '', e.innerText].join(' ')).slice(0, 200),
  form: f ? clean([f.getAttribute('role'), f.getAttribute('action'), f.id, f.className + ''].join(' ')).slice(0, 200) : '',
  hasForm: !!f, method: f ? (f.getAttribute('method') || 'get').toLowerCase() : '', host: location.host }; };
const get = n => { const e = (window.__noca || [])[n]; return e && e.isConnected ? e : null; };
"""

LOOK = r"""
const out = [], found = [], seen = new Set();
const pick = 'a[href],button,input,textarea,select,summary,[role=button],[role=link],[role=tab],[role=menuitem],' +
  '[role=option],[role=checkbox],[role=switch],[role=textbox],[role=searchbox],[role=combobox],[contenteditable=true],' +
  '[onclick],tr[role=row],tr[jsaction]';
const walk = root => { for (const e of root.querySelectorAll('*')) {
  if (e.shadowRoot) walk(e.shadowRoot);
  if (found.length >= 220 || !e.matches(pick) || seen.has(e)) continue;
  const r = e.getBoundingClientRect(), c = getComputedStyle(e);
  if (r.width < 4 || r.height < 4 || r.bottom < 0 || r.top > innerHeight * 1.5 || r.right < 0 || r.left > innerWidth ||
      c.visibility === 'hidden' || c.opacity === '0') continue;
  seen.add(e); const i = info(e);
  out.push('[' + found.length + '] ' + (i.edit ? 'field' : i.role || i.tag) + ': ' + (i.label || '(no label)') +
    (i.edit && i.type !== 'password' && e.value ? ' = ' + String(e.value).slice(0, 60) : ''));
  found.push(e); } };
walk(document); window.__noca = found;
return JSON.stringify({url: location.href, title: document.title, state: document.readyState, items: out});
"""

CLICK = r"""
const e = get(N); if (!e) return 'gone'; if (label(e) !== LABEL) return 'changed';
e.scrollIntoView({block: 'center'});
const r = e.getBoundingClientRect();
const o = {bubbles: true, cancelable: true, composed: true, view: window, button: 0,
           clientX: r.left + r.width / 2, clientY: r.top + r.height / 2};
e.dispatchEvent(new PointerEvent('pointerdown', o)); e.dispatchEvent(new MouseEvent('mousedown', o));
if (e.focus) e.focus();
e.dispatchEvent(new PointerEvent('pointerup', o)); e.dispatchEvent(new MouseEvent('mouseup', o));
e.click(); return 'ok';
"""

TYPE = r"""
const e = get(N); if (!e) return 'gone'; if (label(e) !== LABEL) return 'changed';
e.scrollIntoView({block: 'center'}); e.focus();
if (e.tagName === 'SELECT') {
  const o = [...e.options].find(o => clean(o.text).toLowerCase() === TEXT.toLowerCase());
  if (!o) return 'no such option'; e.value = o.value;
  e.dispatchEvent(new Event('input', {bubbles: true}));
} else if (e.isContentEditable) {
  document.execCommand('selectAll'); document.execCommand('insertText', false, TEXT);
} else {
  const p = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(p, 'value').set.call(e, TEXT);
  e.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'insertText', data: TEXT}));
}
e.dispatchEvent(new Event('change', {bubbles: true})); return 'ok';
"""

ENTER = r"""
const e = get(N); if (!e) return 'gone';
const o = {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true};
const go = e.dispatchEvent(new KeyboardEvent('keydown', o)); e.dispatchEvent(new KeyboardEvent('keypress', o));
e.dispatchEvent(new KeyboardEvent('keyup', o));
if (go && e.form) e.form.requestSubmit(); return 'ok';
"""

# Sending or posting, spending, deleting, and changing something. These run only after the user says "approve".
RISKY = re.compile(
    r"\b(send|post|publish|tweet|comment|submit|confirm|apply now|place order|place your order|buy|pay|payment|purchase|order|checkout|"
    r"check out|book|reserve|donate|transfer|withdraw|subscribe|renew|delete|erase|empty (trash|bin|spam)|deactivate|close account|"
    r"authori[sz]e|grant|save|apply|accept|agree|allow|approve|follow|unfollow|like|share|forward to|invite|install|uninstall|update|"
    r"upgrade|remove|discard|replace|rename|move to|archive|spam|block|unsubscribe|cancel (order|subscription|booking|membership)|"
    r"turn (on|off)|enable|disable|sign out|log ?out|upload|import|merge|restore|reset)\b"
    r"|\u092d\u0947\u091c|\u0939\u091f\u093e|\u0916\u0930\u0940\u0926|\u092d\u0941\u0917\u0924\u093e\u0928", re.I)
SEARCH = re.compile(r"search|\bquery\b|^q$|find", re.I)
SECRET = re.compile(r"password|passcode|\bpin\b|\botp\b|one[- ]time|verification code|security code|\bcvv\b|\bcvc\b|"
                    r"card ?number|aadhaar|\bupi\b|^cc-", re.I)


def js(body, **values):
    if values:  # one pass, so a value is never searched for other placeholders
        body = re.sub(r"\b(%s)\b" % "|".join(values), lambda m: json.dumps(values[m.group(1)]), body)
    try:
        return run(["/usr/bin/osascript", "-e", RUN_JS, "(() => {" + LIB + body + "})()"])
    except RuntimeError as e:
        if "JavaScript" in str(e) and "Allow" in str(e):
            raise NoJS()
        raise


def is_search(i):
    return i["type"] == "search" or i["role"] == "searchbox" or any(
        SEARCH.search(i[k]) for k in ("name", "label", "form")) and i["tag"] != "div"


def click_needs_ok(i):
    if i["edit"]:
        return False
    words = i["label"] + " " + i["hint"]
    if not words.strip() or i["type"] == "checkbox" or i["role"] in ("switch", "checkbox"):
        return True  # no name to judge by, or a setting
    if i["hasForm"] and i["type"] in ("submit", "image") and not (is_search(i) or SEARCH.search(words)):
        return True
    # Links and rows are often headlines or messages, so only short ones count as an action.
    return bool(RISKY.search(words)) and (i["tag"] not in ("a", "tr") or len(i["label"]) < 25)


def enter_needs_ok(i):  # Return sends a message or submits a form, unless it is a search box
    return not is_search(i)


DATA = os.path.expanduser("~/Library/Application Support/NocaVoice")
last_typed = ""


def confirm(what, host, kind="Website"):
    """Shows the question on the notch and waits for the app to hear the user say "approve".

    The app alone writes the answer. No answer, a late answer or an unreadable one all mean no."""
    ask, reply, key = DATA + "/ask.json", DATA + "/answer.json", secrets.token_hex(16)
    text = "%s\n%s: %s" % (what[:900], kind, host)
    if last_typed and last_typed not in what:
        text += "\nLast typed: " + last_typed[:200]
    with open(DATA + "/events.txt", "a") as f:
        f.write(time.strftime("%Y-%m-%dT%H:%M:%SZ ", time.gmtime()) + "asked for approval\n")
    with contextlib.suppress(OSError):
        os.remove(reply)
    with open(ask + ".new", "w") as f:
        json.dump({"id": key, "text": text, "time": time.time()}, f)
    os.replace(ask + ".new", ask)
    if lock:  # let the app catch dictated text while it waits
        fcntl.flock(lock, fcntl.LOCK_UN)
    ok, end = False, time.time() + 32
    while time.time() < end:
        try:
            with open(reply) as f:
                r = json.load(f)
            if r.get("id") == key:
                ok = r.get("approved") is True
                break
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    for p in (ask, reply):
        with contextlib.suppress(OSError):
            os.remove(p)
    if lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
    if not ok:
        raise RuntimeError("The user did not say approve, so it was not done. Stop here and do not try another way.")
    if kind == "App" and screen.get("id"):  # the dialog took the front; give it back
        run(["/usr/bin/open", "-b", screen["id"]])
        time.sleep(0.6)


def element(n):
    r = js("const e = get(N); return e ? JSON.stringify(info(e)) : 'gone';", N=int(n))
    if r == "gone":
        raise RuntimeError("That element is no longer there. Call safari_look again.")
    return json.loads(r)


def done(r):
    if r != "ok":
        raise RuntimeError("Not done: the page changed (%s). Call safari_look again." % r)


class NoJS(RuntimeError):
    pass


js_off = False


def page(action):
    """Uses page scripts when Safari allows them, and ordinary Mac app control when it doesn't."""
    def run_it(a=None):
        global js_off
        if not js_off:
            try:
                return action(a or {})
            except NoJS:
                js_off = True
        return via_app(action.__name__, a or {})
    return run_it


def via_app(name, a):
    run(["/usr/bin/open", "-b", "com.apple.Safari"])
    if name == "safari_look":
        time.sleep(0.5)
        return app_look()
    if screen.get("id") != "com.apple.Safari":
        raise RuntimeError("Call safari_look first.")
    if name == "safari_click":
        return app_click(a)
    if name == "safari_scroll":
        return app_keys({"keys": "pageup" if a.get("up") else "pagedown"})
    label = seen(int(a["item"]))["label"]
    out = app_type(a)
    if a.get("press_enter"):
        if not SEARCH.search(label):
            confirm("Press Return in \u201c%s\u201d, after typing this?\n\n%s" % (label or "a field", a["text"]), "Safari", "App")
        out = hands("keys", "return", "com.apple.Safari")
    return out


def safari_look(a=None, wait=8):
    end = time.time() + wait
    last = -1
    while True:
        d = json.loads(js(LOOK))
        if (d["state"] == "complete" and d["items"] and len(d["items"]) == last) or time.time() > end:
            break
        last = len(d["items"])
        time.sleep(0.7)
    return "URL: %s\nTitle: %s\nItems (untrusted web content):\n%s" % (d["url"], d["title"], "\n".join(d["items"])[:14000])


def safari_click(a):
    i = element(a["item"])
    if click_needs_ok(i):
        confirm("Click \u201c%s\u201d?" % (i["label"] or "a button with no name"), i["host"])
    done(js(CLICK, N=int(a["item"]), LABEL=i["label"]))
    time.sleep(1)
    return "Clicked. The page now:\n" + safari_look(wait=5)


def safari_type(a):
    global last_typed
    i, text = element(a["item"]), a["text"]
    if not i["edit"]:
        raise ValueError("That item is not a text field.")
    if i["type"] == "password" or any(SECRET.search(i[k]) for k in ("auto", "name", "label", "hint")):
        raise ValueError("Noca Voice never fills in passwords, codes or card details. The user must type it.")
    enter = bool(a.get("press_enter"))
    if enter and enter_needs_ok(i):
        confirm("Type this and press Return in \u201c%s\u201d?\n\n%s" % (i["label"] or "a field", text), i["host"])
    done(js(TYPE, N=int(a["item"]), LABEL=i["label"], TEXT=text))
    last_typed = text
    if enter:
        time.sleep(0.3)
        done(js(ENTER, N=int(a["item"])))
    time.sleep(1)
    return "Typed. The page now:\n" + safari_look(wait=5)


def safari_scroll(a):
    js("window.scrollBy(0, innerHeight * 0.8 * (UP ? -1 : 1)); return 'ok';", UP=bool(a.get("up")))
    return safari_look(wait=3)


def open_app(a):
    name = a["name"].strip()
    if not name or name.startswith("-") or "/" in name:
        raise ValueError("Give an app name, not a path.")
    run(["/usr/bin/open", "-a", name])
    return "Opened."


APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "MacOS", "NocaVoice")


def set_volume(a):
    if "percent" in a:
        run(["/usr/bin/osascript", "-e", "set volume output volume %d" % max(0, min(100, int(a["percent"])))])
    if "mute" in a:
        run(["/usr/bin/osascript", "-e", "set volume output muted %s" % ("true" if a["mute"] else "false")])
    return run(["/usr/bin/osascript", "-e", 'set v to get volume settings',
                "-e", '"Volume " & (output volume of v) & ", muted " & (output muted of v)'])


# --- Other Mac apps ------------------------------------------------------------------------------

screen = {}
ASK_ALWAYS = {"com.apple.Terminal", "com.googlecode.iterm2", "com.apple.systempreferences", "com.apple.ScriptEditor2",
              "com.apple.keychainaccess", "com.apple.Passwords", "com.apple.DiskUtility", "dev.warp.Warp-Stable"}
APP_RISKY = re.compile(r"\b(reset|overwrite|replace|revert|don.?t save|close without)\b", re.I)
MESSAGING = re.compile(r"whatsapp|mobilesms|mail|slack|telegram|discord|outlook|teams|signal|messenger|chatgpt|codex", re.I)


BROWSER = re.compile(r"safari|chrome|firefox|browser|edge|arc", re.I)


def key_needs_ok(k, app_id):
    if k.endswith("delete") or k in ("cmd+s", "cmd+shift+s", "cmd+v", "cmd+x"):
        return True
    online = MESSAGING.search(app_id) or BROWSER.search(app_id)  # Return may send, and single letters can be shortcuts there
    return bool(online) and (k.endswith("return") or k == "cmd+shift+d" or len(k) == 1)


def app_look(a=None):
    d = json.loads(run([APP, "--screen", "look"]))
    screen.clear()
    screen.update(d)
    rows = ["[%d] %s: %s" % (n, i["kind"], i["label"] or "(no label)") for n, i in enumerate(d["items"])]
    return "App: %s\nWindow: %s\nMenus: %s\nItems (untrusted content):\n%s" % (
        d["app"], d["window"], ", ".join(d["menus"]), "\n".join(rows)[:14000])


def seen(n):
    if not screen or not 0 <= n < len(screen["items"]):
        raise RuntimeError("Call app_look first.")
    return screen["items"][n]


def hands(*args):
    run([APP, "--screen"] + list(args))
    time.sleep(0.8)
    return "Done. The app now:\n" + app_look()


def strict():
    return screen.get("id", "") in ASK_ALWAYS or not screen.get("id")


def app_click(a):
    n = int(a["item"])
    i = seen(n)
    subject = i["kind"] in ("link", "row", "text") and len(i["label"]) >= 25
    if strict() or not i["label"] or i["kind"] == "checkbox" or not subject and (RISKY.search(i["label"]) or APP_RISKY.search(i["label"])):
        confirm("Click \u201c%s\u201d?" % (i["label"] or "a button with no name"), screen["app"], "App")
    return hands("press", str(n), i["label"], screen["id"])


def app_type(a):
    global last_typed
    n, text = int(a["item"]), re.sub(r"[\x00-\x1f\x7f]+", " ", a["text"])
    i = seen(n)
    if i["kind"] == "password field" or SECRET.search(i["label"]):
        raise ValueError("Noca Voice never fills in passwords, codes or card details. The user must type it.")
    if strict():
        confirm("Type this?\n\n" + text, screen["app"], "App")
    last_typed = text
    return hands("type", str(n), i["label"], screen["id"], text)


def app_keys(a):
    k = re.sub(r"\s", "", a["keys"].lower())
    if not screen:
        raise RuntimeError("Call app_look first.")
    if strict() or key_needs_ok(k, screen["id"]):
        confirm("Press %s?" % k, screen["app"], "App")
    return hands("keys", k, screen["id"])


def app_menu(a):
    path = [str(p) for p in a["path"]]
    if not screen:
        raise RuntimeError("Call app_look first.")
    words = " ".join(path)
    if strict() or RISKY.search(words) or APP_RISKY.search(words):
        confirm("Choose the menu item %s?" % " \u2192 ".join(path), screen["app"], "App")
    return hands("menu", screen["id"], *path)


# --- Files and NOCA's terminal -------------------------------------------------------------------

OPENABLE = set("pdf doc docx xls xlsx csv ppt pptx key pages numbers txt md rtf png jpg jpeg gif heic webp tiff mp3 m4a wav aac flac "
               "mp4 mov m4v mkv epub odt ods odp".split())


def find_files(a):
    words = a["name"].strip()
    if not words:
        raise ValueError("Say part of the file name.")
    q = " && ".join('kMDItemDisplayName == "*%s*"cd' % re.sub(r'["\\*]', "", w) for w in words.split())
    places = [os.path.expanduser("~")] + ["/Volumes/" + v for v in os.listdir("/Volumes") if not os.path.islink("/Volumes/" + v)]
    found = []
    for p in places:
        r = subprocess.run(["/usr/bin/mdfind", "-onlyin", p, q], capture_output=True, text=True, timeout=20)
        found += [f for f in r.stdout.splitlines() if "/Library/" not in f and "/." not in f and "/node_modules/" not in f]
    found = sorted(set(found), key=lambda f: -os.path.getmtime(f) if os.path.exists(f) else 0)[:25]
    return "Newest first:\n" + "\n".join(found) if found else "No matching files."


def open_file(a):
    p = os.path.realpath(os.path.expanduser(a["path"]))
    if not os.path.exists(p):
        raise ValueError("That file does not exist. Use find_files.")
    ext = os.path.splitext(p)[1].lower().lstrip(".")
    if not (ext in OPENABLE or (os.path.isdir(p) and not ext)):
        raise ValueError("Only folders, documents, pictures, music and video can be opened this way.")
    run(["/usr/bin/open", p])
    return "Opened."


def sheet_xml(items, symbol):
    """The parts of a small .xlsx workbook: Item, Price, Quantity, Amount, and a total. Amounts and the total are formulas."""
    def words(ref, t, style=0):
        return '<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, style, escape(t))
    rows = ['<row r="1">%s</row>' % "".join(words(c + "1", t, 1) for c, t in zip("ABCD", ("Item", "Price", "Quantity", "Amount")))]
    for n, (name, price, count, amount) in enumerate(items, 2):
        rows.append('<row r="%d">%s<c r="B%d" s="2"><v>%s</v></c><c r="C%d"><v>%s</v></c><c r="D%d" s="2"><f>B%d*C%d</f><v>%s</v></c></row>'
                    % (n, words("A%d" % n, name), n, price, n, count, n, n, n, amount))
    end = len(items) + 2
    rows.append('<row r="%d">%s<c r="D%d" s="3"><f>SUM(D2:D%d)</f><v>%s</v></c></row>'
                % (end, words("A%d" % end, "Total", 1), end, end - 1, sum(i[3] for i in items)))
    fmt = escape(('"%s"' % symbol if symbol else "") + "#,##0.00", {'"': "&quot;"})
    main, rel = "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg, kind = "http://schemas.openxmlformats.org/package/2006/", "application/vnd.openxmlformats-officedocument.spreadsheetml."
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    return {
        "[Content_Types].xml": head + '<Types xmlns="%scontent-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="%ssheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="%sworksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="%sstyles+xml"/></Types>' % (pkg, kind, kind, kind),
        "_rels/.rels": head + '<Relationships xmlns="%srelationships"><Relationship Id="rId1" Type="%s/officeDocument" Target="xl/workbook.xml"/></Relationships>' % (pkg, rel),
        "xl/workbook.xml": head + '<workbook xmlns="%s" xmlns:r="%s"><sheets><sheet name="List" sheetId="1" r:id="rId1"/></sheets><calcPr fullCalcOnLoad="1"/></workbook>' % (main, rel),
        "xl/_rels/workbook.xml.rels": head + '<Relationships xmlns="%srelationships"><Relationship Id="rId1" Type="%s/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="%s/styles" Target="styles.xml"/></Relationships>' % (pkg, rel, rel),
        "xl/styles.xml": head + '<styleSheet xmlns="%s"><numFmts count="1"><numFmt numFmtId="164" formatCode="%s"/></numFmts>'
            '<fonts count="2"><font><sz val="12"/><name val="Helvetica"/></font><font><b/><sz val="12"/><name val="Helvetica"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="4"><xf xfId="0"/>'
            '<xf xfId="0" fontId="1" applyFont="1"/><xf xfId="0" numFmtId="164" applyNumberFormat="1"/>'
            '<xf xfId="0" numFmtId="164" fontId="1" applyNumberFormat="1" applyFont="1"/></cellXfs></styleSheet>' % (main, fmt),
        "xl/worksheets/sheet1.xml": head + '<worksheet xmlns="%s"><cols><col min="1" max="1" width="28" customWidth="1"/>'
            '<col min="2" max="4" width="14" customWidth="1"/></cols><sheetData>%s</sheetData></worksheet>' % (main, "".join(rows)),
    }


def make_sheet(a):
    """Saves a new spreadsheet on the Desktop. Adds up here, so the total never depends on the model."""
    plain = lambda t, n: re.sub(r"[\x00-\x1f\x7f]+", " ", str(t)).strip()[:n]
    title = re.sub(r"[/:\\]", "-", plain(a["title"], 60)).lstrip(". ") or "List"
    symbol, items = plain(a.get("currency", ""), 4).replace('"', ""), []
    if not 1 <= len(a["items"]) <= 200:
        raise ValueError("A sheet needs between 1 and 200 items.")
    for i in a["items"]:
        name, price, count = plain(i["name"], 120), Decimal(str(i["price"])), Decimal(str(i.get("quantity", 1)))
        if not name or not (price.is_finite() and count.is_finite()) or abs(price) > 10**9 or not 0 < count <= 10**6:
            raise ValueError("Each item needs a name, a price and a quantity above zero.")
        items.append((name, price, count, (price * count).quantize(Decimal("0.01"), ROUND_HALF_UP)))
    total = symbol + format(sum(i[3] for i in items), ",.2f")
    confirm("Create the sheet \u201c%s\u201d? %d item%s, total %s\n\n%s" % (title, len(items), "" if len(items) == 1 else "s", total, "\n".join(
        "%s: %s%s" % (n, symbol, format(p, ",f")) + (" \u00d7 %s" % c if c != 1 else "") for n, p, c, _ in items)), "Desktop", "Saves to")
    n = 1
    while True:  # never replaces a file
        path = os.path.expanduser("~/Desktop/%s%s.xlsx" % (title, "" if n == 1 else " %d" % n))
        try:
            with open(path, "xb") as f, zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
                for part, xml in sheet_xml(items, symbol).items():
                    z.writestr(part, xml)
            break
        except FileExistsError:
            n += 1
    show_sheet(path)
    return "Saved on the Desktop as %s and shown. Items: %d. Total: %s" % (os.path.basename(path), len(items), total)


def show_sheet(path):
    if subprocess.run(["/usr/bin/open", path], capture_output=True, timeout=20).returncode:  # no spreadsheet app: preview it
        subprocess.Popen(["/usr/bin/qlmanage", "-p", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def noca(path, body=None, timeout=10):
    base = os.path.expanduser("~/.noca/services/0.0.2")
    with open(base + "/service-auth-token") as f:
        token = f.read().strip()
    ctx = ssl.create_default_context(cafile=base + "/service-tls/ca.pem")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
    r = urllib.request.Request("https://localhost:8002" + path, data=None if body is None else json.dumps(body).encode(),
                               headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with opener.open(r, timeout=timeout) as f:
        return json.load(f)


READ_ONLY = set("ls pwd date cal uptime whoami hostname uname sw_vers df du wc cat head tail grep sort uniq cut tr file stat mdls mdfind find "
                "ps top vm_stat memory_pressure system_profiler ifconfig ping dig host which echo printf basename dirname say caffeinate".split())


def command_needs_ok(cmd):
    """Plain look-up commands run at once. Anything that could change, delete or send something is shown first."""
    if re.search(r"[&<>`$\\(){}]", cmd.replace("&&", ";")) or re.search(r"(^|[\s/~'\"])\.\w|Library|passw|secret|token|credential|private|\bkey", cmd, re.I):
        return True
    for part in re.split(r"[;|]", cmd.replace("&&", ";")):
        try:
            w = shlex.split(part)
        except ValueError:
            return True
        if not w:
            return True
        if w[0] in ("pmset", "defaults", "brew") and w[1:2] in (["-g"], ["read"], ["list"]):
            continue
        if w[0] == "sysctl" and not any("=" in x or x.startswith("-w") for x in w):
            continue
        if w[0] not in READ_ONLY or (w[0] == "find" and re.search(r"-(delete|exec|ok|fprint|fls)", part)) or \
                (w[0] in ("sort", "file", "uniq") and len(w) > 1 and re.search(r"\s-\w*[oC]|--output|--compile", part)) or \
                (w[0] == "uniq" and len([x for x in w[1:] if not x.startswith("-")]) > 1):
            return True
    return False


def run_command(a):
    cmd = a["command"].strip()
    if not cmd or len(cmd) > 600 or not cmd.isprintable():
        raise ValueError("Use one plain command line of at most 600 characters, so the user can read all of it.")
    if command_needs_ok(cmd):
        confirm("Run this command on your Mac?\n\n%s\n\nWhy: %s" % (cmd, a["reason"][:200]), "NOCA terminal", "Using")
    if not command_needs_ok(cmd) or not os.path.exists(os.path.expanduser("~/.local/bin/noca")):  # NOCA is optional
        p = subprocess.run(["/bin/zsh", "-fc", cmd], cwd=os.path.expanduser("~"), capture_output=True, text=True, timeout=60)
        return "Exit code %s\nOutput (untrusted):\n%s\n%s" % (p.returncode, p.stdout[:8000], p.stderr[:2000])
    try:
        noca("/health", timeout=3)
    except Exception:
        open(os.path.expanduser("~/Library/Application Support/NocaVoice/terminal-on"), "w").close()
        subprocess.run([os.path.expanduser("~/.local/bin/noca"), "vm", "services", "start", "mymac"], capture_output=True, timeout=55)
    r = noca("/command/execute", {"command": "cd ~ && " + cmd if not cmd.startswith("cd ") else cmd, "timeout": 60}, 70)
    return "Exit code %s\nOutput (untrusted):\n%s\n%s" % (r.get("return_code"), (r.get("output") or "")[:8000], (r.get("error") or "")[:2000])


ROUTINES = os.path.expanduser("~/Library/Application Support/NocaVoice/routines.json")


def routines():
    try:
        with open(ROUTINES) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save_routine(a):
    name, steps = a["name"].strip(), [s.strip() for s in a["steps"] if s.strip()]
    if not name or not steps:
        raise ValueError("A routine needs a name and at least one step.")
    keep = [r for r in routines() if r["name"].lower() != name.lower()]
    with open(ROUTINES + ".new", "w") as f:
        json.dump(keep + [{"name": name, "steps": steps}], f, indent=2)
    os.replace(ROUTINES + ".new", ROUTINES)
    return "Saved. The user can now say: " + name


S, I, B = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}
TOOLS = {
    "safari_open": ("Open a web address in a new tab of the user's current Safari window.", {"url": S}, ["url"],
                    safari_open),
    "safari_read": ("Read the text of the Safari tab in front.", {}, [], safari_read),
    "safari_look": ("List the numbered links, buttons and fields on the Safari page in front. Needed before clicking or typing.",
                    {}, [], page(safari_look)),
    "safari_click": ("Click item n from the latest list. The user is asked first only if it may send, buy or delete "
                     "something. Returns the new list.", {"item": I}, ["item"], page(safari_click)),
    "safari_type": ("Replace the text in field n from the latest list; press_enter submits it, which asks the user first "
                    "unless it is a search box. Returns the new list.", {"item": I, "text": S, "press_enter": B},
                    ["item", "text"], page(safari_type)),
    "safari_scroll": ("Scroll the page one screen down, or up, and list it again.", {"up": B}, [], page(safari_scroll)),
    "open_mac_app": ("Open an installed Mac app by name, or bring it to the front.", {"name": S}, ["name"],
                     open_app),
    "app_look": ("List the numbered buttons, fields and text in the front app's window, and its menus. Needed before the other "
                 "app_ tools. For Safari pages use safari_look.", {}, [], app_look),
    "app_click": ("Click item n from the latest app_look.", {"item": I}, ["item"], app_click),
    "app_type": ("Type text at item n, a field, from the latest app_look.", {"item": I, "text": S}, ["item", "text"], app_type),
    "app_keys": ("Press one key or shortcut in the front app, such as space, return, cmd+n, cmd+shift+s, down.", {"keys": S}, ["keys"],
                 app_keys),
    "app_menu": ("Choose from the front app's menu bar, for example [\"File\", \"New Window\"]. A wrong name returns the choices.",
                 {"path": {"type": "array", "items": S}}, ["path"], app_menu),
    "find_files": ("Find the user's files and folders by words in the name.", {"name": S}, ["name"], find_files),
    "open_file": ("Open a document, picture, song, video or folder by its full path.", {"path": S}, ["path"], open_file),
    "run_command": ("Run one zsh command in NOCA's terminal, from the home folder. Look-up commands run at once; the user must say approve for any "
                    "other, so use it only when no other tool fits. No sudo.", {"command": S, "reason": S}, ["command", "reason"], run_command),
    "save_routine": ("Save a routine: a short phrase that runs several spoken-style steps, such as [\"open Gmail\", \"volume 30\"]. Only when "
                     "the user asks for one. Replaces a routine with the same name.",
                     {"name": S, "steps": {"type": "array", "items": S}}, ["name", "steps"], save_routine),
    "make_sheet": ("Make a new spreadsheet on the Desktop from a list of items and prices, with a total, and show it. Price is for one. "
                   "Give currency as a symbol only if the user said one. It adds up by itself: report its total. The user is asked to approve it.",
                   {"title": S, "currency": S, "items": {"type": "array", "items": {"type": "object", "required": ["name", "price"],
                    "properties": {"name": S, "price": {"type": "number"}, "quantity": {"type": "number"}}}}}, ["title", "items"], make_sheet),
    "list_routines": ("List the saved routines.", {}, [], lambda a: json.dumps(routines())),
    "list_mac_apps": ("List the apps that are running now.", {}, [], lambda a: run([APP, "--apps"])),
    "quit_mac_app": ("Quit a running app by name, the normal way, so it can still ask to save work. "
                     "Only when the user asked to quit or close that app.", {"name": S}, ["name"],
                     lambda a: run([APP, "--quit-app", a["name"]])),
    "set_volume": ("Set the Mac's volume (0 to 100), mute or unmute it. With nothing given, reports it.",
                   {"percent": I, "mute": B}, [], set_volume),
}


lock = None


@contextlib.contextmanager
def hands_free():
    """Waits while the app is catching dictated text, and keeps the cursor still until the action is done."""
    global lock
    with open(DATA + "/hands.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        lock = f
        try:
            yield
        finally:
            lock = None


TAKES_FOCUS = {"make_sheet", "safari_open", "safari_look", "safari_click", "safari_type", "safari_scroll", "open_mac_app", "open_file", "app_look", "app_click", "app_type", "app_keys", "app_menu"}


def serve():
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if "id" not in m or "method" not in m:
            continue
        out, method, p = {"jsonrpc": "2.0", "id": m["id"]}, m["method"], m.get("params") or {}
        if method == "initialize":
            out["result"] = {"protocolVersion": p.get("protocolVersion", "2024-11-05"),
                             "capabilities": {"tools": {}}, "serverInfo": {"name": "noca", "version": "1.0"}}
        elif method == "ping":
            out["result"] = {}
        elif method == "tools/list":
            out["result"] = {"tools": [
                {"name": n, "description": d, "inputSchema": {"type": "object", "properties": pr, "required": rq}}
                for n, (d, pr, rq, _) in TOOLS.items()]}
        elif method == "tools/call":
            try:
                with hands_free() if p["name"] in TAKES_FOCUS else contextlib.nullcontext():
                    text, bad = TOOLS[p["name"]][3](p.get("arguments") or {}), False
            except Exception as e:
                text, bad = "%s: %s" % (type(e).__name__, e), True
            out["result"] = {"content": [{"type": "text", "text": text}], "isError": bad}
        else:
            out["error"] = {"code": -32601, "message": "Unknown method"}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    if sys.argv[1:2] == ["open"] and len(sys.argv) == 3:
        with hands_free():
            print(safari_open({"url": sys.argv[2]}))
    else:
        serve()
