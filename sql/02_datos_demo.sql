-- DATOS DE DEMOSTRACIÓN: marcas y modelos ficticios. Reemplázalos por tu inventario real desde /admin.
insert into categorias(nombre, descripcion) values
 ('Clásicos','Esferas limpias y proporciones atemporales.'),
 ('Deportivos','Cajas robustas y buena resistencia al agua.'),
 ('Minimalistas','Diseño esencial, sin ruido visual.')
on conflict (nombre) do nothing;

insert into productos(nombre,descripcion,precio,marca,modelo,categoria_id,imagen,material,color,movimiento,resistencia_agua,stock,destacado) values
('Meridiano 38','Reloj de vestir con esfera plateada y manecillas doradas. Producto de demostración.',18500,'ORIEL','MER-38',(select id from categorias where nombre='Clásicos'),'/static/img/meridiano-38.jpg','Acero inoxidable','Plateado','Cuarzo','30 m',8,true),
('Meridiano Noche','Versión de esfera negra del Meridiano. Producto de demostración.',19800,'ORIEL','MER-38N',(select id from categorias where nombre='Clásicos'),'/static/img/meridiano-noche.jpg','Acero inoxidable','Negro','Cuarzo','30 m',5,true),
('Regata 42','Caja de 42 mm con bisel giratorio. Producto de demostración.',24900,'Nord Atelier','REG-42',(select id from categorias where nombre='Deportivos'),'/static/img/regata-42.jpg','Acero y caucho','Azul','Automático','100 m',4,true),
('Regata Grafito','Acabado grafito mate. Producto de demostración.',27400,'Nord Atelier','REG-42G',(select id from categorias where nombre='Deportivos'),'/static/img/regata-grafito.jpg','Acero PVD','Grafito','Automático','100 m',0,false),
('Linea 36','Esfera sin numerales y caja delgada. Producto de demostración.',15900,'ORIEL','LIN-36',(select id from categorias where nombre='Minimalistas'),'/static/img/linea-36.jpg','Acero inoxidable','Blanco','Cuarzo','30 m',12,true),
('Linea Oro','Detalles en tono dorado. Producto de demostración.',21200,'Nord Atelier','LIN-36D',(select id from categorias where nombre='Minimalistas'),'/static/img/linea-oro.jpg','Acero con baño dorado','Champán','Cuarzo','50 m',6,false);
