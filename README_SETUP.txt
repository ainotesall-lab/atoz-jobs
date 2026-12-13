A TO Z JOB UPDATES - SARKARI RESULT STYLE UPGRADE

Files:
1. index.html       Homepage with six sections, sector filters, search, saved jobs.
2. job.html         Individual full details page: job.html?id=SUPABASE_ROW_ID
3. Admin.html       Admin login, add/edit/delete/publish, detailed fields, PDF upload.
4. Config.js        Template only. Keep your existing real Supabase values.
5. SQL_Migration.sql Adds extra job detail columns without deleting existing data.
6. robots.txt       Search crawler rules.
7. sitemap.xml      Homepage and details-page template URLs.

IMPORTANT:
- Do NOT replace your current Config.js with the template unless you copy your actual Project URL and Publishable Key into it first. Easiest: leave your current Config.js unchanged.
- Never put a service_role/secret key in browser files. Use publishable key only.
- First run SQL_Migration.sql in Supabase SQL Editor.
- Then upload index.html, Admin.html, job.html, robots.txt and sitemap.xml to the ROOT of the same GitHub repository. Keep exact filename capitalization.
- Keep Config.js as the current working file in the repository.
- Supabase Storage bucket 'job-notifications' must be public for public PDF download; uploads should remain restricted to authenticated admins.
- Existing RLS policies must allow public SELECT only for published jobs and admin-only INSERT/UPDATE/DELETE. Do not disable RLS or add public write policies.
- Test with a new Draft first, then publish. The migration only adds columns; it does not delete existing jobs.
- GitHub Pages URL for an individual update: https://ainotesall-lab.github.io/atoz-jobs/job.html?id=ROW_ID
- sitemap.xml lists the homepage and job details template. GitHub Pages cannot automatically generate a separate sitemap entry for every Supabase row without a build/backend process.
