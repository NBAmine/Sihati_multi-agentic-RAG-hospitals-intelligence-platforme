-- One row per document outcome within a crawl run.
begin;

create table
    public.download_events (
        id uuid primary key default gen_random_uuid (),
        run_id uuid not null references public.crawl_runs (id),
        url text not null check (btrim (url) <> ''),
        source_page text not null check (btrim (source_page) <> ''),
        title text,
        recorded_at timestamptz not null default now (),
        outcome text not null check (outcome in ('downloaded', 'skipped_existing', 'duplicate_content', 'failed')),
        local_path text check (btrim (local_path) <> ''),
        -- Multiple events can refer to the same document bytes.
        content_sha256 text check (content_sha256 ~ '^[0-9a-f]{64}$'),
        size_bytes bigint check (size_bytes >= 0),
        http_status integer check (http_status between 100 and 599),
        error text check (btrim (error) <> ''),
        constraint download_events_outcome_details check (
            (outcome = 'failed' and error is not null and local_path is null)
            or (outcome <> 'failed' and local_path is not null and error is null)
        )
    );

create index download_events_run_id_idx on public.download_events (run_id);

alter table public.download_events enable row level security;

revoke all on table public.download_events
from
    public,
    anon,
    authenticated;

grant select, insert on table public.download_events to service_role;

commit;
