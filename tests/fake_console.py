"""A stand-in for a Dune console on localhost, with made-up bases and boxes."""
import json, ssl, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

KEY = "dak_test_made-up-key"

BASES = [
    {"base_id": 5, "name": "Example Base A", "map": "HaggaBasin", "owner_name": "Tester", "partition_id": 1,
     "partitionMap": "Survival_1", "shared_with": [{"name": "SomeoneElse"}], "x": 1, "y": 2, "z": 3},
    {"base_id": 6, "name": "Totem_Patent", "map": "HaggaBasin", "owner_name": "tester", "partition_id": 2,
     "partitionMap": "Survival_1"},
    {"base_id": 7, "name": "Leftover Base", "map": "HaggaBasin", "owner_name": "Tester", "partition_id": 0,
     "partitionMap": ""},
    {"base_id": 8, "name": "Neighbour Base", "map": "HaggaBasin", "owner_name": "Other", "partition_id": 1,
     "partitionMap": "Survival_1"},
]
BOXES = {
    5: [{"placeableId": "987601", "name": "Refined Out", "typeName": "Medium Storage",
         "items": [{"templateId": "Oil", "quantity": 12}]},
        {"placeableId": "987602", "name": "", "typeName": "Storage Container", "items": []}],
    6: [{"placeableId": "987603", "name": "", "typeName": "Storage Container",
         "items": [{"templateId": "Blade", "quantity": 1}]}],
}
SLOTS = {
    "987601": [{"templateId": "Oil", "quantity": 7, "qualityLevel": 0},
               {"templateId": "Oil", "quantity": 5, "qualityLevel": 0}],
    "987603": [{"templateId": "Blade", "quantity": 1, "qualityLevel": 3}],
}
TABLE = ("DIMENSION  NAME            PASSWORD\n"
         "0          Sietch Example  (unset)\n"
         "1          Sietch Sample   (set)\n")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, headers=()):
        raw = json.dumps(body).encode()
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        console = self.server.console
        console.requests.append((self.command, self.path))
        if self.headers.get("Authorization") != "Bearer " + KEY:
            return self.reply(401, {"error": "Invalid API key."})
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path in console.override:
            return self.reply(*console.override[url.path])
        if console.limit_once:
            console.limit_once = False
            return self.reply(429, {}, [("retry-after", "3")])
        if url.path == "/api/bases":  # two to a page, and no total count
            page = int(query["page"])
            return self.reply(200, {"rows": console.bases[page * 2:page * 2 + 2]})
        if url.path == "/api/sietches/dimensions":
            # row for row: the table's names belong to partitions 1 and 2
            return self.reply(200, {"exitCode": 0, "stderr": "",
                                    "stdout": "1\n2\n" if query.get("ids") else TABLE})
        parts = url.path.strip("/").split("/")
        if parts[:2] == ["api", "bases"] and parts[3] == "inventory":
            return self.reply(200, {"supported": True, "containers": BOXES.get(int(parts[2]), [])})
        if parts[:2] == ["api", "bases"] and parts[3] == "containers":
            if parts[4] not in SLOTS:
                return self.reply(200, {"supported": True, "found": False, "inventories": []})
            return self.reply(200, {"supported": True, "found": True, "inventories": [{"slots": SLOTS[parts[4]]}]})
        self.reply(404, {})

    def refuse(self):
        self.server.console.requests.append((self.command, self.path))
        self.reply(405, {})

    do_POST = do_PUT = do_PATCH = do_DELETE = refuse


class FakeConsole:
    def __init__(self, certificate=None, key_file=None):
        self.requests, self.override, self.limit_once, self.bases = [], {}, False, list(BASES)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.console = self
        self.server.handle_error = lambda *args: None
        if certificate:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certificate, key_file)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "%s://127.0.0.1:%d" % ("https" if certificate else "http", self.server.server_address[1])

    def close(self):
        self.server.shutdown()
        self.server.server_close()
