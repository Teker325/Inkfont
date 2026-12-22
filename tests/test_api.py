"""HTTP API tests: import, edit, revisions/rollback, stale flags, security, export."""

import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import fontcore  # noqa: E402
import pipeline  # noqa: E402
import server  # noqa: E402

PUBLIC = os.path.join(ROOT, "assets", "fonts", "HersheySans.svg")
SAMPLE = os.path.join(ROOT, "samples", "personal", "Zahar.svg")


class HTTPErrorSimple(Exception):
    def __init__(self, code: int, body: bytes):
        super().__init__(f"HTTP {code}")
        self.code = code
        self.body = body


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["INKFONT_NO_UPDATE_CHECK"] = "1"
        pipeline.bootstrap_libs()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = server.App(cls.tmp.name)
        cls.use_socket = False
        cls.httpd = None
        try:
            cls.httpd = server.make_server(cls.app, "127.0.0.1", 0)
            cls.port = cls.httpd.server_address[1]
            cls.base = f"http://127.0.0.1:{cls.port}"
            cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
            cls.thread.start()
            with urllib.request.urlopen(f"{cls.base}/api/health", timeout=3) as resp:
                if resp.status == 200:
                    cls.use_socket = True
        except Exception:
            cls.use_socket = False
            if cls.httpd is not None:
                try:
                    cls.httpd.shutdown()
                    cls.httpd.server_close()
                except Exception:
                    pass
                cls.httpd = None

    @classmethod
    def tearDownClass(cls):
        if cls.httpd is not None:
            cls.httpd.shutdown()
            cls.httpd.server_close()
        cls.tmp.cleanup()

    def _raw_call(self, method: str, path: str, data: bytes = b"",
                  headers: dict | None = None) -> tuple[int, bytes]:
        hdrs = dict(headers or {})
        if self.use_socket:
            req = urllib.request.Request(
                self.base + path,
                data=data if method in ("POST", "PUT", "DELETE") else None,
                headers=hdrs,
                method=method,
            )
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    return resp.status, resp.read()
            except urllib.error.HTTPError as exc:
                return exc.code, exc.read()

        # In-process fallback when OS sandbox blocks loopback sockets
        host_hdr = hdrs.pop("Host", "127.0.0.1:8770")
        lines = [f"{method} {path} HTTP/1.1", f"Host: {host_hdr}"]
        if data:
            lines.append(f"Content-Length: {len(data)}")
        for k, v in hdrs.items():
            lines.append(f"{k}: {v}")
        raw_req = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + data

        class _Sock:
            def __init__(self, buf):
                self._r = io.BytesIO(buf)
                self._w = io.BytesIO()

            def makefile(self, mode, *a, **kw):
                return self._r if "r" in mode else self._w

            def sendall(self, b):
                self._w.write(b)

            def close(self):
                pass

        class _Srv:
            server_address = ("127.0.0.1", 8770)

        sock = _Sock(raw_req)
        server.Handler.app = self.app
        server.Handler(sock, ("127.0.0.1", 54321), _Srv())
        head, _, body = sock._w.getvalue().partition(b"\r\n\r\n")
        code = int(head.splitlines()[0].decode("utf-8", "replace").split()[1])
        return code, body

    def req(self, method: str, path: str, body=None, raw: bytes | None = None,
            headers: dict | None = None, expect_json: bool = True):
        data = b""
        hdrs = dict(headers or {})
        if raw is not None:
            data = raw
            hdrs.setdefault("Content-Type", "image/svg+xml")
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif method in ("POST", "PUT", "DELETE"):
            hdrs.setdefault("Content-Type", "application/json")
        code, resp_bytes = self._raw_call(method, path, data, hdrs)
        if code >= 400:
            raise HTTPErrorSimple(code, resp_bytes)
        return json.loads(resp_bytes.decode("utf-8")) if expect_json else resp_bytes

    def _import_sample(self, name: str = "unit.svg") -> str:
        src = SAMPLE if os.path.isfile(SAMPLE) else PUBLIC
        with open(src, "rb") as fh:
            raw = fh.read()
        res = self.req("POST", f"/api/fonts/import?name={urllib.parse.quote(name)}", raw=raw)
        return res["font"]["id"]

    def test_01_state_has_samples_and_demo(self):
        state = self.req("GET", "/api/state")
        self.assertGreaterEqual(len(state["fonts"]), 1)
        self.assertIn("capabilities", state)
        self.assertTrue(state["demo_broken"])

    def test_02_import_edit_revisions_and_rollback(self):
        fid = self._import_sample("rollback.svg")
        detail = self.req("GET", f"/api/fonts/{fid}")
        ch = detail["glyphs"][0]["char"]
        glyph = self.req("GET", f"/api/fonts/{fid}/glyph?ch={urllib.parse.quote(ch)}")["glyph"]
        orig_adv = glyph["advance"]

        # Edit glyph twice -> creates 2 revisions
        self.req("PUT", f"/api/fonts/{fid}/glyph", {
            "char": ch, "advance": orig_adv + 55, "subpaths": glyph["subpaths"],
        })
        self.req("PUT", f"/api/fonts/{fid}/glyph", {
            "char": ch, "advance": orig_adv + 110, "subpaths": glyph["subpaths"],
        })

        revs = self.req("GET", f"/api/fonts/{fid}/revisions")["revisions"]
        self.assertGreaterEqual(len(revs), 2)
        # Oldest revision holds the original state before the first edit
        oldest = revs[-1]
        restored = self.req("POST", f"/api/fonts/{fid}/revisions/restore", {"id": oldest["id"]})
        self.assertEqual(restored["font"]["id"], fid)
        after = self.req("GET", f"/api/fonts/{fid}/glyph?ch={urllib.parse.quote(ch)}")["glyph"]
        self.assertAlmostEqual(after["advance"], orig_adv, places=1)

    def test_03_public_ttf_variants_and_stale_rebuild_flags(self):
        with open(PUBLIC, "rb") as fh:
            raw = fh.read()
        fid = self.req("POST", "/api/fonts/import?name=hershey.svg", raw=raw)["font"]["id"]

        # Build variants on HersheySans (curves + Latin letters)
        vres = self.req("POST", f"/api/fonts/{fid}/variants")
        self.assertGreater(vres["letters"], 40)
        self.assertTrue(vres["meta"]["has_variants"])
        self.assertFalse(vres["meta"]["variants_stale"])
        self.assertFalse(vres["meta"]["needs_rebuild"])

        # Build TTF on HersheySans if fontTools is available
        has_ttf = bool(self.app.caps.get("ttf"))
        if has_ttf:
            tres = self.req("POST", f"/api/fonts/{fid}/ttf", {"name": "Hershey Unit", "pen_mm": 0.45})
            self.assertTrue(tres["font"]["has_ttf"])
            self.assertFalse(tres["font"]["ttf_stale"])

        # Modify a glyph -> font must be marked as needing rebuild!
        g = self.req("GET", f"/api/fonts/{fid}/glyph?ch=A")["glyph"]
        edit_res = self.req("PUT", f"/api/fonts/{fid}/glyph", {
            "char": "A", "advance": g["advance"] + 10, "subpaths": g["subpaths"],
        })
        meta_after = edit_res["meta"]
        self.assertTrue(meta_after["variants_stale"])
        self.assertTrue(meta_after["needs_rebuild"])
        if has_ttf:
            self.assertTrue(meta_after["ttf_stale"])

        # Rebuilding clears the stale flags
        vres2 = self.req("POST", f"/api/fonts/{fid}/variants")
        self.assertFalse(vres2["meta"]["variants_stale"])
        if has_ttf:
            tres2 = self.req("POST", f"/api/fonts/{fid}/ttf", {"name": "Hershey Unit"})
            self.assertFalse(tres2["font"]["ttf_stale"])
            self.assertFalse(tres2["font"]["needs_rebuild"])

    def test_04_export_zip_compatible_with_doc2pen(self):
        fid = self._import_sample("Мой: шрифт/тест.svg")
        self.req("POST", f"/api/fonts/{fid}/rename", {"name": "Мой: шрифт/тест"})
        self.req("POST", f"/api/fonts/{fid}/variants")
        zip_bytes = self.req("GET", f"/api/fonts/{fid}/file?kind=zip", expect_json=False)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            names = zf.namelist()
            # No colons or nested directories from '/' in name
            for n in names:
                self.assertNotIn(":", n)
                self.assertNotIn("/", n)
            svgs = [n for n in names if n.endswith(".svg") and not n.startswith("alphabet-")]
            vars_files = [n for n in names if n.endswith(".variants.json")]
            self.assertEqual(len(svgs), 1)
            self.assertEqual(len(vars_files), 1)
            self.assertEqual(os.path.splitext(svgs[0])[0] + ".variants.json", vars_files[0])

    def test_05_duplicate_ops_proof_and_delete(self):
        fid = self._import_sample("ops.svg")
        copy = self.req("POST", f"/api/fonts/{fid}/duplicate", {"name": "Unit copy"})["font"]
        self.assertNotEqual(copy["id"], fid)
        self.assertEqual(copy["source"], "копия")
        self.req("POST", f"/api/fonts/{copy['id']}/delete")
        with self.assertRaises(HTTPErrorSimple) as ctx:
            self.req("GET", f"/api/fonts/{copy['id']}")
        self.assertEqual(ctx.exception.code, 404)

        self.req("POST", f"/api/fonts/{fid}/op", {"op": "recalc_advances"})
        proof = self.req("POST", f"/api/fonts/{fid}/proof", {"text": "Hello 123", "page": 1})
        self.assertIn("<svg", proof["svg"])

    def test_06_export_to_path_and_security_guards(self):
        fid = self._import_sample("sec.svg")
        # Inside data_dir is allowed for local unit testing
        target = os.path.join(self.tmp.name, "saved.svg")
        res = self.req("POST", "/api/export-file",
                       {"path": target, "url": f"/api/fonts/{fid}/file?kind=svg"})
        self.assertTrue(res["ok"])
        self.assertGreater(os.path.getsize(target), 100)

        # Unapproved path outside data_dir must be rejected with 403
        outside = os.path.abspath(os.path.join(self.tmp.name, "..", "unapproved_inkfont_test.svg"))
        with self.assertRaises(HTTPErrorSimple) as ctx_out:
            self.req("POST", "/api/export-file", {"path": outside, "content": "<svg/>"})
        self.assertEqual(ctx_out.exception.code, 403)

        # Cross-origin POST must be rejected with 403
        with self.assertRaises(HTTPErrorSimple) as ctx_cors:
            self.req("POST", "/api/export-file",
                     {"path": target, "content": "evil"},
                     headers={"Origin": "https://evil.example"})
        self.assertEqual(ctx_cors.exception.code, 403)

        # DNS-rebinding Host must be rejected with 403
        code_host, _ = self._raw_call("GET", "/api/state", headers={"Host": "attacker.example"})
        self.assertEqual(code_host, 403)

        # Simple CORS text/plain JSON POST must be rejected with 403
        code_tp, _ = self._raw_call(
            "POST", f"/api/fonts/{fid}/delete",
            b"{}", {"Content-Type": "text/plain"},
        )
        self.assertEqual(code_tp, 403)

    def test_07_error_codes_ligatures_and_last_glyph_guard(self):
        # Invalid JSON -> 400 (not 500)
        code_bad, _ = self._raw_call(
            "POST", "/api/repair", b"{invalid", {"Content-Type": "application/json"}
        )
        self.assertEqual(code_bad, 400)

        # Non-existent specimen PDF -> 404 (not 500 TypeError)
        code_spec, _ = self._raw_call("GET", "/api/specimens/spec-00000000/pdf")
        self.assertEqual(code_spec, 404)

        # Single-glyph font cannot delete its only glyph, and ligature 'fi' can be saved
        f = fontcore.Font(family="One")
        f.glyphs["А"] = fontcore.Glyph("А", "uni0410", 500, [fontcore.SubPath([(0, 0), (100, 100)])])
        fid = self.app.store.create_font(f, name="One")["id"]

        with self.assertRaises(HTTPErrorSimple) as ctx_last:
            self.req("POST", f"/api/fonts/{fid}/op", {"op": "delete_glyph", "char": "А"})
        self.assertEqual(ctx_last.exception.code, 400)

        # Save ligature 'fi'
        lig_res = self.req("PUT", f"/api/fonts/{fid}/glyph", {
            "char": "fi", "advance": 520, "subpaths": [{"points": [[0, 0], [120, 400]], "closed": False}],
        })
        self.assertEqual(lig_res["glyph"]["char"], "fi")

    def test_08_rapid_revisions_never_delete_indexed_files(self):
        f = fontcore.Font(family="Rapid")
        f.glyphs["а"] = fontcore.Glyph("а", "uni0430", 500, [fontcore.SubPath([(0, 0), (80, 80)])])
        fid = self.app.store.create_font(f, name="Rapid")["id"]
        for i in range(22):
            self.app.store.save_font(fid, f, f"step-{i}")
        revs = self.app.store.list_revisions(fid)
        self.assertEqual(len(revs), 14)
        rev_dir = os.path.join(self.app.store.font_dir(fid), "revisions")
        for r in revs:
            self.assertTrue(os.path.isfile(os.path.join(rev_dir, r["file"])))

    def test_09_reject_nan_and_infinity_in_json_api(self):
        fid = self._import_sample("nan_guard.svg")
        for bad_json in (
            b'{"op":"recalc_advances","side":NaN}',
            b'{"op":"recalc_advances","side":Infinity}',
            b'{"op":"recalc_advances","side":1e309}',
            b'{"op":"simplify","eps":-Infinity}',
        ):
            code, _ = self._raw_call(
                "POST", f"/api/fonts/{fid}/op", bad_json,
                {"Content-Type": "application/json"},
            )
            self.assertEqual(code, 400)

    def test_10_from_ttf_conversion_and_qa_artifacts(self):
        if not self.app.caps.get("from_ttf"):
            self.skipTest("from_ttf capability unavailable")
        # Build a tiny real TTF from HersheySans first, then convert it back via /api/from-ttf
        with open(PUBLIC, "rb") as fh:
            raw = fh.read()
        fid = self.req("POST", "/api/fonts/import?name=hs_src.svg", raw=raw)["font"]["id"]
        self.req("POST", f"/api/fonts/{fid}/ttf", {"name": "MiniTTF", "pen_mm": 0.45})
        ttf_bytes = self.req("GET", f"/api/fonts/{fid}/file?kind=ttf", expect_json=False)
        up = self.req(
            "POST", "/api/uploads?name=MiniTTF.ttf&kind=ttf",
            raw=ttf_bytes, headers={"Content-Type": "font/ttf"},
        )["upload"]
        job = self.req("POST", "/api/from-ttf", {
            "upload_id": up["id"], "family": "MiniLine", "charset": "lat",
            "build_ttf": False, "make_variants": False,
        })["job"]
        import time
        for _ in range(240):
            cur = self.req("GET", f"/api/jobs/{job['id']}?from=0")["job"]
            if cur["status"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.25)
        self.assertEqual(cur["status"], "done", cur.get("error"))
        new_fid = cur["result"]["font"]["id"]
        qa_png = self.req("GET", f"/api/fonts/{new_fid}/file?kind=ttf-qa", expect_json=False)
        self.assertTrue(qa_png.startswith(b"\x89PNG"))
        rep_bytes = self.req("GET", f"/api/fonts/{new_fid}/file?kind=ttf-report", expect_json=False)
        rep = json.loads(rep_bytes.decode("utf-8"))
        self.assertGreater(rep["summary"]["converted"], 20)

    def test_11_specimen_custom_groups(self):
        st = self.req("GET", "/api/state")
        gids = [g["id"] for g in st.get("specimen_groups") or []]
        for must in ("cyrillic", "latin", "digits_punct", "ascii_ext", "greek", "arrows", "superscripts", "subscripts", "math", "typography"):
            self.assertIn(must, gids)
        if not self.app.caps.get("specimen"):
            self.skipTest("specimen capability unavailable")
        job = self.req("POST", "/api/specimens", {
            "name": "Химия тест",
            "groups": ["greek", "arrows", "superscripts", "subscripts", "math", "ascii_ext", "typography"],
        })["job"]
        import time
        for _ in range(120):
            cur = self.req("GET", f"/api/jobs/{job['id']}?from=0")["job"]
            if cur["status"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.2)
        self.assertEqual(cur["status"], "done", cur.get("error"))
        spec = cur["result"]["specimen"]
        self.assertEqual(spec["pages"], 9)
        self.assertGreaterEqual(spec["chars"], 140)
        self.assertIn("greek", spec.get("groups", []))
        # Verify map.json contains chemistry symbols
        raw_map = self.req("GET", f"/api/specimens/{spec['id']}/map", expect_json=False)
        mdata = json.loads(raw_map.decode("utf-8"))
        chars = [ch for p in mdata["pages"] for ch in p.get("chars", [])]
        for ch in ("Δ", "Σ", "ρ", "φ", "⇄", "→", "⁰", "²", "⁺", "⁻", "₂", "ₐ", "≈", "≠", "∠", "°", "•"):
            self.assertIn(ch, chars)

    def test_12_slant_font_and_single_glyph_api(self):
        fid = self._import_sample("slant_api.svg")
        detail = self.req("GET", f"/api/fonts/{fid}")
        ch = next(g["char"] for g in detail["glyphs"] if g["char"].strip() and g.get("d"))
        q = urllib.parse.quote(ch)
        g_before = self.req("GET", f"/api/fonts/{fid}/glyph?ch={q}")["glyph"]
        # Slant whole font
        res = self.req("POST", f"/api/fonts/{fid}/op", {"op": "slant", "angle": 12})
        self.assertGreater(res["result"]["changed"], 10)
        self.assertEqual(res["result"]["angle"], 12.0)
        g_after = self.req("GET", f"/api/fonts/{fid}/glyph?ch={q}")["glyph"]
        self.assertNotEqual(g_before["subpaths"][0]["points"], g_after["subpaths"][0]["points"])
        # Slant single glyph back
        res_one = self.req("POST", f"/api/fonts/{fid}/op", {"op": "slant", "angle": -12, "chars": [ch]})
        self.assertEqual(res_one["result"]["changed"], 1)
        # Out-of-range angle rejected with 400
        with self.assertRaises(HTTPErrorSimple) as ctx:
            self.req("POST", f"/api/fonts/{fid}/op", {"op": "slant", "angle": 80})
        self.assertEqual(ctx.exception.code, 400)

    def test_13_update_check_and_edition(self):
        self.assertGreater(server.parse_version("v1.0.2"), server.parse_version("1.0.1"))
        self.assertEqual(server.parse_version("v1.0.1"), server.parse_version("1.0.1"))
        self.assertLess(server.parse_version("1.0.1"), server.parse_version("1.1.0"))
        st = self.req("GET", "/api/state")
        self.assertIn(st.get("edition"), ("public", "personal"))
        self.assertIn("update", st)
        upd = self.req("GET", "/api/update")
        self.assertIn(upd.get("edition"), ("public", "personal"))
        self.assertIn("available", upd.get("update", {}))


if __name__ == "__main__":
    unittest.main()
