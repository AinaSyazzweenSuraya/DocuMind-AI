"""Static checks of the Compose and Docker files (no Docker needed).

Validates: Requirements 15.1, 15.8, 15.10, 18.6, 18.8
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = (ROOT / "deployment" / "docker-compose.yml").read_text(encoding="utf-8")
DOCKERFILE = (ROOT / "deployment" / "Dockerfile.backend").read_text(encoding="utf-8")
DOCKERIGNORE = (ROOT / "backend" / ".dockerignore").read_text(encoding="utf-8")


def _code_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


def _service_blocks() -> dict[str, str]:
    lines = _code_lines(COMPOSE)
    blocks: dict[str, list[str]] = {}
    in_services = False
    current = None
    for ln in lines:
        if re.match(r"^services:\s*$", ln):
            in_services = True
            continue
        if in_services and re.match(r"^\S", ln):
            break
        if in_services:
            m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", ln)
            if m:
                current = m.group(1)
                blocks[current] = []
            elif current:
                blocks[current].append(ln)
    return {k: "\n".join(v) for k, v in blocks.items()}


def _section(block: str, key: str) -> str:
    out: list[str] = []
    active = False
    for ln in block.splitlines():
        if re.match(rf"^    {key}:", ln):
            active = True
            continue
        if active and re.match(r"^    \S", ln):
            break
        if active:
            out.append(ln)
    return "\n".join(out)


def test_required_services_exist():
    services = _service_blocks()
    assert "backend" in services
    assert "qdrant" in services
    assert "ollama" in services


def test_every_published_port_is_loopback_only():
    for name, block in _service_blocks().items():
        section = _section(block, "ports")
        entries = re.findall(r"^\s+-\s*(.+?)\s*$", section, re.M)
        assert entries, f"{name} publishes no ports"
        for entry in entries:
            assert entry.strip("\"'").startswith("127.0.0.1:"), f"{name}: {entry}"


def test_qdrant_host_port_override_defaults_to_6333():
    section = _section(_service_blocks()["qdrant"], "ports")
    entries = [e.strip("\"'") for e in re.findall(r"^\s+-\s*(.+?)\s*$", section, re.M)]
    assert entries == ["127.0.0.1:${DOCUMIND_QDRANT_PORT:-6333}:6333"]
    # The backend still reaches Qdrant on the container port inside the network.
    assert "QDRANT_URL: http://qdrant:6333" in _service_blocks()["backend"]


def test_ollama_is_profile_gated_and_others_are_not():
    services = _service_blocks()
    assert re.search(r'^    profiles:\s*\["ollama"\]\s*$', services["ollama"], re.M)
    assert "profiles:" not in services["backend"]
    assert "profiles:" not in services["qdrant"]


def test_images_are_pinned():
    assert not re.search(r"image:\s*\S+:latest\b", COMPOSE)
    for image in re.findall(r"^\s+image:\s*(\S+)", COMPOSE, re.M):
        assert ":" in image, f"unpinned image {image}"


def test_named_volumes_and_no_bind_mounts():
    for name, block in _service_blocks().items():
        section = _section(block, "volumes")
        for entry in re.findall(r"^\s+-\s*(.+?)\s*$", section, re.M):
            source = entry.strip("\"'").split(":", 1)[0]
            assert not source.startswith((".", "/", "~", "$")), f"{name} bind-mounts {entry}"
            assert not re.match(r"^[A-Za-z]:", source), f"{name} bind-mounts {entry}"
    top = COMPOSE.split("\nvolumes:\n", 1)[1]
    for vol in ("documind_data", "model_cache", "qdrant_storage", "ollama_models"):
        assert re.search(rf"^  {vol}:", top, re.M)
    backend = _service_blocks()["backend"]
    assert "documind_data:/app/data" in backend


def test_offline_and_telemetry_variables_set():
    backend = _service_blocks()["backend"]
    expected = {
        "OFFLINE_MODE": '"true"',
        "HF_HUB_OFFLINE": '"1"',
        "TRANSFORMERS_OFFLINE": '"1"',
        "HF_HUB_DISABLE_TELEMETRY": '"1"',
        "QDRANT__TELEMETRY_DISABLED": '"true"',
        "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": '"True"',
    }
    for key, value in expected.items():
        assert re.search(rf"^\s+{key}:\s*{value}\s*$", backend, re.M), key
    qdrant = _service_blocks()["qdrant"]
    assert re.search(r'^\s+QDRANT__TELEMETRY_DISABLED:\s*"true"\s*$', qdrant, re.M)


def test_env_file_optional_and_no_secret_values():
    assert "../backend/.env" in COMPOSE
    assert re.search(r"required:\s*false", COMPOSE)
    pattern = re.compile(r"^\s+([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|API_KEY|APIKEY)[A-Z0-9_]*):\s*(\S.*)$")
    for ln in _code_lines(COMPOSE):
        m = pattern.match(ln)
        if m:
            assert m.group(2).strip("\"'") == "" or m.group(2).startswith("${"), ln
    assert not re.search(r"(sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|-----BEGIN)", COMPOSE + DOCKERFILE)
    assert not re.search(r"^\s*(ENV|ARG)\s+\S*(TOKEN|SECRET|PASSWORD|API_KEY)\S*=\S", DOCKERFILE, re.M)


def test_dockerfile_headless_opencv_nonroot_single_worker():
    code = "\n".join(_code_lines(DOCKERFILE))
    assert "opencv-contrib-python-headless" in code
    assert re.search(r"pip uninstall -y[^\n]*opencv-contrib-python\b", code)
    users = re.findall(r"^USER\s+(\S+)", code, re.M)
    assert users and users[-1] not in {"root", "0"}
    assert re.search(r'"--workers",\s*"1"', code)
    assert not re.search(r"--workers[ =\",]+(?!1\b)\d", code)


def test_dockerignore_excludes_secrets_and_data():
    entries = {ln.strip() for ln in _code_lines(DOCKERIGNORE)}
    assert ".env" in entries
    assert ".venv*" in entries
    assert "data/" in entries or "data" in entries
    assert "*.db" in entries
    assert "!.env.example" in entries


def test_failing_service_does_not_stop_the_others():
    """Req 15.3: no depends_on chains and no abort-on-container-exit, so one failure leaves the rest running."""
    code = "\n".join(_code_lines(COMPOSE))
    assert "depends_on" not in code
    assert "abort-on-container-exit" not in code
    assert "exit-code-from" not in code
    # The documentation tells the user Compose reports the failing service name and exit code.
    readme = (ROOT / "deployment" / "README.md").read_text(encoding="utf-8")
    assert "A failing service does not stop the others" in readme
