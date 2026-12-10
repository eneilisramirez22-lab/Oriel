-- Migration for an existing ORIEL database.
alter table public.pedidos
  add column if not exists whatsapp_opt_in boolean not null default false;

grant all privileges on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;

notify pgrst, 'reload schema';
