import json, unittest, sys, os
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_portal_shell as _t
Base = _t.PortalShell
KEEP = {'test_look'}


class Explore(Base):
    def test_look(self):
        page = self.open()
        page.click('[data-tab="landsraad"]')
        page.wait_for_selector(".lcc-bd-cell", timeout=10000)
        page.wait_for_load_state("networkidle")
        one = lambda t: " | ".join(x.strip() for x in t.replace("
", " | ").split(" | ") if x.strip())[:1400]
        def show(tag, v):
            print("@@ " + tag + ": " + str(v).replace("
", " / ")[:1400])
        show("problems", self.problems)
        show("note", page.evaluate("() => { const n = document.querySelector('#portal-note'); return n ? n.parentElement.id + ' ' + n.textContent.slice(0, 60) : null; }"))
        show("cells", page.evaluate("() => document.querySelectorAll('.lcc-bd-cell').length"))
        show("header", page.evaluate("() => (document.querySelector('.lcc-bd-headlines') || document.body).innerText"))
        show("term", page.evaluate("() => { const t = document.querySelector('.lcc-bd-termslot'); return t ? t.innerText : 'no term slot'; }"))
        show("cell12", page.evaluate("() => document.querySelectorAll('.lcc-bd-cell')[12].innerText"))
        show("buttons", page.evaluate("() => [...document.querySelectorAll('#main button')].map(b => (b.getAttribute('data-lcb') || '') + ':' + b.textContent.trim().slice(0, 18)).slice(0, 40).join(' ; ')"))
        page.click('.lcc-bd-cell:nth-child(5) [data-lcb="sel"]')
        page.wait_for_timeout(500)
        show("inspector", page.evaluate("() => document.querySelector('.lcc-bd-insp').innerText"))
        show("peek wallach", page.evaluate("() => { const c = [...document.querySelectorAll('.lcc-bd-cell')].find(x => /wallach/i.test(x.innerText)); return c ? c.innerHTML.length + ' ' + (c.querySelector('.pop') ? 'pop' : 'nopop') + ' ' + [...c.querySelectorAll('img')].map(i => i.getAttribute('src')).join(',') : 'none'; }"))
        page.click('button[data-lcb="filter"][data-val="left"]')
        page.wait_for_timeout(300)
        show("left", page.evaluate("() => document.querySelectorAll('.lcc-bd-cell:not([hidden]):not(.dim)').length + ' of ' + document.querySelectorAll('.lcc-bd-cell').length"))
        show("viol", page.evaluate("window.__violations"))
        show("requests", [r.split("/", 3)[-1] for r in self.requests if "maps" in r])
        show("problems2", self.problems)


for _n in dir(Base):
    if _n.startswith('test_') and _n not in KEEP:
        setattr(Explore, _n, None)
del Base


if __name__ == "__main__":
    unittest.main()
