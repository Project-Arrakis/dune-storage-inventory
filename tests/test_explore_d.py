import json, unittest, sys, os
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_portal_shell as _t
Base = _t.PortalShell
KEEP = {'test_look'}


class Explore(Base):
    def test_look(self):
        page = self.open()
        page.click('[data-tab="landsraad"]')
        page.wait_for_selector("#lsb-board, #lsb-lcc", timeout=10000)
        page.wait_for_load_state("networkidle")
        print("=== PROBLEMS", self.problems)
        print("=== NOTE", page.evaluate("() => { const n = document.querySelector('#portal-note'); return n ? n.textContent : null; }"))
        print("=== TEXT", page.inner_text("#main")[:6000])
        print("=== CLASSES", page.evaluate("() => [...new Set([...document.querySelectorAll('#main [class]')].flatMap(e => [...e.classList]))].filter(c => /^lcc-(bd|hc|k|term)/.test(c)).sort().join(' ')")[:3000])
        print("=== DATA-LCB", page.evaluate("() => [...new Set([...document.querySelectorAll('#main [data-lcb]')].map(e => e.getAttribute('data-lcb') + ':' + (e.getAttribute('data-val')||e.getAttribute('data-key')||'')))].join(' | ')"))
        print("=== STATS", page.evaluate("PortalStandin.stats()"))
        print("=== VIOL", page.evaluate("window.__violations"))
        print("=== REQ", [r for r in self.requests if "maps" in r or "houses" in r][:10])


for _n in dir(Base):
    if _n.startswith('test_') and _n not in KEEP:
        setattr(Explore, _n, None)
del Base


if __name__ == "__main__":
    unittest.main()
