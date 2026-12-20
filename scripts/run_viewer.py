"""Local HTTP server for the Impuls R0 browser laboratory viewer (stdlib only)."""

from __future__ import annotations

import argparse
import json
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sim.grid import DEFAULT_STEPS, Circuit, _normalize_inputs  # noqa: E402
from sim.presets import list_presets  # noqa: E402
from sim.tours import list_tours  # noqa: E402

VIEWER_DIR = REPO_ROOT / "viewer"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"

STATIC_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}

MAX_POST_BYTES = 2 * 1024 * 1024


OPTIONAL_ARTIFACT_FIELDS = (
    "zones",
    "story",
    "discovered_bricks",
    "readout_windows",
    "expected_outputs",
    "expected_rule",
    "judge_demo",
    "attempt_info",
    "provenance_note",
    "cell_notes",
)


def _list_artifacts(artifacts_dir: Path) -> list[dict[str, Any]]:
    if not artifacts_dir.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for path in sorted(artifacts_dir.glob("*.json")):
        if not path.is_file():
            continue
        kind = "json"
        loadable = False
        provenance = "ARTEFAKT_EKSPERYMENTU"
        title = path.name
        attempt_info = None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if "circuit" in data and isinstance(data["circuit"], dict):
                    kind = "trace"
                    loadable = True
                elif "benchmarks" in data:
                    kind = "benchmark"
                if isinstance(data.get("provenance"), str) and data["provenance"].strip():
                    provenance = data["provenance"].strip()
                if isinstance(data.get("name"), str) and data["name"].strip():
                    title = data["name"].strip()
                if isinstance(data.get("attempt_info"), dict):
                    attempt_info = data["attempt_info"]
        except (OSError, ValueError):
            kind = "invalid"
        entry: dict[str, Any] = {
            "filename": path.name,
            "title": title,
            "provenance": provenance,
            "kind": kind,
            "loadable": loadable,
            "size_bytes": path.stat().st_size,
        }
        if attempt_info is not None:
            entry["attempt_info"] = attempt_info
        entries.append(entry)
    return entries


def _simulate_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Request body must be a JSON object.")
    circuit_raw = payload.get("circuit")
    if not isinstance(circuit_raw, dict):
        raise ValueError("Missing or invalid 'circuit' object.")

    steps = payload.get("steps", DEFAULT_STEPS)
    if not (isinstance(steps, int) and not isinstance(steps, bool) and 1 <= steps <= 2048):
        raise ValueError("Field 'steps' must be an integer between 1 and 2048.")

    engine = str(payload.get("engine", "bitboard"))
    if engine not in ("bitboard", "reference"):
        raise ValueError(f"Unsupported engine={engine!r}; expected 'bitboard' or 'reference'.")

    circuit = Circuit.from_dict(circuit_raw)
    raw_inputs = payload.get("inputs", {})
    if raw_inputs is not None and not isinstance(raw_inputs, dict):
        raise ValueError("Field 'inputs' must be a mapping of port name to 0/1 sequence.")

    norm_inputs = _normalize_inputs(circuit, raw_inputs, steps)
    result = circuit.simulate(norm_inputs, steps=steps, record_frames=True, engine=engine)
    assert result.active_frames is not None
    assert result.collision_frames is not None

    total_active = sum(len(frame) for frame in result.active_frames)
    total_collisions = sum(len(frame) for frame in result.collision_frames)
    first_collision_step = next(
        (t for t, frame in enumerate(result.collision_frames) if frame), None
    )
    output_pulse_steps = {
        name: [t for t, val in enumerate(seq) if val]
        for name, seq in result.outputs.items()
    }

    return {
        "steps": result.steps,
        "engine": engine,
        "circuit": circuit.to_dict(),
        "inputs": norm_inputs,
        "outputs": result.outputs,
        "active_frames": [[[x, y] for x, y in frame] for frame in result.active_frames],
        "collision_frames": [[[x, y] for x, y in frame] for frame in result.collision_frames],
        "stats": {
            "total_active_events": total_active,
            "total_collision_events": total_collisions,
            "first_collision_step": first_collision_step,
            "output_pulse_steps": output_pulse_steps,
        },
    }


def _make_handler(
    viewer_dir: Path,
    artifacts_dir: Path,
    *,
    quiet: bool = False,
) -> type[BaseHTTPRequestHandler]:
    class ImpulsViewerHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            if not quiet:
                super().log_message(format, *args)

        def _send_json(self, status: int, data: Any) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_static(self, rel_name: str) -> None:
            candidate = (viewer_dir / rel_name).resolve()
            viewer_root = viewer_dir.resolve()
            if viewer_root not in candidate.parents and candidate != viewer_root:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden path."})
                return
            if not candidate.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"File not found: {rel_name}"})
                return
            content_type = STATIC_CONTENT_TYPES.get(
                candidate.suffix.lower(), "application/octet-stream"
            )
            data = candidate.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path in ("/", "/index.html"):
                self._send_static("index.html")
                return
            if path in ("/style.css", "/app.js"):
                self._send_static(path.lstrip("/"))
                return
            if path == "/api/presets":
                presets_data = [spec.to_dict() for spec in list_presets()]
                self._send_json(HTTPStatus.OK, {"presets": presets_data})
                return
            if path == "/api/tours":
                tours_data = [spec.to_dict() for spec in list_tours()]
                self._send_json(HTTPStatus.OK, {"tours": tours_data})
                return
            if path == "/api/artifacts":
                self._send_json(
                    HTTPStatus.OK, {"artifacts": _list_artifacts(artifacts_dir)}
                )
                return
            if path.startswith("/api/artifacts/"):
                raw_name = unquote(path[len("/api/artifacts/") :])
                if not raw_name or "/" in raw_name or "\\" in raw_name or ".." in raw_name:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid artifact name."})
                    return
                artifact_path = (artifacts_dir / raw_name).resolve()
                if artifacts_dir.resolve() not in artifact_path.parents or not artifact_path.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Artifact not found."})
                    return
                try:
                    data = json.loads(artifact_path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST, {"error": f"Failed to parse artifact: {exc}"}
                    )
                    return
                artifact_provenance = (
                    str(data.get("provenance")).strip()
                    if isinstance(data, dict) and isinstance(data.get("provenance"), str) and data.get("provenance").strip()
                    else "ARTEFAKT_EKSPERYMENTU"
                )
                rich_meta = (
                    {k: data[k] for k in OPTIONAL_ARTIFACT_FIELDS if k in data}
                    if isinstance(data, dict)
                    else {}
                )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "filename": raw_name,
                        "provenance": artifact_provenance,
                        "meta": rich_meta,
                        "data": data,
                    },
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/api/simulate":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {parsed.path}"})
                return

            raw_len = self.headers.get("Content-Length", "0")
            try:
                content_length = int(raw_len)
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length."})
                return
            if content_length <= 0 or content_length > MAX_POST_BYTES:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Request body size must be between 1 and {MAX_POST_BYTES} bytes."},
                )
                return

            raw_body = self.rfile.read(content_length)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
                response = _simulate_payload(payload)
            except (UnicodeDecodeError, ValueError, TypeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            self._send_json(HTTPStatus.OK, response)

    return ImpulsViewerHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    viewer_dir: Path | None = None,
    artifacts_dir: Path | None = None,
    quiet: bool = False,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer without blocking."""
    handler_cls = _make_handler(
        viewer_dir if viewer_dir is not None else VIEWER_DIR,
        artifacts_dir if artifacts_dir is not None else ARTIFACTS_DIR,
        quiet=quiet,
    )
    server = ThreadingHTTPServer((host, port), handler_cls)
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Uruchamia przeglądarkowy stół laboratoryjny symulatora Impuls (R0)."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Adres nasłuchu (domyślnie 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port TCP (domyślnie 8765)")
    args = parser.parse_args(argv)

    server = create_server(host=args.host, port=args.port)
    bound_host, bound_port = server.server_address[:2]
    print(f"Impuls R0 Lab Viewer działa pod adresem: http://{bound_host}:{bound_port}/", flush=True)
    print("Naciśnij Ctrl+C, aby zatrzymać serwer.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nZatrzymywanie serwera wizualizatora...", flush=True)
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
