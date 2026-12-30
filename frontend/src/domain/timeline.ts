import type { Run, WorkflowTrace } from '../api';
export type Frame = {
  index: number;
  start_minute: number;
  end_minute: number;
  label: string;
  node_states: Record<
    string,
    { in_progress: number; waiting_queue: number; completed_total: number; handoff_total: number }
  >;
  edge_flows: { source: string; target: string; count: number }[];
  cumulative_metrics: {
    completed_tasks: number;
    avg_response_minutes: number | null;
    cumulative_review_wait: number;
    human_ops: number;
    ai_handled: number;
    handoff_count: number;
  };
  recent_events: {
    timestamp_minutes: number;
    task_id: string;
    task_type: string;
    event_type: string;
    stage: string;
    actor_role_id: string | null;
    wait_minutes: number;
    work_minutes: number;
    outcome: string | null;
  }[];
};
export type Timeline = {
  run_id: string;
  plan_title: string;
  horizon_minutes: number;
  execution:
    | (NonNullable<Run['execution']> & {
        scheduler: string | null;
        actors: number | null;
        elapsed_seconds: number | null;
      })
    | null;
  workflow?: WorkflowTrace;
  roles: { id: string; name: string; capacity: number | null; is_ai: boolean }[];
  frames: Frame[];
};
