-- Match the Admin Dashboard's PDF upload validation at the Storage layer.
UPDATE storage.buckets
SET file_size_limit = 15728640,
    allowed_mime_types = ARRAY['application/pdf']::text[]
WHERE id = 'job-notifications';
