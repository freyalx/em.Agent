"""Isolated AgentSociety 2 runner. No application imports, model keys or code from input.

The SDK dispatches active agents, reconstructs role workspaces and advances its
clock. Our environment routes arrivals and handovers. Each staffed role owns its
own earliest-available queue. Business times are minutes, SDK ticks are seconds.
"""

import asyncio
import heapq
import inspect
import json
import math
import random
import sys
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from itertools import count
from pathlib import Path

START = datetime(2000, 1, 1, tzinfo=UTC)


def write(path, payload):
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf8"
    )
    temp.replace(path)


def first_slot(calendar, earliest, minutes):
    """One non-interruptible job must fit in a single staffed interval."""
    if not calendar:
        return earliest
    for start, end in calendar["windows"]:
        begin = max(earliest, start)
        if begin + minutes <= end + 1e-9:
            return begin
    raise ValueError("后续排班不足以完成任务，请补充可连续办理的工作时段")


def available_after_backlog(calendar, people):
    if not calendar:
        return 0.0
    remaining = calendar.get("opening_load_minutes", 0)
    for i, (start, end) in enumerate(calendar["windows"]):
        n = calendar["staffing"][i] if calendar.get("staffing") else people
        if remaining <= n * (end - start):
            return start + remaining / n
        remaining -= n * (end - start)
    raise ValueError("排班时间不足以处理期初积压")


def reserve(state, calendar, ready, minutes):
    """Each non-interruptible job reserves one place in one staffed interval."""
    workers = state["workers"]
    if not calendar or not calendar.get("staffing"):
        begin = first_slot(calendar, max(workers[0], ready), minutes)
        heapq.heapreplace(workers, begin + minutes)
        return begin
    # A separate heap per window avoids carrying extra workers into the next shift.
    for index, (start, stop) in enumerate(calendar["windows"]):
        if stop < ready + minutes - 1e-9:
            continue
        bookings = state.setdefault("bookings", {}).setdefault(str(index), [])
        full = len(bookings) >= calendar["staffing"][index]
        begin = max(ready, workers[0], start, bookings[0] if full else 0)
        if begin + minutes <= stop + 1e-9:
            if full:
                heapq.heapreplace(bookings, begin + minutes)
            else:
                heapq.heappush(bookings, begin + minutes)
            return begin
    raise ValueError("分时排班不足，请补充后续在岗时段")


class Department:
    """Role controller for a pool of humans, or the AI drafting service."""

    @classmethod
    def create(cls, workspace, profile, config):
        workspace.mkdir(exist_ok=False, parents=True)
        write(
            workspace / "role.json",
            {
                "id": profile["id"],
                "name": profile["name"],
                "ai": config["ai"],
                "workers": [config["available"]] * config["capacity"],
                "handled": 0,
            },
        )

    @classmethod
    async def from_workspace(cls, workspace, proxy):
        agent = cls()
        agent.state = json.loads((workspace / "role.json").read_text(encoding="utf8"))
        agent.env = proxy.env
        return agent

    async def to_workspace(self, workspace):
        write(workspace / "role.json", self.state)

    async def close(self):
        self.env = None

    async def step(self, tick, t):
        env, state = self.env, self.state
        for at, job, review_index in env.take(state["id"], t + timedelta(seconds=tick)):
            state["handled"] += 1
            item = job["item"]
            if state["ai"]:
                minutes = item["base_ai_minutes"]
                begin = max(env.ai_slots[0], at) if env.ai_slots else at
                end = begin + minutes
                if env.ai_slots:
                    heapq.heapreplace(env.ai_slots, end)
                cost = item["ai_cost"]
                if cost is None:
                    cost = env.units["default_ai_unit_cost"]
                env.emit(
                    job,
                    end,
                    "ai_processed",
                    actor_type="ai",
                    ai_cost=cost,
                    wait_minutes=begin - at,
                    work_minutes=minutes,
                    outcome="rework" if job["redo"] else "pending",
                )
                if job["redo"]:
                    env.emit(job, end, "rework_triggered", outcome="rework")
                    if job["retries"]:
                        job["redo"] = job["retries"].pop(0)
                        env.schedule(job, end, None, -1)
                        continue
                    env.emit(
                        job,
                        end,
                        "handoff_to_human",
                        outcome="escalated",
                        actor_role_id=item["owner"],
                    )
                    env.schedule(job, end, item["owner"], -1)
                    continue
            else:
                reviewer = review_index >= 0
                minutes = item["review_minutes" if reviewer else "base_human_minutes"]
                ready = at if reviewer else at + env.intake_delay
                begin = reserve(state, env.calendars.get(state["name"]), ready, minutes)
                end = begin + minutes
                wage = env.units["human_hourly_cost"]
                env.emit(
                    job,
                    end,
                    "review_completed" if reviewer else "human_processed",
                    actor_type="human",
                    actor_role_id=state["name"],
                    wait_minutes=begin - at,
                    work_minutes=minutes,
                    human_ops=1,
                    human_cost=None if wage is None else minutes * wage / 60,
                    metadata=(
                        {"rule": job["reviews"][review_index]["name"]}
                        if reviewer
                        else {}
                    ),
                )
            env.after(job, end, review_index + 1)


class BusinessEnvironment:
    """AgentSociety in-process router with deterministic external demand."""

    def __init__(self, cfg, directory):
        self.cfg = cfg
        self.directory = directory
        self.units = cfg["unit_costs"]
        self.agenda, self.events, self.specs = [], [], []
        self.order = count()
        self.active = defaultdict(list)
        self.agents = {}
        self.current = START
        extra = cfg["extra_conditions"]
        self.ai_slots = [0.0] * extra.get("ai_parallelism", 0)
        self.arrivals = extra.get("arrival_weights")
        self.calendars = extra.get("role_calendars", {})
        self.intake_delay = extra.get("intake_delay_minutes", 0)
        self.timeout = extra.get("task_timeout_minutes")
        if self.timeout is not None and (
            type(self.timeout) not in (int, float)
            or not math.isfinite(self.timeout)
            or self.timeout <= 0
        ):
            raise ValueError("invalid task timeout")
        total = sum(w["count"] for w in cfg["workloads"])
        if not total:
            raise ValueError("empty workloads")
        for role, capacity in cfg["roles"].items():
            if capacity > 0:
                self.add_agent(
                    role,
                    min(capacity, total),
                    available_after_backlog(self.calendars.get(role), capacity),
                )
        self.add_agent(None, 0)

    def add_agent(self, role, capacity, available=0.0):
        aid = len(self.specs) + 1
        self.agents[role] = aid
        self.specs.append(
            {
                "id": aid,
                "profile": {"id": aid, "name": role or "AI"},
                "config": {
                    "ai": role is None,
                    "capacity": capacity,
                    "available": available,
                },
            }
        )

    def arrival(self, quantile):
        # Keep one random draw per arrival, shared by all arms of a comparison.
        horizon = self.cfg["horizon_minutes"]
        if not self.arrivals:
            return quantile * horizon
        remaining = quantile * sum(self.arrivals)
        for index, weight in enumerate(self.arrivals):
            if remaining < weight:
                return horizon * (index + remaining / weight) / len(self.arrivals)
            remaining -= weight
        return horizon

    async def init(self, start_datetime):
        rng = random.Random(self.cfg["seed"])
        n = 0
        for item in self.cfg["workloads"]:
            for _ in range(item["count"]):
                n += 1
                at = self.arrival(rng.random())
                draw, risk = rng.random(), rng.random()
                ai = draw < item["share"]
                # Never consume the common arrival/routing stream for an optional retry.
                retries = (
                    [
                        random.Random(f"{self.cfg['seed']}/{n}/{i}").random()
                        < probability
                        for i, probability in enumerate(
                            item.get("retry_error_rates", [])
                        )
                    ]
                    if ai
                    else []
                )
                job = {
                    "id": f"task-{n}",
                    "retries": retries,
                    "item": item,
                    "at": at,
                    "redo": ai and risk < item["ai_error_rate"],
                    "reviews": item["ai_reviews"] if ai else item["human_reviews"],
                }
                self.emit(job, at, "task_created", outcome="pending")
                if not ai and not item["owner"]:
                    raise ValueError("missing human assignment")
                self.schedule(job, at, None if ai else item["owner"], -1)
        return True

    def emit(self, job, when, event, **details):
        item = job["item"]
        self.events.append(
            {
                "timestamp_minutes": when,
                "task_id": job["id"],
                "task_type": item["task_type"],
                "business_category": item["business_category"],
                "time_bucket": f"H{int(when // self.cfg['time_bucket_minutes']):02d}",
                "stage": event.split("_")[0],
                "event_type": event,
                "actor_type": "system",
                **details,
            }
        )

    def schedule(self, job, when, role, review_index):
        if role not in self.agents:
            self.emit(
                job,
                when,
                "task_failed",
                outcome="failed",
                metadata={"reason": "没有可接手的岗位"},
            )
            return
        heapq.heappush(
            self.agenda, (when, next(self.order), self.agents[role], job, review_index)
        )

    def after(self, job, when, index):
        if index < len(job["reviews"]):
            rule = job["reviews"][index]
            role = rule["reviewer_role_id"]
            self.emit(
                job,
                when,
                "review_queued",
                actor_role_id=role,
                metadata={"rule": rule["name"]},
            )
            self.schedule(job, when, role, index)
        else:
            duration = when - job["at"]
            late = self.timeout is not None and duration > self.timeout
            self.emit(
                job,
                when,
                "task_failed" if late else "task_completed",
                outcome="failed" if late else "resolved",
                metadata={
                    "total_duration_minutes": duration,
                    **({"reason": "任务超时"} if late else {}),
                },
            )

    def dispatch(self):
        # Jump over idle time. Equal timestamps are dispatched in insertion order.
        at = self.agenda[0][0]
        while self.agenda and self.agenda[0][0] == at:
            when, _, aid, job, index = heapq.heappop(self.agenda)
            self.active[aid].append((when, job, index))
        tick = max(1, math.ceil(at * 60 - (self.current - START).total_seconds()))
        return tick, list(self.active)

    def take(self, aid, until):
        actions = self.active.pop(aid)
        if actions[-1][0] * 60 > (until - START).total_seconds() + 1e-7:
            raise RuntimeError("agent ahead of clock")
        return actions

    def set_current_time(self, t):
        self.current = t

    async def step(self, tick, t):
        if self.active:
            raise RuntimeError("unprocessed role actions")
        self.current = t + timedelta(seconds=tick)

    async def to_workspaces(self):
        # Role queues are persisted by Department.to_workspace at each SDK step.
        write(
            self.directory / "shift.json",
            {
                "seconds": (self.current - START).total_seconds(),
                "pending": len(self.agenda),
                "events": len(self.events),
            },
        )

    async def close(self):
        self.active.clear()


def sdk():
    """Prefer native local scheduling. For PyPI use its in-process batch kernels."""
    import os

    # The public SDK checks for a non-empty model configuration even when no
    # LLM is used. This worker uses deterministic roles and never creates a
    # model client. Keep the SDK disconnected from real credentials/services.
    os.environ["AGENTSOCIETY_LLM_API_KEY"] = "unused-offline-business-runner"
    os.environ["AGENTSOCIETY_LLM_API_BASE"] = "http://127.0.0.1:0"
    from agentsociety2.society import AgentSociety

    args = inspect.signature(AgentSociety).parameters
    if {
        "execution_mode",
        "agent_class",
    } <= args.keys() and "active_agent_ids" in inspect.signature(
        AgentSociety.step
    ).parameters:
        return AgentSociety, "local"

    if version("agentsociety2") != "2.9.3":
        raise RuntimeError(
            "Install agentsociety2==2.9.3 or a compatible local-mode SDK"
        )

    # The public release wraps these two async operations in Ray tasks. An
    # isolated worker already owns the run, so it can call the same operations
    # in one process with the local business environment as its service handle.
    from types import SimpleNamespace

    from agentsociety2.agent.runner import (
        _create_agents_batch_async,
        _step_agent_batch_async,
    )
    from agentsociety2.registry import get_registry

    class BatchSociety(AgentSociety):
        async def init(self):
            get_registry().register_agent_module(
                self._agent_class_name, Department, is_custom=True
            )
            self._workspace_root.mkdir(parents=True, exist_ok=True)
            result = await _create_agents_batch_async(
                self.agent_specs, str(self._workspace_root), self._agent_class_name
            )
            if result != len(self.agent_ids):
                raise RuntimeError("AgentSociety could not initialize all roles")
            await self._env_router.init(self.current_time)
            self._write_society_json()

        async def step(self, tick, *, active_agent_ids):
            env = self._env_router
            if len(set(active_agent_ids)) != len(active_agent_ids) or not set(
                active_agent_ids
            ).issubset(self.agent_ids):
                raise ValueError("unexpected AgentSociety role selection")
            env.set_current_time(self.current_time)
            results = await _step_agent_batch_async(
                active_agent_ids,
                str(self._workspace_root),
                self._agent_class_name,
                tick,
                self.current_time,
                SimpleNamespace(env=env),
            )
            if [r["id"] for r in results if r["ok"]] != active_agent_ids:
                raise RuntimeError("AgentSociety batch failed: " + str(results))
            await env.step(tick, self.current_time)
            self._t += timedelta(seconds=tick)
            self._step_count += 1
            await self.to_workspace(tick=tick)

        async def close(self):
            await self._env_router.close()

    return BatchSociety, "sdk_batch"


async def run(directory):
    AgentSociety, mode = sdk()
    cfg = json.loads((directory / "config.json").read_text(encoding="utf8"))
    env = BusinessEnvironment(cfg, directory)
    society = AgentSociety(
        agent_specs=env.specs,
        agent_class_name=Department.__name__,
        env_router=env,
        start_t=START,
        run_dir=directory,
        enable_replay=False,
        env_module_types=["BusinessEnvironment"],
        **(
            {"execution_mode": "local", "agent_class": Department}
            if mode == "local"
            else {}
        ),
    )
    steps = 0
    try:
        await society.init()
        while env.agenda:
            tick, ids = env.dispatch()
            await society.step(tick, active_agent_ids=ids)
            steps += 1
        # Drain queued service to the final completion before closing the SDK.
        remaining = math.ceil(
            max(e["timestamp_minutes"] for e in env.events) * 60
            - (env.current - START).total_seconds()
        )
        if remaining > 0:
            await society.step(remaining, active_agent_ids=[])
            steps += 1
    finally:
        await society.close()
    with (directory / "events.pending").open("x", encoding="utf8") as f:
        for i, event in enumerate(
            sorted(env.events, key=lambda e: e["timestamp_minutes"]), 1
        ):
            event.update(event_id=f"event-{i}", seq=i)
            f.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
    write(
        directory / "execution.json",
        {
            "engine": "agentsociety2",
            "version": version("agentsociety2"),
            "scheduler": mode,
            "run_id": cfg["run_id"],
            "steps": steps,
            "actors": len(env.specs),
            "events": len(env.events),
            "elapsed_seconds": (env.current - START).total_seconds(),
        },
    )


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        _, mode = sdk()
        print("AgentSociety", version("agentsociety2"), mode)
    else:
        asyncio.run(run(Path(sys.argv[1]).resolve()))
