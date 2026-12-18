-- Public pages use the anon role; authenticated admins use their own policy.
ALTER POLICY "Public can view published jobs" ON public.jobs
TO anon
USING (status = 'published');
