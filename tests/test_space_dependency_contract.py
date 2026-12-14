from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]


def test_hugging_face_space_uses_platform_managed_packages():
    requirements = (ROOT / "hf_space" / "requirements.txt").read_text(encoding="utf-8")
    package_names = {
        re.split(r"[<=>!~\[]", line.strip(), maxsplit=1)[0].lower().replace("_", "-")
        for line in requirements.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    platform_managed = {
        "gradio",
        "spaces",
        "torch",
        "fastapi",
        "uvicorn",
        "pydantic",
        "huggingface-hub",
    }
    assert not (package_names & platform_managed), (
        "Hugging Face Gradio/ZeroGPU base-image packages must not be reinstalled: "
        + ", ".join(sorted(package_names & platform_managed))
    )


def test_ci_and_project_use_the_same_spaces_sdk_version():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "aethrion.yml").read_text(encoding="utf-8")
    expected = "spaces==0.53.0"
    assert expected in pyproject
    assert expected in workflow
    assert "spaces==0.52.1" not in workflow
