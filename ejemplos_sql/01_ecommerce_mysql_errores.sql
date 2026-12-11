-- Script de prueba MySQL 8.0: Plataforma de Comercio Electronico (5 tablas + Procedimiento)
-- Contiene errores intencionales de sintaxis y referencia FK para validar la autocorreccion.

CREATE TABLE `categorias` (
    `id_categoria` INT AUTO_INCREMENT PRIMARY KEY,
    `nombre` VARCHAR(80) NOT NULL UNIQUE,
    `descripcion` VARCHAR(200)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `clientes` (
    `id_cliente` INT AUTO_INCREMENT PRIMARY KEY,
    `nombre` VARCHAR(100) NOT NULL
    `correo` VARCHAR(120) NOT NULL UNIQUE,
    `ciudad` VARCHAR(60) NOT NULL,
    `fecha_registro` DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `productos` (
    `id_producto` INT AUTO_INCREMENT PRIMARY KEY,
    `id_categoria` INT NOT NULL,
    `nombre` VARCHAR(120) NOT NULL,
    `precio` DECIMAL(10,2) NOT NULL CHECK (`precio` > 0),
    `stock` INT NOT NULL CHECK (`stock` >= 0),
    FOREIGN KEY (`id_categoria`) REFERENCES `categorias`(`id_categoria`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `pedidos` (
    `id_pedido` INT AUTO_INCREMENT PRIMARY KEY,
    `id_cliente` INT NOT NULL,
    `fecha_pedido` DATETIME NOT NULL,
    `estado` ENUM('PENDIENTE', 'PAGADO', 'ENVIADO', 'ENTREGADO') DEFAULT 'PENDIENTE',
    `total` DECIMAL(12,2) NOT NULL CHECK (`total` >= 0),
    FOREIGN KEY (`id_cliente`) REFERENCES `clientes`(`id_cliente`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `detalle_pedidos` (
    `id_detalle` INT AUTO_INCREMENT PRIMARY KEY,
    `id_pedido` INT NOT NULL,
    `id_producto` INT NOT NULL,
    `cantidad` INT NOT NULL CHECK (`cantidad` > 0),
    `precio_unitario` DECIMAL(10,2) NOT NULL CHECK (`precio_unitario` > 0),
    FOREIGN KEY (`id_pedido`) REFERENCES `pedidos`(`id_pedido`),
    FOREIGN KEY (`id_producto`) REFERENCES `productos`(`id_prod`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

DELIMITER //
CREATE PROCEDURE `resumen_pedidos_cliente`(IN p_id_cliente INT)
BEGIN
    SELECT c.nombre AS cliente, COUNT(p.id_pedido) AS total_pedidos, IFNULL(SUM(p.total), 0) AS monto_acumulado
    FROM `clientes` c
    LEFT JOIN `pedidos` p ON p.id_cliente = c.id_cliente
    WHERE c.id_cliente = p_id_cliente
    GROUP BY c.id_cliente, c.nombre;
END //
DELIMITER ;

SELECT c.nombre AS cliente, c.ciudad, p.id_pedido, p.estado, p.total
FROM `clientes` c
INNER JOIN `pedidos` p ON p.id_cliente = c.id_cliente
ORDER BY p.fecha_creacion DESC;

SELECT cat.nombre AS categoria, prod.nombre AS producto, prod.precio, prod.stock
FROM `productos` prod
INNER JOIN `categorias` cat ON cat.id_categoria = prod.id_categoria
WHERE prod.stock > 0
ORDER BY prod.precio DESC;
