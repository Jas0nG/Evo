"""Windows Actions 打包（含录像组件）的配置检查：

- .github/workflows/build-windows.yml：build/github_action 推送或手动触发，windows-latest，Python 3.13 + requirements-dev，
  在 MSYS2 里跑 tools/build_ffmpeg.py 编译精简 ffmpeg，下载并校验 OBS Studio 33.0.1 便携版后跑 tools/obs_lite.py，
  装 Inno Setup 7.1.1（校验 SHA-256），跑本测试后用 tools/ci_build.py 生成 zip/setup/SHA-256/构建信息并上传 artifact
- tools/build.py 默认 WITH_FFMPEG = "all"：打包包含录像用的 ffmpeg 和内置 OBS
- ci_build 发现包里缺录像组件（ffmpeg、obs、控制插件）会停下；只打包不写 latest.json，构建信息标 recording=ffmpeg+obs

运行：python tests/test_windows_build.py
"""

import atexit
import ctypes
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

import mimetypes  # noqa: F401  要在 winreg 桩之前导入：否则 mimetypes 会以为 Linux 上也有 Windows 注册表
if sys.platform != "win32":
    if not hasattr(ctypes, "WinDLL"):
        ctypes.WinDLL = mock.MagicMock(return_value=mock.MagicMock())
    if not hasattr(ctypes, "WINFUNCTYPE"):
        ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
    if not hasattr(ctypes, "windll"):
        ctypes.windll = mock.MagicMock()
    sys.modules.setdefault("winreg", mock.MagicMock())
    sys.modules.setdefault("msvcrt", mock.MagicMock())
    sys.modules.setdefault("winsound", mock.MagicMock())

import yaml

ROOT = Path(__file__).resolve().parent.parent
CODE = ROOT / "code"
TOOLS = ROOT / "tools"
for _path in (CODE, TOOLS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# 不碰开发机的数据文件夹
TEMP = Path(tempfile.mkdtemp(prefix="evo-windows-build-test-"))
atexit.register(shutil.rmtree, TEMP, ignore_errors=True)
os.environ["EVO_DATA_DIR"] = str(TEMP)
os.environ.pop("EVO_CAPTURES_DIR", None)
os.environ["EVO_VIDEOCONFIG"] = str(TEMP / "videoconfig.txt")
os.environ["EVO_MIRRORCHYAN_URL"] = "http://127.0.0.1:9/api/resources/Evo/latest"

import build
import ci_build
from storage import APP_VERSION

OBS_ZIP_SHA256 = "0d9436451c2d772b33428e3fdae9776f071895c335de17283176306fb72651d3"
INNO_SETUP_SHA256 = "8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0"


def report(checks):
    for text, ok in checks.items():
        print(f"  {'✅' if ok else '❌'} {text}")
    return all(checks.values())


def read_workflow():
    raw = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    on = data.get("on", data.get(True, {}))
    job = (data.get("jobs") or {}).get("build") or {}
    steps = job.get("steps") or []
    uses = [str(step["uses"]) for step in steps if isinstance(step, dict) and step.get("uses")]
    return raw, data, on, job, steps, uses


def test_workflow():
    raw, data, on, job, steps, uses = read_workflow()
    actions_pinned = all("@ " not in u and "@" in u and len(u.rsplit("@", 1)[1].split()[0]) == 40 for u in uses)
    return {
        "workflow 支持手动触发和 build/github_action 推送，跑在 windows-latest 且有足够超时": (
            "workflow_dispatch" in on and "push" in on
            and (on.get("push") or {}).get("branches") == ["build/github_action"]
            and job.get("runs-on") == "windows-latest"
            and isinstance(job.get("timeout-minutes"), int) and job["timeout-minutes"] >= 60),
        "workflow 用 Python 3.13 和 requirements-dev": (
            'python-version: "3.13"' in raw and "requirements-dev.txt" in raw),
        "workflow 用 MSYS2 编译精简 ffmpeg（build_ffmpeg.py）": (
            "MSYS2_ROOT" in raw and "pacman -Syu" in raw and "python tools/build_ffmpeg.py" in raw),
        "workflow 下载校验 OBS Studio 33.0.1 便携版并做精简 OBS（obs_lite.py）": (
            "OBS-Studio-33.0.1-Windows-x64.zip" in raw and OBS_ZIP_SHA256 in raw
            and "python tools/obs_lite.py" in raw and "--src" in raw),
        "workflow 安装 Inno Setup 7.1.1（校验 SHA-256）并用 ci_build 打包": (
            "innosetup-7.1.1-x64.exe" in raw and INNO_SETUP_SHA256 in raw
            and "python tools/ci_build.py" in raw),
        "workflow 上传 zip、setup.exe、SHA-256 和构建信息 artifact，引用 action 都钉了 commit": (
            any("actions/upload-artifact@" in u for u in uses) and actions_pinned
            and "dist/Evo-*-win64.zip" in raw and "dist/Evo-*-setup.exe" in raw
            and "dist/ci-build-info.txt" in raw),
        "workflow 只读 contents，不引用 secrets 或 pull_request_target": (
            data.get("permissions") == {"contents": "read"}
            and "secrets." not in raw and "pull_request_target" not in raw),
        "tools/build.py 默认打包录像组件（WITH_FFMPEG = 'all'）": build.WITH_FFMPEG == "all",
    }


def test_ci_build():
    out = {}
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        empty = base / "empty"
        empty.mkdir()
        out["缺录像组件时 missing_recording 会列出缺的文件"] = (
            len(ci_build.missing_recording(empty)) == len(ci_build.RECORDING_FILES))
        filled = base / "filled"
        for rel in ci_build.RECORDING_FILES:
            (filled / rel).parent.mkdir(parents=True, exist_ok=True)
            (filled / rel).write_bytes(b"x")
        out["ffmpeg 和内置 OBS 都在时 missing_recording 为空"] = ci_build.missing_recording(filled) == []

    with tempfile.TemporaryDirectory() as td:
        dist = Path(td) / "dist"
        app = dist / "Evo"
        for rel in ci_build.RECORDING_FILES:
            (app / rel).parent.mkdir(parents=True, exist_ok=True)
            (app / rel).write_bytes(b"x")

        def fake_make_zip(target, _readme):
            target.write_bytes(b"zip")
            return 3

        def fake_build_setup(_target, _version):
            setup = dist / f"Evo-{APP_VERSION}-setup.exe"
            setup.write_bytes(b"setup")
            (dist / f"{setup.name}.sha256").write_text(f"{'a' * 64}  {setup.name}\n", encoding="utf-8")
            return setup, "a" * 64

        def fake_register_stub(_version, root):
            stub = Path(root) / "_internal" / "setup" / "Evo-register.exe"
            stub.parent.mkdir(parents=True, exist_ok=True)
            stub.write_bytes(b"stub")
            return stub

        with mock.patch.object(ci_build.installer, "find_iscc", return_value=Path(td) / "ISCC.exe"), \
                mock.patch.object(ci_build.subprocess, "run") as run_build, \
                mock.patch.object(ci_build.release, "APP", app), \
                mock.patch.object(ci_build, "DIST", dist), \
                mock.patch.object(ci_build, "git", side_effect=lambda *a: "abc123" if a[:1] == ("rev-parse",) else ""), \
                mock.patch.object(ci_build.installer, "register_stub", side_effect=fake_register_stub), \
                mock.patch.object(ci_build.release, "self_check") as self_check, \
                mock.patch.object(ci_build.release, "make_zip", side_effect=fake_make_zip), \
                mock.patch.object(ci_build.release, "sha256", return_value="b" * 64), \
                mock.patch.object(ci_build.installer, "build_setup", side_effect=fake_build_setup):
            rc = ci_build.main()
        info = (dist / "ci-build-info.txt").read_text(encoding="utf-8") if (dist / "ci-build-info.txt").is_file() else ""
        out["ci_build 生成 zip/setup/SHA-256/构建信息并标 recording=ffmpeg+obs"] = (
            rc == 0 and run_build.called and self_check.called
            and (dist / f"Evo-{APP_VERSION}-win64.zip.sha256").is_file()
            and "version=" + APP_VERSION in info and "recording=ffmpeg+obs" in info
            and not (dist / "latest.json").exists())
    return out


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("Windows Actions 打包（含录像组件：workflow、build.py、ci_build）")
    checks = {}
    checks.update(test_workflow())
    checks.update(test_ci_build())
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
