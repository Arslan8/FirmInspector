"""Export one FirmInspector JSON report as an interactive, offline HTML file."""
import base64
import gzip
import hashlib
import json
import zlib
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory

from .visualize_model import normalize_report


def default_output(source):
    path = Path(source)
    if path.suffix.lower() == ".gz":
        path = path.with_suffix("")
    return path.with_suffix(".html")


def write_report(input_path, output_path):
    """Read and validate the complete input before creating or replacing the HTML."""
    source, output = Path(input_path), Path(output_path)
    opener = gzip.open if source.suffix.lower() == ".gz" else open
    try:
        with opener(source, "rt", encoding="utf-8-sig") as stream:
            report = json.load(stream)
    except (EOFError, zlib.error) as error:
        raise ValueError(f"could not decompress {source.name}: {error}") from error
    return export_html(report, source, output)


def export_html(report, source, output):
    """Write the same self-contained page from a fresh or previously saved report."""
    if source.resolve() == output.resolve() or (output.exists() and output.samefile(source)):
        raise ValueError("choose a different HTML path to preserve the input")
    model = normalize_report(report, source.name)
    # This element is raw text to the HTML parser, even with type=application/json.
    # Escaping '<' prevents a report string from terminating the script element.
    payload = json.dumps(model, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")

    assets = files("firminspector").joinpath("visualizer")
    template = assets.joinpath("index.html").read_text(encoding="utf-8")
    stylesheet = "\n".join(assets.joinpath(name).read_text(encoding="utf-8")
                           for name in ("style.css", "graph.css"))
    script = "\n".join(assets.joinpath(name).read_text(encoding="utf-8")
                       for name in ("graph.js", "viewer.js"))
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    policy = (f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; "
              "img-src data:; base-uri 'none'; form-action 'none'")
    html = (template.replace("<!--FI_POLICY-->", f'<meta http-equiv="Content-Security-Policy" content="{policy}">')
            .replace("<!--FI_CSS-->", f"<style>{stylesheet}</style>")
            .replace("<!--FI_JS-->", f"<script>{script}</script>")
            .replace("<!--FI_DATA-->", f'<script id="report-data" type="application/json">{payload}</script>'))
    with TemporaryDirectory(dir=output.parent) as directory:
        pending = Path(directory) / "report.html"
        pending.write_text(html, encoding="utf-8")
        pending.replace(output)
    return output
