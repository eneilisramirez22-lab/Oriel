
create table if not exists categorias (
  id bigint generated always as identity primary key,
  nombre text not null unique,
  descripcion text,
  estado text not null default 'activa' check (estado in ('activa','inactiva'))
);

create table if not exists productos (
  id bigint generated always as identity primary key,
  nombre text not null,
  descripcion text not null default '',
  precio numeric(12,2) not null check (precio >= 0),
  marca text not null,
  modelo text,
  categoria_id bigint references categorias(id) on delete set null, -- evita duplicar el nombre de categoría
  imagen text,
  imagenes_adicionales text[] not null default '{}',
  material text,
  color text,
  movimiento text,
  resistencia_agua text,
  stock integer not null default 0 check (stock >= 0),
  estado text not null default 'activo' check (estado in ('activo','inactivo')),
  destacado boolean not null default false,
  fecha_creacion timestamptz not null default now()
);
create index if not exists productos_estado_idx on productos(estado);
create index if not exists productos_categoria_idx on productos(categoria_id);

create table if not exists pedidos (
  id bigint generated always as identity primary key,
  numero_pedido text not null unique,
  clave_idempotencia text not null unique,
  nombre_cliente text not null,
  telefono text not null,
  correo text not null,
  direccion text not null,
  ciudad text not null,
  notas text,
  whatsapp_opt_in boolean not null default false,
  subtotal numeric(12,2) not null default 0,
  total numeric(12,2) not null default 0,
  estado text not null default 'pendiente'
    check (estado in ('pendiente','confirmado','enviado','entregado','cancelado')),
  metodo_pago text not null default 'contra_entrega' check (metodo_pago in ('contra_entrega')),
  fecha_creacion timestamptz not null default now()
);

create table if not exists detalle_pedidos (
  id bigint generated always as identity primary key,
  pedido_id bigint not null references pedidos(id) on delete cascade,
  producto_id bigint references productos(id) on delete set null,
  nombre_producto text not null,
  precio_unitario numeric(12,2) not null check (precio_unitario >= 0),
  cantidad integer not null check (cantidad > 0),
  subtotal numeric(12,2) not null check (subtotal >= 0)
);
create index if not exists detalle_pedido_idx on detalle_pedidos(pedido_id);

create table if not exists mensajes_contacto (
  id bigint generated always as identity primary key,
  nombre text not null,
  correo text not null,
  telefono text,
  asunto text not null,
  mensaje text not null,
  estado text not null default 'nuevo' check (estado in ('nuevo','leido')),
  fecha_creacion timestamptz not null default now()
);

create table if not exists administradores (
  user_id uuid primary key references auth.users(id) on delete cascade,
  correo text not null,
  rol text not null default 'admin' check (rol in ('admin')),
  fecha_creacion timestamptz not null default now()
);

alter table pedidos add column if not exists whatsapp_opt_in boolean not null default false;

alter table categorias enable row level security;
alter table productos enable row level security;
alter table pedidos enable row level security;
alter table detalle_pedidos enable row level security;
alter table mensajes_contacto enable row level security;
alter table administradores enable row level security;

drop policy if exists "catalogo publico" on productos;
create policy "catalogo publico" on productos for select to anon, authenticated using (estado = 'activo');
drop policy if exists "categorias publicas" on categorias;
create policy "categorias publicas" on categorias for select to anon, authenticated using (estado = 'activa');

revoke all on pedidos, detalle_pedidos, mensajes_contacto, administradores from anon, authenticated;
revoke insert, update, delete on productos, categorias from anon, authenticated;

create or replace function crear_pedido(
  p_clave text, p_nombre text, p_telefono text, p_correo text,
  p_direccion text, p_ciudad text, p_notas text, p_items jsonb)
returns table(o_id bigint, o_numero text, o_total numeric, o_repetido boolean)
language plpgsql security definer set search_path = public as $$
declare
  v_id bigint; v_num text; v_sub numeric := 0;
  it jsonb; prod productos%rowtype; qty integer;
begin
  perform pg_advisory_xact_lock(hashtext(p_clave));
  select p.id, p.numero_pedido, p.total into v_id, v_num, v_sub
    from pedidos p where p.clave_idempotencia = p_clave;
  if found then
    return query select v_id, v_num, v_sub, true; return;
  end if;

  if p_items is null or jsonb_typeof(p_items) <> 'array' or jsonb_array_length(p_items) = 0 then
    raise exception 'CARRITO_VACIO';
  end if;

  v_num := 'RL-' || to_char(now(), 'YYMMDD') || '-' ||
           upper(substr(md5(random()::text || clock_timestamp()::text), 1, 6));
  insert into pedidos(numero_pedido, clave_idempotencia, nombre_cliente, telefono, correo,
                      direccion, ciudad, notas)
    values (v_num, p_clave, p_nombre, p_telefono, p_correo, p_direccion, p_ciudad, p_notas)
    returning id into v_id;
  v_sub := 0;

  for it in select e from jsonb_array_elements(p_items) e order by (e->>'id')::bigint loop
    qty := (it->>'cantidad')::integer;
    if qty is null or qty < 1 or qty > 10 then raise exception 'CANTIDAD_INVALIDA'; end if;
    select * into prod from productos where id = (it->>'id')::bigint and estado = 'activo' for update;
    if not found then raise exception 'PRODUCTO_NO_DISPONIBLE'; end if;
    if prod.stock < qty then raise exception 'STOCK_INSUFICIENTE:%', prod.nombre; end if;
    update productos set stock = stock - qty where id = prod.id;
    insert into detalle_pedidos(pedido_id, producto_id, nombre_producto, precio_unitario, cantidad, subtotal)
      values (v_id, prod.id, prod.nombre, prod.precio, qty, prod.precio * qty);
    v_sub := v_sub + prod.precio * qty;
  end loop;

  update pedidos set subtotal = v_sub, total = v_sub where id = v_id;
  return query select v_id, v_num, v_sub, false;
end $$;

create or replace function cambiar_estado_pedido(p_id bigint, p_estado text)
returns void language plpgsql security definer set search_path = public as $$
declare v_old text;
begin
  select estado into v_old from pedidos where id = p_id for update;
  if not found then raise exception 'PEDIDO_NO_EXISTE'; end if;
  if v_old = 'cancelado' then raise exception 'YA_CANCELADO'; end if;
  if p_estado = 'cancelado' then  -- devuelve el inventario
    update productos p set stock = p.stock + d.cantidad
      from detalle_pedidos d where d.pedido_id = p_id and d.producto_id = p.id;
  end if;
  update pedidos set estado = p_estado where id = p_id;
end $$;

revoke execute on function crear_pedido(text,text,text,text,text,text,text,jsonb) from public, anon, authenticated;
revoke execute on function cambiar_estado_pedido(bigint,text) from public, anon, authenticated;
grant execute on function crear_pedido(text,text,text,text,text,text,text,jsonb) to service_role;
grant execute on function cambiar_estado_pedido(bigint,text) to service_role;
grant all privileges on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;
