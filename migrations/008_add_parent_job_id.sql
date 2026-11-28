-- Link planner child tasks back to their parent planner job, and preserve the
-- order in which the planner decided they should run.
ALTER TABLE jobs ADD COLUMN parent_job_id UUID REFERENCES jobs(id) ON DELETE CASCADE;
ALTER TABLE jobs ADD COLUMN task_index INTEGER;

CREATE INDEX idx_jobs_parent_job_id ON jobs (parent_job_id);
