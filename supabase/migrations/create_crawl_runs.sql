-- One row per spider execution. NULL finish fields mean the run is still open.
begin;

create table
    public.crawl_runs (
        id uuid primary key default gen_random_uuid (),
        spider text not null check (btrim (spider) <> ''),
        started_at timestamptz not null default now (),
        finished_at timestamptz,
        finish_reason text check (btrim (finish_reason) <> ''),
        pages_crawled integer not null default 0 check (pages_crawled >= 0),
        constraint crawl_runs_finish_fields_together check ((finished_at is null) = (finish_reason is null)),
        constraint crawl_runs_finish_after_start check (finished_at >= started_at)
    );

-- The crawler uses a backend secret key; public app users get no access.
alter table public.crawl_runs enable row level security;

revoke all on table public.crawl_runs
from
    public,
    anon,
    authenticated;

grant select, insert, update on table public.crawl_runs to service_role;

commit;
