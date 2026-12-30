"""Local, read-only MCP connection. The server process is bound to one project."""

import os
import re
from contextlib import contextmanager

import httpx
from mcp.server.fastmcp import FastMCP


def identifier(value):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", value):
        raise ValueError("无效编号")
    return value


def setting(name, default=None):
    """Some hosts pass an empty string or an unexpanded placeholder."""
    value = os.getenv(name, "").strip()
    if not value or "${" in value:
        if default is None:
            raise ValueError(f"缺少 {name}，请由宿主安全注入后重启连接器")
        return default
    return value


def local_port():
    value = setting("EM_LOCAL_PORT", "8000")
    if not re.fullmatch(r"[0-9]{1,5}", value) or not 1 <= int(value) <= 65535:
        raise ValueError("EM_LOCAL_PORT 必须是 1 至 65535 的整数")
    return int(value)


class ProjectReader:
    def __init__(self, client, project):
        self.client = client
        self.project = identifier(project)

    def get(self, path):
        try:
            result = self.client.get(path)
        except httpx.HTTPError:
            raise ValueError("无法连接本机 API，请检查服务与端口") from None
        if result.status_code == 401:
            raise ValueError("会话已失效，请重新授权并重启连接器")
        if result.status_code == 403:
            raise ValueError("当前会话无权访问该项目或资源")
        if not result.is_success:
            raise ValueError("资源不存在、未授权或服务不可用")
        try:
            data = result.json()
        except ValueError:
            raise ValueError("本机 API 未返回有效 JSON") from None
        if not isinstance(data, dict):
            raise ValueError("本机 API 返回格式错误")
        return data

    def check_project(self, item):
        if not isinstance(item, dict) or item.get("project_id") != self.project:
            raise ValueError("资源不存在或不属于当前项目")

    def scoped(self, path):
        item = self.get(path)
        self.check_project(item)
        return item

    def model(self, key):
        return self.scoped("models/" + identifier(key))

    def experiments(self):
        page = self.get(f"projects/{self.project}/experiments")
        for item in page["items"]:
            self.check_project(item)
        return page

    def experiment(self, key):
        return self.scoped("experiments/" + identifier(key))

    def comparison(self, key):
        self.experiment(key)
        return self.scoped(f"experiments/{key}/comparison")

    def evidence(self, key):
        self.experiment(key)
        review = self.get(f"experiments/{key}/review")
        if "project_id" in review:
            self.check_project(review)
        if review.get("experiment_id") != key:
            raise ValueError("核验证据不属于当前实验")
        return review

    def retest(self, key, plan, role, capacity):
        exp = self.experiment(key)
        if (
            plan not in {r["plan_version_id"] for r in exp["runs"]}
            or exp["status"] != "completed"
        ):
            raise ValueError("仅可复验本轮已完成的方案")
        if type(capacity) is not int or capacity < 1 or "." in role or not role.strip():
            raise ValueError("请提供有效岗位与正整数人数")
        model = self.model(exp["model_version_id"])
        config = model["plan_checks"][plan]["config"]
        previous = (model["content"]["capacities"] | config["role_capacities"]).get(
            role
        )
        if previous is None or previous == capacity:
            raise ValueError("岗位不存在或人数没有改变")
        return {
            "status": "draft",
            "requires_confirmation": True,
            "experiment_id": key,
            "proposal": {
                "base_plan_version_id": plan,
                "compare_with_source": True,
                "single_change": {
                    "path": "role_capacities." + role,
                    "old_value": previous,
                    "new_value": capacity,
                    "reason": "评估岗位人数变化",
                },
            },
        }


@contextmanager
def session():
    token = setting("EM_SESSION")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", token):
        raise ValueError("EM_SESSION 格式无效，请重新授权")
    project = setting("EM_PROJECT_ID")
    port = local_port()
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}/api/v1/",
        cookies={"em_session": token},
        trust_env=False,
        follow_redirects=False,
        timeout=30,
    ) as client:
        yield ProjectReader(client, project)


server = FastMCP("em-decision-review")


@server.tool()
def get_business_model(model_id: str) -> dict:
    """读取本项目模型及已检查的方案。"""
    with session() as s:
        return s.model(model_id)


@server.tool()
def list_experiments() -> dict:
    """列出本项目的对照实验。"""
    with session() as s:
        return s.experiments()


@server.tool()
def get_comparison(experiment_id: str) -> dict:
    """查询同一实验的方案和指标。"""
    with session() as s:
        return s.comparison(experiment_id)


@server.tool()
def get_evidence(experiment_id: str) -> dict:
    """取得逐单核查结果与证据编号。"""
    with session() as s:
        return s.evidence(experiment_id)


@server.tool()
def prepare_retest(
    experiment_id: str, plan_id: str, role_id: str, capacity: int
) -> dict:
    """只生成调整一个岗位人数的建议。需要用户在平台确认。"""
    with session() as s:
        return s.retest(experiment_id, plan_id, role_id, capacity)


if __name__ == "__main__":
    server.run(transport="stdio")
