"""GitHub Actions 用的 Windows 打包脚本：python tools/ci_build.py

和 tools/release.py 一样打包（包含录像组件）、做安装程序、算 SHA-256，但不更新贡献者名单/CHANGELOG、
不检查提交是否干净、不写 latest.json、不做补丁包，也不上传任何发布地址。产物在 dist/：
- Evo-<版本号>-win64.zip + .sha256（免安装版，带 ffmpeg 和内置 OBS）
- Evo-<版本号>-setup.exe + .sha256（Inno Setup 7 安装程序）
- ci-build-info.txt（版本、提交、构建时间、录像组件）

前提：已装依赖和 Inno Setup 7（EVO_ISCC 或 tools/installer.py 的默认位置），并且已按 .github/workflows/build-windows.yml
准备好录像组件：先 python tools/build_ffmpeg.py（dist/ffmpeg）、python tools/obs_lite.py（dist/obs）。
"""

import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import code_path  # noqa: F401  先把 code/ 加进搜索路径
import installer
import release
from storage import APP_VERSION

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
RECORDING_FILES = (
    Path("ffmpeg") / "ffmpeg.exe",
    Path("ffmpeg") / "evo_sources.json",
    Path("obs") / "bin" / "64bit" / "obs64.exe",
    Path("obs") / "core" / "obs-websocket" / "obs-websocket.dll",
)


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout.strip()


def missing_recording(app):
    """打包结果里缺的录像组件（ffmpeg、内置 OBS 和控制插件）。"""
    return [path.as_posix() for path in RECORDING_FILES if not (Path(app) / path).is_file()]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    iscc = installer.find_iscc()
    if iscc is None:
        print("❌ 找不到 Inno Setup 7 的 ISCC.exe：先安装 Inno Setup 7，或设置 EVO_ISCC")
        return 1
    print(f"Inno Setup：{iscc}")

    print("\n[1/4] 打包 Evo（tools/build.py，含录像组件）")
    subprocess.run([sys.executable, "tools/build.py"], cwd=ROOT, check=True)
    app = release.APP
    missing = missing_recording(app)
    if missing:
        raise SystemExit("打包结果缺少录像组件（不能做成不带录像的包）：" + "、".join(missing))
    print("检查：ffmpeg 和内置 OBS 都已打进包，录像功能可用")

    print("\n[2/4] 编译登记用的小安装程序并自检")
    stub = installer.register_stub(APP_VERSION, app)
    print(f"    登记用小安装程序：Evo\\{stub.relative_to(app)}")
    release.self_check()

    print("\n[3/4] 制作免安装压缩包")
    name = f"Evo-{APP_VERSION}-win64.zip"
    target = DIST / name
    commit = git("rev-parse", "--short", "HEAD")
    if git("status", "--porcelain"):
        commit += "+改动"
    today = f"{datetime.now(timezone.utc).date():%Y-%m-%d}"
    readme = release.README.read_text(encoding="utf-8").format(version=APP_VERSION, date=today, commit=commit)
    count = release.make_zip(target, readme)
    digest = release.sha256(target)
    (DIST / f"{name}.sha256").write_text(f"{digest}  {name}\n", encoding="utf-8")
    size = target.stat().st_size
    print(f"    {target}（{count} 个文件，{size / 2**20:.1f} MB）")
    print(f"    SHA-256：{digest}")

    print("\n[4/4] 制作 exe 安装程序（Inno Setup 7）")
    setup, setup_digest = installer.build_setup(target, APP_VERSION)
    print(f"    {setup}（{setup.stat().st_size / 2**20:.1f} MB）")
    print(f"    SHA-256：{setup_digest}")

    info = DIST / "ci-build-info.txt"
    info.write_text(
        f"version={APP_VERSION}\n"
        f"commit={commit}\n"
        f"built_at={datetime.now(timezone.utc).isoformat(timespec='seconds')}\n"
        f"recording=ffmpeg+obs\n"
        f"zip={name}\n"
        f"setup={setup.name}\n",
        encoding="utf-8",
    )
    print(f"\n完成：{DIST / name}、{DIST / setup.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
