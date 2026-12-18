-- Applied to project tsrrqgascwaxccktngin on 2026-12-18.
-- Anonymous visitors may read published jobs, but cannot write to jobs.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER
ON TABLE public.jobs FROM anon;

-- Remove duplicate public SELECT policy.
DROP POLICY IF EXISTS "Public can read published jobs" ON public.jobs;

-- Avoid per-row auth.uid() evaluation in the jobs/admin policies.
ALTER POLICY "Admins can manage jobs" ON public.jobs
USING (
  EXISTS (
    SELECT 1 FROM public.admins a
    WHERE a.user_id = (SELECT auth.uid())
  )
)
WITH CHECK (
  EXISTS (
    SELECT 1 FROM public.admins a
    WHERE a.user_id = (SELECT auth.uid())
  )
);

ALTER POLICY "Admins can read own admin row" ON public.admins
USING (user_id = (SELECT auth.uid()));

-- Admin UI no longer invokes this privileged RPC; reserve it for backend use.
REVOKE EXECUTE ON FUNCTION public.automation_switch(boolean) FROM authenticated;
