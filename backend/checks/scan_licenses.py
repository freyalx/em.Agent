"""Build the direct dependency inventory from installed wheels and the npm lock."""

import json
import os
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[2]


def packages(file):
    for line in file.read_text(encoding="utf8").splitlines():
        line = line.partition("#")[0].strip()
        if line.startswith("-r "):
            yield from packages(file.parent / line[3:].strip())
        elif line:
            yield Requirement(line)


def metadata(name):
    dist = distribution(name)
    meta = dist.metadata
    license_id = meta.get("License-Expression") or meta.get("License")
    source = "wheel METADATA"
    if not license_id or len(license_id) > 80:
        text = dist.read_text("LICENSE") or ""
        if "Apache License" in text and "Version 2.0" in text:
            license_id = "Apache-2.0"
            source = "wheel LICENSE"
        else:
            license_id = "待核实"
    return dist.version, license_id, source


def scan():
    lines = [
        "# 直接依赖许可证清单草稿",
        "",
        "按已安装的竞赛环境与前端锁文件生成，含开发工具。范围仅为直接依赖，未覆盖传递依赖、SDK 自带资源、模型或外部服务条款。打包前请逐项核查随附许可和署名要求。",
        "",
        "|范围|依赖|实际版本|许可标识|依据|",
        "|---|---|---|---|---|",
    ]
    for req in packages(ROOT / "backend/requirements-competition.txt"):
        ver, license_id, source = metadata(req.name)
        if ver not in req.specifier:
            raise ValueError(f"版本与要求不符 {req.name}")
        name = str(req).split("==")[0]
        lines.append(f"|后端|{name}|{ver}|{license_id}|{source}|")
    driver = os.environ["EM_SOCIETY_PYTHON"]
    raw = subprocess.check_output(
        [driver, "-I", str(Path(__file__).resolve()), "--sdk"], text=True
    )
    ver, license_id, source = json.loads(raw)
    lines.append(f"|独立仿真环境|agentsociety2|{ver}|{license_id}|{source}|")
    front = ROOT / "frontend"
    manifest = json.loads((front / "package.json").read_text())
    lock = json.loads((front / "package-lock.json").read_text())["packages"]
    for key, group in [("dependencies", "前端"), ("devDependencies", "构建与测试")]:
        if manifest[key] != lock[""][key]:
            raise ValueError("前端锁文件与清单不符")
        for name in manifest[key]:
            item = lock["node_modules/" + name]
            lines.append(
                f"|{group}|{name}|{item['version']}|{item.get('license', '待核实')}|package-lock.json|"
            )
    lines.extend(
        [
            "",
            "在项目根目录配置 EM_SOCIETY_PYTHON 后，用竞赛 API 环境执行 `python backend/checks/scan_licenses.py`。Python extras 以主发行包列示，具体二进制组件和传递依赖另行复核。",
        ]
    )
    (ROOT / "docs/third_party_licenses.md").write_text(
        "\n".join(lines) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--sdk"]:
        print(json.dumps(metadata("agentsociety2")))
    else:
        scan()
