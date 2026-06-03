CREATE DATABASE IF NOT EXISTS distributed_social_profile
CHARACTER SET utf8mb4
COLLATE utf8mb4_unicode_ci;

USE distributed_social_profile;

DROP TABLE IF EXISTS directory;
DROP TABLE IF EXISTS users_na;
DROP TABLE IF EXISTS users_eu;
DROP TABLE IF EXISTS users_asia;

CREATE TABLE directory (
    oid VARCHAR(36) PRIMARY KEY,
    region ENUM('NA', 'EU', 'ASIA') NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE users_na (
    oid VARCHAR(36) PRIMARY KEY,
    username VARCHAR(100) NOT NULL,
    bio TEXT,
    region ENUM('NA', 'EU', 'ASIA') NOT NULL,
    interests JSON,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE users_eu LIKE users_na;
CREATE TABLE users_asia LIKE users_na;