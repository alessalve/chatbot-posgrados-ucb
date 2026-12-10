-- 20: los descuentos se informan tal como están; la base ya no calcula precios.
--
-- Decisión de la usuaria del 09/12/2026: el chat informa cada descuento con su
-- porcentaje y sus condiciones («Pago al contado: 8 % de descuento…») y no calcula el
-- monto con el descuento aplicado. La vista planes_ofrecidos (migración 13) armaba un
-- plan «al contado» con el precio calculado: se elimina. Los planes de pago son los de
-- planes_pago, como se publican.

DROP VIEW planes_ofrecidos;
