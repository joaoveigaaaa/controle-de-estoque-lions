CREATE DATABASE IF NOT EXISTS lions_seminovos
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE lions_seminovos;

CREATE TABLE users (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    username VARCHAR(30) NOT NULL UNIQUE,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    department ENUM('operacional', 'vendas', 'administrativo', 'gerencia') NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    activated_at DATETIME NULL
) ENGINE=InnoDB;

CREATE TABLE branches (
    code VARCHAR(10) PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    city VARCHAR(100) NULL
) ENGINE=InnoDB;

INSERT INTO branches (code, name, city) VALUES
('IB', 'IB', 'IB'),
('SB', 'SB', 'SB'),
('LM', 'LM', 'LM'),
('PR', 'PR', 'PR'),
('OS', 'OS', 'OS'),
('SA', 'SA', 'SA'),
('VP', 'VP', 'VP'),
('VN', 'VN', 'VN'),
('BM', 'BM', 'BM');

CREATE TABLE vehicles (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    plate VARCHAR(8) NOT NULL UNIQUE,
    model VARCHAR(150) NOT NULL,
    location ENUM('frente', 'patio', 'lava') NOT NULL DEFAULT 'patio',
    branch_code VARCHAR(10) NOT NULL,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_vehicle_branch
        FOREIGN KEY (branch_code)
        REFERENCES branches(code)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE movements (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    vehicle_id BIGINT UNSIGNED NOT NULL,
    helper_name VARCHAR(120) NOT NULL,

    movement_type ENUM('transferencia', 'delivery') NOT NULL,

    origin_branch_code VARCHAR(10) NOT NULL,
    destination_branch_code VARCHAR(10) NULL,
    client_address VARCHAR(255) NULL,

    started_at DATETIME NOT NULL,
    concluded_at DATETIME NULL,

    status ENUM('em_andamento', 'concluida', 'cancelada')
        NOT NULL DEFAULT 'em_andamento',

    created_by_user_id BIGINT UNSIGNED NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_movement_vehicle
        FOREIGN KEY (vehicle_id)
        REFERENCES vehicles(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,

    CONSTRAINT fk_movement_origin
        FOREIGN KEY (origin_branch_code)
        REFERENCES branches(code)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,

    CONSTRAINT fk_movement_destination
        FOREIGN KEY (destination_branch_code)
        REFERENCES branches(code)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,

    CONSTRAINT fk_movement_user
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE INDEX idx_vehicles_branch
    ON vehicles(branch_code);

CREATE INDEX idx_movements_status
    ON movements(status);

CREATE INDEX idx_movements_vehicle
    ON movements(vehicle_id);